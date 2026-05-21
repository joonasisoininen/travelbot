"""
Amadeus Self-Service Flight Offers Search client.

Covers 400+ airlines including 130+ LCCs. Free developer tier available at
https://developers.amadeus.com — sign up, create an app, grab client_id/secret.

Test environment (default) returns cached/synthetic data — sufficient for hackathon.
Production requires upgrading the app in the Amadeus dashboard.

Set AMADEUS_CLIENT_ID and AMADEUS_CLIENT_SECRET in .env.

The amadeus SDK is synchronous (uses requests internally), so we wrap calls
in asyncio.to_thread to avoid blocking the FastAPI event loop.
"""

import asyncio
import re
import os
from datetime import date

try:
    from amadeus import Client, ResponseError

    _SDK_AVAILABLE = True
except ImportError:
    _SDK_AVAILABLE = False


def _make_client() -> "Client | None":
    if not _SDK_AVAILABLE:
        return None
    client_id = os.environ.get("AMADEUS_CLIENT_ID")
    client_secret = os.environ.get("AMADEUS_CLIENT_SECRET")
    if not client_id or not client_secret:
        return None
    return Client(client_id=client_id, client_secret=client_secret)


def _iso_duration_to_minutes(duration: str) -> int:
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?", duration or "")
    if not m:
        return 0
    return int(m.group(1) or 0) * 60 + int(m.group(2) or 0)


def _fetch_amadeus(params: dict) -> list[dict]:
    """Synchronous Amadeus call — run via asyncio.to_thread."""
    amadeus = _make_client()
    if not amadeus:
        return []

    try:
        response = amadeus.shopping.flight_offers_search.get(**params)
    except Exception:
        return []

    flights = []
    for offer in (response.data or [])[:5]:
        try:
            price = float(offer["price"]["total"])
            itinerary = offer["itineraries"][0]
            segments = itinerary["segments"]
            airlines = list(dict.fromkeys(s["carrierCode"] for s in segments))

            flights.append({
                "source": "amadeus",
                "price_usd": price,
                "airlines": ", ".join(airlines),
                "duration_min": _iso_duration_to_minutes(itinerary["duration"]),
                "depart": segments[0]["departure"]["at"],
                "arrive": segments[-1]["arrival"]["at"],
                "stops": len(segments) - 1,
                "is_hidden_city": False,
                "is_virtual_interline": False,
                "deep_link": "",
            })
        except (KeyError, TypeError, ValueError):
            continue

    return sorted(flights, key=lambda f: f["price_usd"])


async def search_amadeus(
    origin: str,
    destination: str,
    depart_date: date,
    return_date: date | None,
    adults: int = 1,
) -> list[dict]:
    params: dict = {
        "originLocationCode": origin.upper(),
        "destinationLocationCode": destination.upper(),
        "departureDate": depart_date.isoformat(),
        "adults": adults,
        "max": 5,
        "currencyCode": "USD",
    }
    if return_date:
        params["returnDate"] = return_date.isoformat()

    return await asyncio.to_thread(_fetch_amadeus, params)
