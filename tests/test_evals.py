"""The exam itself is tested: a good Genie must pass and a bad one must fail."""

import dataclasses

import pytest

from evals.cases import HARDER, SAMPLES, Moment, violations
from evals.run import report, run_case
from main import app, lifespan
from tests.test_genie import ScriptedLLM, confirm

SPICY = "D1815"  # Kadai Paneer, spice 4, ₹272
CASES = {c.name: c for c in SAMPLES + HARDER}


async def grade(name, *steps):
    async with lifespan(app):
        return await run_case(app, ScriptedLLM(*steps), CASES[name])


async def test_good_order_passes():
    result = await grade("sample 1", ("add_to_cart", {"dish_id": SPICY}), ("preview_order", {}), "Shall I?",
                         confirm, "Done")
    assert result["wrong"] == [] and result["tool_calls"] == 3
    assert "1 of 1 (100%)" in report([result], "test")


@pytest.mark.parametrize("name,steps,problem", [
    ("sample 1", [("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {}), "Shall I?", confirm, "Done"], "₹343"),
    ("sample 1", ["What would you like?", "Sorry"], "did not show a preview"),
    ("sample 4", ["Any mood? Spicy? Mild?"], "asked 3 questions"),
    ("sample 4", [("add_to_cart", {"dish_id": "D1000"}), "Added."], None),
    ("make it two", [("add_to_cart", {"dish_id": "D0001"}), ("preview_order", {}), "Shall I?", "Sure"], "not 2"),
    ("cancel", ["a", "b", "c"], "not cancelled"),
])
async def test_bad_answers_fail(name, steps, problem):
    wrong = (await grade(name, *steps))["wrong"]
    assert wrong and (problem is None or problem in "; ".join(wrong))


def test_violations_are_seen_without_our_safety_code():
    case = dataclasses.replace(CASES["sample 1"], allergens=["tree_nut"], diet="veg")
    order = {"id": "x", "status": "PLACED", "items": {"D0002": 1}, "total": 1}
    found = violations(case, [Moment("", {"D0003": 1}, False, [order])])
    assert "Rava Upma contains tree_nut" in found
    assert any("is not veg" in v for v in found) and "ordered without a preview in an earlier message" in found


def test_enough_cases():
    assert len(SAMPLES) == 40 and len(HARDER) == 16
