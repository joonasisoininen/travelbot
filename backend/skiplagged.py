"""
Skiplagged flight search client — hidden-city ticketing deals.

Skiplagged finds routes where the layover city is cheaper as a destination than
booking it directly (e.g. SEA→LAX booked as SEA→LAX→NYC when SEA→NYC is cheap).

Note: Skiplagged does not publish an official API. This calls the same endpoint
their web app uses. Silent failure on any error — the aggregator falls back
to Kiwi + Amadeus. Only use carry-on luggage on hidden-city itineraries.
"""

import httpx
from datetime import date

SKIPLAGGED_SEARCH_URL = "https://skiplagged.com/api/search.php"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Referer": "https://skiplagged.com/",
    "Accept-Language": "en-US,en;q=0.9",
}


async def search_flights(
    origin: str,
    destination: str,
    depart_date: date,
    return_date: date | None,
    adults: int = 1,
) -> list[dict]:
    """
    Returns up to 5 cheapest Skiplagged results (including hidden-city deals).

    Output schema matches the shared flight dict used by flights.py:
    source, price_usd, airlines, flight_number, duration_min, depart, arrive,
    stops, is_hidden_city, is_virtual_interline, deep_link.
    """
    params: dict = {
        "from": origin.upper(),
        "to": destination.upper(),
        "depart": depart_date.isoformat(),
        "adultsCount": adults,
        "format": "v2",
    }
    if return_date:
        params["return"] = return_date.isoformat()

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(SKIPLAGGED_SEARCH_URL, params=params, headers=_HEADERS)
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        return []

    flights = []
    trips = data.get("trips", []) or data.get("itineraries", [])
    for trip in trips[:5]:
        try:
            price = trip.get("min_price") or trip.get("price", 0)
            seg = (trip.get("segments") or trip.get("legs") or [{}])[0]
            flights.append({
                "source": "skiplagged",
                "price_usd": price,
                "airlines": seg.get("airline", "Unknown"),
                "flight_number": seg.get("flight_number", ""),
                "duration_min": seg.get("duration_seconds", 0) // 60,
                "depart": seg.get("departure_time", ""),
                "arrive": seg.get("arrival_time", ""),
                "stops": seg.get("stops", 0),
                "is_hidden_city": bool(trip.get("is_hidden_city", False)),
                "is_virtual_interline": False,
                "deep_link": trip.get("url", ""),
            })
        except (KeyError, TypeError, IndexError):
            continue

    return sorted(flights, key=lambda f: f["price_usd"])
