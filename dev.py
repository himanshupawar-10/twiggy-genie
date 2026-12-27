"""Run everything locally with one command: python dev.py

Uses DATABASE_URL from .env if set; otherwise starts a private Postgres in .pgdata.
"""

import os

import uvicorn

from twiggy.config import ROOT, settings

if __name__ == "__main__":
    if not settings().database_url:
        import pgserver

        os.environ["DATABASE_URL"] = pgserver.get_server(ROOT / ".pgdata").get_uri()
        settings.cache_clear()
    from twiggy.setup_db import setup

    print("Loaded %d restaurants and %d dishes." % setup())
    uvicorn.run("main:app", port=int(os.environ.get("PORT", 8000)))
