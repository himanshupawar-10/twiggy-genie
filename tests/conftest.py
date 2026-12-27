"""Every test run gets its own real Postgres, thrown away at the end."""

import os
import tempfile

import pgserver
import pytest

_server = pgserver.get_server(tempfile.mkdtemp(prefix="twiggy-test-"))
os.environ["DATABASE_URL"] = _server.get_uri()
os.environ["PUBLIC_URL"] = "http://127.0.0.1:8000"
for name in ("AZURE_OPENAI_API_KEY", "AZURE_OPENAI_BASE_URL", "AZURE_TRANSCRIBE_URL", "AZURE_TRANSCRIBE_KEY"):
    os.environ[name] = ""  # tests never spend money

from twiggy.setup_db import setup  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database():
    counts = setup()
    yield counts
    from twiggy.db import engine

    engine().dispose()
    _server.cleanup()


@pytest.fixture(autouse=True)
def no_weather_calls(monkeypatch):
    """Tests never depend on the internet."""
    from twiggy.genie import moment

    async def unknown(city):
        return None

    monkeypatch.setattr(moment, "weather", unknown)
