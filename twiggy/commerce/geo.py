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


# Popular areas, so people can pick an address without typing coordinates.
AREAS = {
    "Bengaluru": {"Koramangala": (12.9352, 77.6245), "Indiranagar": (12.9719, 77.6412),
                  "Jayanagar": (12.9308, 77.5838), "Whitefield": (12.9698, 77.7500)},
    "Mumbai": {"Bandra": (19.0596, 72.8295), "Andheri": (19.1136, 72.8697),
               "Powai": (19.1176, 72.9060), "Dadar": (19.0178, 72.8478)},
    "Delhi": {"Connaught Place": (28.6315, 77.2167), "Hauz Khas": (28.5494, 77.2001),
              "Karol Bagh": (28.6514, 77.1907), "Saket": (28.5245, 77.2066)},
    "Hyderabad": {"Banjara Hills": (17.4156, 78.4347), "HITEC City": (17.4435, 78.3772),
                  "Secunderabad": (17.4399, 78.4983), "Charminar": (17.3616, 78.4747)},
    "Chennai": {"T Nagar": (13.0418, 80.2341), "Adyar": (13.0012, 80.2565),
                "Anna Nagar": (13.0850, 80.2101), "Velachery": (12.9815, 80.2180)},
    "Pune": {"Koregaon Park": (18.5362, 73.8940), "Kothrud": (18.5074, 73.8077),
             "Viman Nagar": (18.5679, 73.9143), "Shivajinagar": (18.5314, 73.8446)},
}
