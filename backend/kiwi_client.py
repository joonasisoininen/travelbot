"""
Kiwi Tequila API client — virtual interlining flight search.

Virtual interlining: Kiwi combines flights from airlines that don't normally
sell together (e.g. Ryanair + Delta), often 20-40% cheaper than standard routes.
Kiwi also provides its own disruption protection on self-transfer itineraries.

Sign up at https://tequila.kiwi.com to get a free API key.
Set KIWI_API_KEY in .env.
"""

import httpx
from datetime import date

TEQUILA_URL = "https://api.tequila.kiwi.com/v2/search"


async def search_kiwi(
    origin: str,
    destination: str,
    depart_date: date,
    return_date: date | None,
    adults: int = 1,
    api_key: str = "",
) -> list[dict]:
    """
    Returns up to 5 cheapest options from Kiwi, including virtual-interline combos.

    Each result has: source, price_usd, airlines, duration_min, depart, arrive,
    stops, is_virtual_interline, deep_link.
    """
    if not api_key:
        return []

    params: dict = {
        "fly_from": origin.upper(),
        "fly_to": destination.upper(),
        "date_from": depart_date.strftime("%d/%m/%Y"),
        "date_to": depart_date.strftime("%d/%m/%Y"),
        "adults": adults,
        "curr": "USD",
        "limit": 5,
        "max_stopovers": 2,
        "flight_type": "round" if return_date else "oneway",
    }
    if return_date:
        params["return_from"] = return_date.strftime("%d/%m/%Y")
        params["return_to"] = return_date.strftime("%d/%m/%Y")

    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.get(
                TEQUILA_URL,
                params=params,
                headers={"apikey": api_key},
            )
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        return []

    flights = []
    for item in data.get("data", [])[:5]:
        try:
            route = item.get("route", [])
            outbound = [seg for seg in route if not seg.get("return", 0)]
            if not outbound:
                continue

            airlines = list(dict.fromkeys(seg.get("airline", "") for seg in outbound))
            is_vi = len(set(airlines)) > 1  # multiple carriers = virtual interline

            flights.append({
                "source": "kiwi",
                "price_usd": item.get("price", 0),
                "airlines": ", ".join(filter(None, airlines)),
                "duration_min": item.get("duration", {}).get("departure", 0) // 60,
                "depart": outbound[0].get("local_departure", ""),
                "arrive": outbound[-1].get("local_arrival", ""),
                "stops": len(outbound) - 1,
                "is_hidden_city": False,
                "is_virtual_interline": is_vi,
                "deep_link": item.get("deep_link", ""),
            })
        except (KeyError, TypeError, IndexError):
            continue

    return sorted(flights, key=lambda f: f["price_usd"])
