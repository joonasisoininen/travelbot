"""Tests for flights.py — aggregation, dedup, geo-pricing, and prompt formatting."""

from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio

from flights import AggregatedFlights, format_for_prompt, search_all, _GEO_MIN_SAVINGS_USD


def _flight(price: float, source: str = "test", **kwargs) -> dict:
    return {
        "source": source,
        "price_usd": price,
        "airlines": "TestAir",
        "duration_min": 300,
        "depart": "08:00",
        "arrive": "11:00",
        "stops": 0,
        "is_hidden_city": False,
        "is_virtual_interline": False,
        "deep_link": "",
        **kwargs,
    }


TODAY = date.today()
DEPART = TODAY + timedelta(days=30)
RETURN = DEPART + timedelta(days=7)


# ---------------------------------------------------------------------------
# AggregatedFlights dataclass
# ---------------------------------------------------------------------------

class TestAggregatedFlights:
    def test_empty_total_found(self):
        assert AggregatedFlights().total_found == 0

    def test_empty_best_price(self):
        assert AggregatedFlights().best_price is None

    def test_total_found_counts_flights(self):
        agg = AggregatedFlights(flights=[_flight(200), _flight(300)])
        assert agg.total_found == 2

    def test_best_price_is_first_flight(self):
        agg = AggregatedFlights(flights=[_flight(150), _flight(250)])
        assert agg.best_price == 150


# ---------------------------------------------------------------------------
# format_for_prompt
# ---------------------------------------------------------------------------

class TestFormatForPrompt:
    def test_empty_returns_no_results_message(self):
        out = format_for_prompt(AggregatedFlights())
        assert "No results" in out

    def test_includes_price(self):
        agg = AggregatedFlights(flights=[_flight(350)], sources=["TestSource"])
        out = format_for_prompt(agg)
        assert "$350" in out

    def test_includes_source(self):
        agg = AggregatedFlights(flights=[_flight(350)], sources=["Skiplagged"])
        assert "Skiplagged" in format_for_prompt(agg)

    def test_hidden_city_tag(self):
        agg = AggregatedFlights(flights=[_flight(300, is_hidden_city=True)])
        assert "⚡hidden-city" in format_for_prompt(agg)

    def test_virtual_interline_tag(self):
        agg = AggregatedFlights(flights=[_flight(300, is_virtual_interline=True)])
        assert "🔀virtual-interline" in format_for_prompt(agg)

    def test_no_tags_on_standard_flight(self):
        out = format_for_prompt(AggregatedFlights(flights=[_flight(300)]))
        assert "⚡" not in out
        assert "🔀" not in out

    def test_nonstop_label(self):
        agg = AggregatedFlights(flights=[_flight(300, stops=0)])
        assert "nonstop" in format_for_prompt(agg)

    def test_stop_count_label(self):
        agg = AggregatedFlights(flights=[_flight(300, stops=2)])
        assert "2 stop" in format_for_prompt(agg)

    def test_geo_tips_section_appended(self):
        tips = [{"country": "India", "estimated_price_usd": 270, "savings_usd": 30}]
        agg = AggregatedFlights(flights=[_flight(300)], geo_tips=tips)
        out = format_for_prompt(agg)
        assert "Geo-pricing" in out
        assert "India" in out
        assert "$270" in out

    def test_no_geo_tips_section_when_empty(self):
        agg = AggregatedFlights(flights=[_flight(300)], geo_tips=[])
        assert "Geo-pricing" not in format_for_prompt(agg)


# ---------------------------------------------------------------------------
# search_all — deduplication and geo-pricing (sources mocked)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
class TestSearchAll:
    async def test_no_destination_returns_empty(self):
        result = await search_all("SEA", None, DEPART, RETURN)
        assert result.total_found == 0
        assert result.sources == []

    async def test_aggregates_results_from_all_sources(self):
        with (
            patch("flights._search_skiplagged", new=AsyncMock(return_value=[_flight(300, source="skiplagged")])),
            patch("flights.search_kiwi", new=AsyncMock(return_value=[_flight(320, source="kiwi")])),
            patch("flights.search_amadeus", new=AsyncMock(return_value=[_flight(340, source="amadeus")])),
        ):
            result = await search_all("SEA", "NYC", DEPART, RETURN)
        assert result.total_found == 3

    async def test_dedup_drops_flight_in_same_10_dollar_bucket(self):
        # $300 and $304 are both in the $300 bucket → keep only first seen after sort
        with (
            patch("flights._search_skiplagged", new=AsyncMock(return_value=[_flight(300)])),
            patch("flights.search_kiwi", new=AsyncMock(return_value=[_flight(304)])),
            patch("flights.search_amadeus", new=AsyncMock(return_value=[])),
        ):
            result = await search_all("SEA", "NYC", DEPART, RETURN)
        assert result.total_found == 1

    async def test_dedup_keeps_flights_in_different_buckets(self):
        # $300 and $315 are in different $10 buckets → both kept
        with (
            patch("flights._search_skiplagged", new=AsyncMock(return_value=[_flight(300)])),
            patch("flights.search_kiwi", new=AsyncMock(return_value=[_flight(315)])),
            patch("flights.search_amadeus", new=AsyncMock(return_value=[])),
        ):
            result = await search_all("SEA", "NYC", DEPART, RETURN)
        assert result.total_found == 2

    async def test_results_sorted_by_price_ascending(self):
        with (
            patch("flights._search_skiplagged", new=AsyncMock(return_value=[_flight(500)])),
            patch("flights.search_kiwi", new=AsyncMock(return_value=[_flight(200)])),
            patch("flights.search_amadeus", new=AsyncMock(return_value=[_flight(350)])),
        ):
            result = await search_all("SEA", "NYC", DEPART, RETURN)
        prices = [f["price_usd"] for f in result.flights]
        assert prices == sorted(prices)

    async def test_failed_source_does_not_block_others(self):
        with (
            patch("flights._search_skiplagged", new=AsyncMock(side_effect=Exception("network error"))),
            patch("flights.search_kiwi", new=AsyncMock(return_value=[_flight(320)])),
            patch("flights.search_amadeus", new=AsyncMock(return_value=[])),
        ):
            result = await search_all("SEA", "NYC", DEPART, RETURN)
        assert result.total_found == 1

    async def test_geo_tips_generated_when_savings_meet_minimum(self):
        # At $500, India factor 0.82 → ~$410, savings ~$90 — well above $20 minimum
        with (
            patch("flights._search_skiplagged", new=AsyncMock(return_value=[_flight(500)])),
            patch("flights.search_kiwi", new=AsyncMock(return_value=[])),
            patch("flights.search_amadeus", new=AsyncMock(return_value=[])),
        ):
            result = await search_all("SEA", "NYC", DEPART, RETURN)
        assert len(result.geo_tips) > 0
        countries = [t["country"] for t in result.geo_tips]
        assert "India" in countries

    async def test_geo_tips_empty_when_savings_below_minimum(self):
        # At $22, India factor 0.82 → ~$18, savings ~$4 — below $20 minimum
        with (
            patch("flights._search_skiplagged", new=AsyncMock(return_value=[_flight(22)])),
            patch("flights.search_kiwi", new=AsyncMock(return_value=[])),
            patch("flights.search_amadeus", new=AsyncMock(return_value=[])),
        ):
            result = await search_all("SEA", "NYC", DEPART, RETURN)
        assert result.geo_tips == []

    async def test_skiplagged_airline_field_normalized_to_airlines(self):
        # skiplagged returns 'airline' (singular); search_all normalises to 'airlines'
        skiplagged_raw = [{
            "source": "skiplagged",
            "price_usd": 300,
            "airline": "Alaska",  # singular — the raw skiplagged field
            "duration_min": 300,
            "depart": "08:00",
            "arrive": "11:00",
            "stops": 0,
            "is_hidden_city": False,
            "is_virtual_interline": False,
            "deep_link": "",
        }]
        with (
            patch("flights._search_skiplagged", new=AsyncMock(return_value=skiplagged_raw)),
            patch("flights.search_kiwi", new=AsyncMock(return_value=[])),
            patch("flights.search_amadeus", new=AsyncMock(return_value=[])),
        ):
            result = await search_all("SEA", "NYC", DEPART, RETURN)
        f = result.flights[0]
        assert "airlines" in f
        assert f["airlines"] == "Alaska"
        assert "airline" not in f

    async def test_source_names_populated(self):
        with (
            patch("flights._search_skiplagged", new=AsyncMock(return_value=[_flight(300)])),
            patch("flights.search_kiwi", new=AsyncMock(return_value=[_flight(400)])),
            patch("flights.search_amadeus", new=AsyncMock(return_value=[])),
        ):
            result = await search_all("SEA", "NYC", DEPART, RETURN)
        assert "Skiplagged" in result.sources
        assert "Kiwi.com (virtual interlining)" in result.sources
        assert "Amadeus" not in result.sources  # returned empty
