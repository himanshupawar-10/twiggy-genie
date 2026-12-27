"""Distance and delivery time."""

from math import asin, ceil, cos, radians, sin, sqrt

SPEED_KMH = 28  # one speed for every city, chosen to suit the dataset (docs/DECISIONS.md, D8)

CITY_CENTRES = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Straight-line distance over the earth's surface (haversine)."""
    lat1, lng1, lat2, lng2 = map(radians, (lat1, lng1, lat2, lng2))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def travel_minutes(km: float) -> int:
    return ceil(km / SPEED_KMH * 60)


def city_name(text: str) -> str | None:
    """Match a city however it is typed, including older names."""
    older = {"bangalore": "Bengaluru", "bombay": "Mumbai", "madras": "Chennai", "new delhi": "Delhi"}
    wanted = text.strip().lower()
    return older.get(wanted) or next((c for c in CITY_CENTRES if c.lower() == wanted), None)
