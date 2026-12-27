"""Create the tables and load the dataset. Safe to run again: python -m twiggy.setup_db"""

import json
import re

from sqlalchemy import func, select

from twiggy.commerce.models import Dish, Restaurant
from twiggy.config import ROOT
from twiggy.db import Base, engine, transaction
from twiggy.genie import store  # noqa: F401  (registers the chat tables)

# Names are shown to an AI, so anything that does not look like a plain name is refused.
PLAIN_NAME = re.compile(r"[A-Za-z0-9 &'()./-]{1,60}")


def _plain(name: str) -> str:
    if not PLAIN_NAME.fullmatch(name):
        raise ValueError(f"Unexpected characters in name: {name!r}")
    return name


def setup() -> tuple[int, int]:
    Base.metadata.create_all(engine())
    restaurants = json.loads((ROOT / "data" / "restaurants.json").read_text("utf-8"))
    dishes = json.loads((ROOT / "data" / "dishes.json").read_text("utf-8"))
    with transaction() as db:
        if not db.scalar(select(func.count()).select_from(Restaurant)):
            db.add_all(Restaurant(raw_description=r.pop("description"), **r | {"name": _plain(r["name"])})
                       for r in restaurants)
            db.flush()
            db.add_all(Dish(**d | {"name": _plain(d["name"])}) for d in dishes)
            db.flush()
        return (db.scalar(select(func.count()).select_from(Restaurant)),
                db.scalar(select(func.count()).select_from(Dish)))


if __name__ == "__main__":
    print("Loaded %d restaurants and %d dishes." % setup())
