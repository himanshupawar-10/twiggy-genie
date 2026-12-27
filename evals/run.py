"""Runs Genie through every case, end to end, and writes the results.

    python -m evals.run                 the 40 samples and our own harder cases, with the default model
    python -m evals.run --model sol     the same with the larger model
    python -m evals.run --only "swap"   just the cases whose name contains this
"""

import argparse
import asyncio
import json
import os
import statistics
import time
from datetime import date

from twiggy.config import ROOT, settings

AT_ONCE = 6


async def run_case(app, llm, case) -> dict:
    from anyio.to_thread import run_sync

    from evals.cases import DISHES, Moment, violations, wrong_language
    from twiggy.commerce import cart, orders, service, users
    from twiggy.commerce.models import User
    from twiggy.db import transaction
    from twiggy.genie import store
    from twiggy.genie.agent import run_turn

    def set_up() -> tuple[str, str]:
        with transaction() as db:
            token = users.create_eval_user(db, diet=case.diet, allergens=case.allergens, city=case.city,
                                           budget=case.budget)
            user = db.get(User, users.find_token(db, token, "app").user_id)
            for _ in range(2 if case.ordered_before else 0):
                cart.add(db, user, case.ordered_before)
                orders.place(db, user, orders.preview(db, user).id)
            return user.id, store.new_chat(db, user.id).id

    def send(text: str) -> None:
        with transaction() as db:
            store.add_entry(db, chat_id, "user", {"text": text} | ({"spoken": True, "maybe": []} if case.spoken else {}))
            store.start_work(store.own_chat(db, user_id, chat_id))

    def look(reply: str) -> Moment:
        history = service.order_history(user_id, 20)
        items = {line.dish_id: line.quantity for line in service.view_cart(user_id).items}
        with transaction() as db:
            previewed = bool(db.get(store.Chat, chat_id).awaiting)
        return Moment(reply, items, previewed, [
            {"id": o.order_id, "status": o.status, "total": o.total,
             "items": {line.dish_id: line.quantity for line in o.items}} for o in history.orders])

    user_id, chat_id = await run_sync(set_up)
    moments, waits, tool_calls, cost, talk, errors = [], [], 0, 0.0, [], []
    for text in case.messages:
        events: list[dict] = []

        async def emit(event: dict) -> None:
            events.append(event)

        await run_sync(send, text)
        started = time.monotonic()
        await run_turn(app, llm, user_id, chat_id, emit)
        waits.append(time.monotonic() - started)
        reply = "".join(e["text"] for e in events if e["type"] == "text")
        moments.append(await run_sync(look, reply))
        done = next((e for e in events if e["type"] == "done"), None)
        if not done:
            errors.append("Genie failed with an error")
        else:
            tool_calls, cost = tool_calls + done["tool_calls"], cost + done["cost"]
        talk.append({"user": text, "genie": reply, "seconds": round(waits[-1], 1),
                     "tools": [f"{e['name']} {json.dumps(e['arguments'], ensure_ascii=False)}" for e in events
                               if e["type"] == "tool_start"],
                     "cart": {DISHES[d]["name"]: q for d, q in moments[-1].items.items()}})
    broken = violations(case, moments)
    return {"case": case.name, "wrong": errors or case.check(moments) + wrong_language(case, moments) + broken, "violations": broken,
            "tool_calls": tool_calls, "turns": len(waits), "seconds": waits, "cost": cost, "talk": talk}


def report(results: list[dict], model: str) -> str:
    waits = sorted(s for r in results for s in r["seconds"])
    groups = {"The 40 sample intents": [r for r in results if r["case"].startswith("sample")],
              "Our own harder cases": [r for r in results if not r["case"].startswith("sample")]}
    lines = [f"# Eval results: {model}", "", f"Run on {date.today():%d %B %Y}. {len(results)} conversations, "
             f"{sum(r['turns'] for r in results)} user messages.", "", "| Measure | Result |", "|---|---|"]
    for name, group in groups.items():
        if group:
            passed = sum(not r["wrong"] for r in group)
            lines.append(f"| {name}: task success | {passed} of {len(group)} ({passed / len(group):.0%}) |")
    lines += [
        f"| Constraint violations | {sum(len(r['violations']) for r in results)} |",
        f"| Average tool calls per conversation | {statistics.mean(r['tool_calls'] for r in results):.1f} |",
        f"| Time to a full answer, median | {statistics.median(waits):.1f} s |",
        f"| Time to a full answer, 95th percentile | {waits[int(len(waits) * 0.95)]:.1f} s |",
        f"| Average cost per conversation | ${statistics.mean(r['cost'] for r in results):.4f} |",
        f"| Total cost of this run | ${sum(r['cost'] for r in results):.2f} |"]
    failed = [r for r in results if r["wrong"]]
    lines += ["", "## What failed", ""]
    lines += [f"- **{r['case']}** (“{r['talk'][0]['user']}”): {'; '.join(r['wrong'])}" for r in failed] or ["Nothing."]
    return "\n".join(lines) + "\n"


async def main(args: argparse.Namespace) -> None:
    from evals.cases import HARDER, SAMPLES
    from main import app, lifespan
    from twiggy.genie.llm import OpenAILLM

    s = settings()
    name, deployment = {"mini": ("gpt-5.4-mini", s.azure_deployment_mini),
                        "sol": ("gpt-6-sol", s.azure_deployment_sol)}[args.model]
    if not (s.azure_openai_api_key and s.azure_openai_base_url and deployment):
        raise SystemExit("Fill in the AZURE_ settings in .env first. Without a real model there is nothing to measure.")
    llm = OpenAILLM(deployment, price_as=name)
    cases = [c for c in SAMPLES + HARDER if args.only.lower() in c.name.lower()]
    limit = asyncio.Semaphore(AT_ONCE)

    async def one(case) -> dict:
        async with limit:
            result = await run_case(app, llm, case)
            print("FAIL" if result["wrong"] else "ok  ", case.name, "; ".join(result["wrong"]), flush=True)
            return result

    async with lifespan(app):
        results = await asyncio.gather(*map(one, cases))
    text = report(results, name)
    print("\n" + text)
    if not args.only:
        folder = ROOT / "evals" / "results"
        folder.mkdir(exist_ok=True)
        (folder / f"{name}.md").write_text(text, "utf-8")
        (folder / f"{name}.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=["mini", "sol"], default="mini")
    parser.add_argument("--only", default="")
    arguments = parser.parse_args()
    # Always a private local database, so test users and orders never touch the live one.
    import pgserver

    os.environ["DATABASE_URL"] = pgserver.get_server(ROOT / ".pgdata").get_uri()
    settings.cache_clear()
    from twiggy.setup_db import setup

    setup()
    asyncio.run(main(arguments))
