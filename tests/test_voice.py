import asyncio

import httpx2
import pytest

from tests.test_genie import genie
from twiggy.genie import hearing, store


def test_genie_is_told_when_words_may_be_misheard():
    async def go():
        async with genie("You asked about your order.", "Hello.", email="voice1@example.com") as say:
            url = f"/api/genie/chat/{(await say.web.get('/api/genie/chat')).json()['chat_id']}/messages"
            await say.web.post(url, json={"text": "order dishna", "spoken": True, "maybe": ["order status now"]})
            facts = say.llm.inputs[-1][-1]["content"]
            assert "was spoken" in facts and "order status now" in facts
            await say("typed this time")
            assert "was spoken" not in say.llm.inputs[-1][-1]["content"]
    asyncio.run(go())


def test_a_recording_becomes_text_but_is_not_sent(monkeypatch):
    async def fake(audio, kind):
        return f"{len(audio)} bytes of {kind}"

    monkeypatch.setattr(hearing, "available", lambda: True)
    monkeypatch.setattr(hearing, "transcribe", fake)
    monkeypatch.setattr(store, "DAILY_MESSAGES", 1)

    async def go():
        async with genie(email="voice2@example.com") as say:
            chat = (await say.web.get("/api/genie/chat")).json()
            assert chat["hears"]
            url = f"/api/genie/chat/{chat['chat_id']}/hear"

            async def send(audio=b"sound", kind="audio/webm;codecs=opus", to=url):
                return await say.web.post(to, content=audio, headers={"Content-Type": kind})

            assert (await send(kind="text/html")).status_code == 415
            assert (await send(b"x" * (hearing.MAX_BYTES + 1))).status_code == 413
            assert (await send(to="/api/genie/chat/someone-elses/hear")).status_code == 404
            assert (await send()).json() == {"text": "5 bytes of audio/webm"}
            assert (await send()).status_code == 429  # the daily limit, set to one above
            assert (await say.web.get("/api/genie/chat")).json()["entries"] == []
    asyncio.run(go())


def test_without_a_speech_model_the_browser_is_used():
    async def go():
        async with genie(email="voice3@example.com") as say:
            chat = (await say.web.get("/api/genie/chat")).json()
            assert not chat["hears"]
            assert (await say.web.post(f"/api/genie/chat/{chat['chat_id']}/hear", content=b"x")).status_code == 503
    asyncio.run(go())


def test_the_speech_model_knows_the_menu():
    assert {"Mysore Masala Dosa", "Pani Puri"} <= set(hearing.dish_names())


@pytest.mark.parametrize("answer", [httpx2.Response(401, text="bad key at secret.example"), httpx2.ConnectError("secret.example")])
def test_the_speech_models_address_never_leaks(monkeypatch, caplog, answer):
    async def post(self, url, **kwargs):
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(hearing, "available", lambda: True)
    monkeypatch.setattr(hearing.settings(), "azure_transcribe_url", "https://secret.example/speech")

    async def go():
        async with genie(email=f"voice{type(answer).__name__}@example.com") as say:
            chat = (await say.web.get("/api/genie/chat")).json()["chat_id"]
            reply = await say.web.post(f"/api/genie/chat/{chat}/hear", content=b"x", headers={"Content-Type": "audio/webm"})
            assert reply.status_code == 502 and "secret.example" not in reply.text
    real = httpx2.AsyncClient.post

    async def choose(self, url, **kwargs):
        return await (post if "secret.example" in str(url) else real)(self, url, **kwargs)

    monkeypatch.setattr(httpx2.AsyncClient, "post", choose)
    asyncio.run(go())
    assert "speech model" in caplog.text and "secret.example" not in caplog.text
