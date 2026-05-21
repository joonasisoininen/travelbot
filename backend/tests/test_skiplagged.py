"""Tests for skiplagged.py — response parsing with mocked HTTP."""

from datetime import date, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from skiplagged import search_flights

DEPART = date.today() + timedelta(days=30)
RETURN = DEPART + timedelta(days=7)

_TRIPS_RESPONSE = {
    "trips": [
        {
            "min_price": 289,
            "is_hidden_city": True,
            "url": "https://skiplagged.com/flights/SEA/NYC",
            "segments": [{
                "airline": "Alaska",
                "flight_number": "AS123",
                "duration_seconds": 18000,
                "departure_time": "2026-06-20T08:00",
                "arrival_time": "2026-06-20T16:00",
                "stops": 0,
            }],
        },
        {
            "min_price": 340,
            "is_hidden_city": False,
            "url": "",
            "segments": [{
                "airline": "Delta",
                "flight_number": "DL456",
                "duration_seconds": 21600,
                "departure_time": "2026-06-20T10:00",
                "arrival_time": "2026-06-20T19:00",
                "stops": 1,
            }],
        },
    ]
}


def _make_mock_response(json_data: dict, status: int = 200):
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = json_data
    resp.raise_for_status = MagicMock()
    return resp


def _patch_httpx(response):
    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.get = AsyncMock(return_value=response)
    return patch("skiplagged.httpx.AsyncClient", return_value=mock_client)


@pytest.mark.asyncio
class TestSearchFlights:
    async def test_parses_trips_format(self):
        resp = _make_mock_response(_TRIPS_RESPONSE)
        with _patch_httpx(resp):
            flights = await search_flights("SEA", "NYC", DEPART, RETURN)
        assert len(flights) == 2

    async def test_price_extracted(self):
        resp = _make_mock_response(_TRIPS_RESPONSE)
        with _patch_httpx(resp):
            flights = await search_flights("SEA", "NYC", DEPART, RETURN)
        assert flights[0]["price_usd"] == 289

    async def test_airline_extracted(self):
        resp = _make_mock_response(_TRIPS_RESPONSE)
        with _patch_httpx(resp):
            flights = await search_flights("SEA", "NYC", DEPART, RETURN)
        assert flights[0]["airlines"] == "Alaska"

    async def test_hidden_city_flag_preserved(self):
        resp = _make_mock_response(_TRIPS_RESPONSE)
        with _patch_httpx(resp):
            flights = await search_flights("SEA", "NYC", DEPART, RETURN)
        assert flights[0]["is_hidden_city"] is True
        assert flights[1]["is_hidden_city"] is False

    async def test_duration_converted_from_seconds(self):
        resp = _make_mock_response(_TRIPS_RESPONSE)
        with _patch_httpx(resp):
            flights = await search_flights("SEA", "NYC", DEPART, RETURN)
        assert flights[0]["duration_min"] == 300  # 18000s / 60

    async def test_sorted_by_price_ascending(self):
        resp = _make_mock_response(_TRIPS_RESPONSE)
        with _patch_httpx(resp):
            flights = await search_flights("SEA", "NYC", DEPART, RETURN)
        prices = [f["price_usd"] for f in flights]
        assert prices == sorted(prices)

    async def test_source_field_is_skiplagged(self):
        resp = _make_mock_response(_TRIPS_RESPONSE)
        with _patch_httpx(resp):
            flights = await search_flights("SEA", "NYC", DEPART, RETURN)
        assert all(f["source"] == "skiplagged" for f in flights)

    async def test_virtual_interline_always_false(self):
        resp = _make_mock_response(_TRIPS_RESPONSE)
        with _patch_httpx(resp):
            flights = await search_flights("SEA", "NYC", DEPART, RETURN)
        assert all(f["is_virtual_interline"] is False for f in flights)

    async def test_parses_itineraries_format(self):
        """Skiplagged sometimes uses 'itineraries' key instead of 'trips'."""
        data = {
            "itineraries": [
                {
                    "price": 299,
                    "is_hidden_city": False,
                    "url": "",
                    "legs": [{"airline": "United", "duration_seconds": 14400,
                               "departure_time": "", "arrival_time": "", "stops": 0}],
                }
            ]
        }
        resp = _make_mock_response(data)
        with _patch_httpx(resp):
            flights = await search_flights("SEA", "NYC", DEPART, RETURN)
        assert len(flights) == 1
        assert flights[0]["price_usd"] == 299

    async def test_returns_empty_on_http_error(self):
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        mock_client.get = AsyncMock(side_effect=Exception("connection timeout"))
        with patch("skiplagged.httpx.AsyncClient", return_value=mock_client):
            flights = await search_flights("SEA", "NYC", DEPART, RETURN)
        assert flights == []

    async def test_returns_empty_on_malformed_json(self):
        resp = _make_mock_response({"unexpected_key": []})
        with _patch_httpx(resp):
            flights = await search_flights("SEA", "NYC", DEPART, RETURN)
        assert flights == []

    async def test_capped_at_five_results(self):
        data = {
            "trips": [
                {"min_price": 100 + i, "is_hidden_city": False, "url": "",
                 "segments": [{"airline": "Air", "duration_seconds": 3600,
                                "departure_time": "", "arrival_time": "", "stops": 0}]}
                for i in range(10)
            ]
        }
        resp = _make_mock_response(data)
        with _patch_httpx(resp):
            flights = await search_flights("SEA", "NYC", DEPART, RETURN)
        assert len(flights) <= 5
