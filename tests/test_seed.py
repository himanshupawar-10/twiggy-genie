from sqlalchemy import select

from twiggy.commerce.models import Dish, Restaurant
from twiggy.db import transaction
from twiggy.setup_db import setup


def test_everything_loaded_with_original_ids(database):
    assert database == (120, 3000)
    with transaction() as db:
        dish = db.get(Dish, "D0001")
        assert (dish.name, dish.price, dish.restaurant_id) == ("Mysore Masala Dosa", 343, "R001")
        assert len(db.scalars(select(Restaurant).where(~Restaurant.is_open)).all()) == 9


def test_setup_can_run_twice(database):
    assert setup() == (120, 3000)
