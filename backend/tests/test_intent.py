"""Tests for _extract_travel_intent — pure regex/date logic in main.py."""

from datetime import date, timedelta
from unittest.mock import patch

import pytest

# Import only the function; FastAPI app is built at module level but
# the lifespan (RocketRide connect) only runs when uvicorn starts.
from main import _extract_travel_intent


class TestAirportCodeExtraction:
    def test_two_codes_gives_origin_and_destination(self):
        r = _extract_travel_intent("fly from SEA to NYC next month")
        assert r["origin"] == "SEA"
        assert r["destination"] == "NYC"

    def test_common_english_words_not_treated_as_codes(self):
        # "FLY", "THE", "AND" etc. must not pollute code extraction
        r = _extract_travel_intent("fly the way and go SEA to NYC")
        assert r["origin"] == "SEA"
        assert r["destination"] == "NYC"

    def test_order_is_preserved(self):
        r = _extract_travel_intent("JFK to LAX")
        assert r["origin"] == "JFK"
        assert r["destination"] == "LAX"

    def test_single_code_becomes_origin_destination_none(self):
        # Only one IATA code found → origin=that code, destination=None
        r = _extract_travel_intent("cheap flights LAX")
        assert r["origin"] == "LAX"
        assert r["destination"] is None

    def test_no_codes_defaults_sea_origin(self):
        r = _extract_travel_intent("I want to go somewhere warm")
        assert r["origin"] == "SEA"
        assert r["destination"] is None

    def test_codes_extracted_case_insensitively_from_input(self):
        r = _extract_travel_intent("sea to nyc")
        assert r["origin"] == "SEA"
        assert r["destination"] == "NYC"

    def test_more_than_two_codes_uses_first_two(self):
        r = _extract_travel_intent("SEA to ORD to JFK")
        assert r["origin"] == "SEA"
        assert r["destination"] == "ORD"


class TestAdultCountExtraction:
    def test_adults_keyword(self):
        assert _extract_travel_intent("2 adults flying SEA to NYC")["adults"] == 2

    def test_people_keyword(self):
        assert _extract_travel_intent("3 people SEA NYC")["adults"] == 3

    def test_passenger_keyword(self):
        assert _extract_travel_intent("1 passenger SEA NYC")["adults"] == 1

    def test_person_keyword(self):
        assert _extract_travel_intent("4 person trip SEA NYC")["adults"] == 4

    def test_default_one_adult_when_no_match(self):
        assert _extract_travel_intent("flights from SEA to NYC")["adults"] == 1


class TestDateCalculation:
    def test_depart_is_30_days_from_today(self):
        today = date.today()
        r = _extract_travel_intent("SEA to NYC")
        assert r["depart"] == today + timedelta(days=30)

    def test_return_is_7_days_after_depart(self):
        r = _extract_travel_intent("SEA to NYC")
        assert r["return_date"] == r["depart"] + timedelta(days=7)
