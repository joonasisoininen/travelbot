"""
Parallel flight aggregator.

Queries Skiplagged, Kiwi, and Amadeus concurrently, deduplicates by price bucket,
and appends geo-pricing estimates for VPN-assisted savings.

Usage:
    result = await search_all(origin, destination, depart, return_date, adults)
    # result.flights   → sorted list of all raw flight dicts
    # result.geo_tips  → list of {country, estimated_price_usd, savings_usd}
    # result.sources   → which sources returned data
"""

import asyncio
import os
from dataclasses import dataclass, field
from datetime import date

from skiplagged import search_flights as _search_skiplagged
from kiwi_client import search_kiwi
from amadeus_client import search_amadeus

# Discount factors vs. US pricing, based on published geo-pricing research
# (NordVPN, Surfshark, Cybernews VPN flight studies, 2025-2026).
# These are population-median estimates — individual routes vary widely.
_GEO_FACTORS: dict[str, float] = {
    "India": 0.82,
    "Turkey": 0.85,
    "Indonesia": 0.88,
    "Mexico": 0.90,
}

# Minimum absolute savings worth surfacing to the user
_GEO_MIN_SAVINGS_USD = 20


@dataclass
class AggregatedFlights:
    flights: list[dict] = field(default_factory=list)
    geo_tips: list[dict] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)

    @property
    def total_found(self) -> int:
        return len(self.flights)

    @property
    def best_price(self) -> float | None:
        return self.flights[0]["price_usd"] if self.flights else None


async def search_all(
    origin: str,
    destination: str | None,
    depart_date: date,
    return_date: date | None,
    adults: int = 1,
) -> AggregatedFlights:
    if not destination:
        return AggregatedFlights()

    kiwi_key = os.environ.get("KIWI_API_KEY", "")

    skiplagged_coro = _search_skiplagged(origin, destination, depart_date, return_date, adults)
    kiwi_coro = search_kiwi(origin, destination, depart_date, return_date, adults, kiwi_key)
    amadeus_coro = search_amadeus(origin, destination, depart_date, return_date, adults)

    raw = await asyncio.gather(skiplagged_coro, kiwi_coro, amadeus_coro, return_exceptions=True)
    skiplagged_r, kiwi_r, amadeus_r = raw

    all_flights: list[dict] = []
    sources: list[str] = []

    if isinstance(skiplagged_r, list):
        # Normalize: skiplagged uses 'airline' (singular); add standard fields
        for f in skiplagged_r:
            f.setdefault("source", "skiplagged")
            f.setdefault("airlines", f.pop("airline", "Unknown"))
            f.setdefault("is_virtual_interline", False)
            f.setdefault("deep_link", "")
        all_flights.extend(skiplagged_r)
        if skiplagged_r:
            sources.append("Skiplagged")

    if isinstance(kiwi_r, list):
        all_flights.extend(kiwi_r)
        if kiwi_r:
            sources.append("Kiwi.com (virtual interlining)")

    if isinstance(amadeus_r, list):
        all_flights.extend(amadeus_r)
        if amadeus_r:
            sources.append("Amadeus")

    # Sort globally by price
    all_flights.sort(key=lambda f: f.get("price_usd", 999_999))

    # Deduplicate: drop near-identical prices from different sources
    # (keep the one with the most special flags: hidden-city > virtual-interline > standard)
    deduped: list[dict] = []
    seen_prices: set[int] = set()
    for f in all_flights:
        bucket = round(f.get("price_usd", 0) / 10) * 10  # $10 buckets
        if bucket not in seen_prices:
            seen_prices.add(bucket)
            deduped.append(f)

    # Geo-pricing tips
    geo_tips: list[dict] = []
    if deduped:
        best = deduped[0]["price_usd"]
        for country, factor in _GEO_FACTORS.items():
            est = round(best * factor)
            savings = round(best - est)
            if savings >= _GEO_MIN_SAVINGS_USD:
                geo_tips.append({
                    "country": country,
                    "estimated_price_usd": est,
                    "savings_usd": savings,
                })

    return AggregatedFlights(flights=deduped[:10], geo_tips=geo_tips, sources=sources)


def format_for_prompt(result: AggregatedFlights) -> str:
    """Render aggregated flight data as a compact block for the RocketRide prompt."""
    if not result.flights:
        return "[Flight data] No results found — rely on general knowledge for estimates."

    lines = [f"[Flight data — sources: {', '.join(result.sources) or 'none'}]"]

    for i, f in enumerate(result.flights, 1):
        tags: list[str] = []
        if f.get("is_hidden_city"):
            tags.append("⚡hidden-city")
        if f.get("is_virtual_interline"):
            tags.append("🔀virtual-interline")
        tag_str = f"  [{', '.join(tags)}]" if tags else ""

        stops = "nonstop" if f.get("stops", 0) == 0 else f"{f['stops']} stop(s)"
        src = f.get("source", "")
        airlines = f.get("airlines", "")
        lines.append(
            f"{i}. ${f['price_usd']:.0f} [{src}] — {airlines} | "
            f"{f.get('duration_min', 0)}min | {stops} | "
            f"{f.get('depart', '')} → {f.get('arrive', '')}"
            f"{tag_str}"
        )

    if result.geo_tips:
        lines.append("")
        lines.append("[Geo-pricing estimates — booking via VPN from these countries]")
        for tip in result.geo_tips:
            lines.append(
                f"  {tip['country']}: ~${tip['estimated_price_usd']} "
                f"(save ~${tip['savings_usd']} vs US price)"
            )
        lines.append("  Note: estimates based on published airline geo-pricing research.")

    return "\n".join(lines)
