"""
TravelBot FastAPI backend.

Receives a travel query from the Spectrum bot, fetches flight data from
Skiplagged + Kiwi + Amadeus in parallel, enriches the prompt with that data
plus geo-pricing tips, then runs the RocketRide agent pipeline for synthesis.

Run: uvicorn main:app --reload --port 8000
"""

import os
import re
from datetime import date, timedelta

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from flights import search_all, format_for_prompt
from travel_pipeline import TRAVEL_AGENT_INSTRUCTIONS

load_dotenv()

app = FastAPI(title="TravelBot API")


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class SearchRequest(BaseModel):
    query: str
    sender: str = "user"


class SearchResponse(BaseModel):
    answer: str
    flights_found: int = 0
    sources: list[str] = []


# ---------------------------------------------------------------------------
# Intent extraction
# ---------------------------------------------------------------------------

_AIRPORT_RE = re.compile(r"\b([A-Z]{3})\b")
_ADULTS_RE = re.compile(r"(\d+)\s+(?:adult|person|people|passenger)", re.I)


def _extract_travel_intent(query: str) -> dict:
    codes = _AIRPORT_RE.findall(query.upper())
    today = date.today()
    depart = today + timedelta(days=30)

    adults_match = _ADULTS_RE.search(query)

    return {
        "origin": codes[0] if len(codes) >= 1 else "SEA",
        "destination": codes[1] if len(codes) >= 2 else None,
        "depart": depart,
        "return_date": depart + timedelta(days=7),
        "adults": int(adults_match.group(1)) if adults_match else 1,
    }


# ---------------------------------------------------------------------------
# MiniMax LLM call
# ---------------------------------------------------------------------------

_MINIMAX_KEY = os.getenv("MINIMAX_API_KEY", "")
_MINIMAX_URL = "https://api.minimaxi.chat/v1/chat/completions"


async def run_travel_pipeline(enriched_prompt: str) -> str:
    if not _MINIMAX_KEY:
        raise RuntimeError("Set MINIMAX_API_KEY in your .env")
    payload = {
        "model": "MiniMax-M2.5",
        "messages": [
            {"role": "system", "content": TRAVEL_AGENT_INSTRUCTIONS},
            {"role": "user", "content": enriched_prompt},
        ],
    }
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            _MINIMAX_URL,
            headers={"Authorization": f"Bearer {_MINIMAX_KEY}", "Content-Type": "application/json"},
            json=payload,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/search", response_model=SearchResponse)
async def search(req: SearchRequest):
    if not req.query.strip():
        raise HTTPException(status_code=400, detail="query is required")

    intent = _extract_travel_intent(req.query)

    flight_data = await search_all(
        origin=intent["origin"],
        destination=intent["destination"],
        depart_date=intent["depart"],
        return_date=intent["return_date"],
        adults=intent["adults"],
    )

    enriched_prompt = (
        f"User request: {req.query}\n\n"
        f"{format_for_prompt(flight_data)}\n\n"
        f"Extracted intent: origin={intent['origin']}, "
        f"destination={intent.get('destination', 'unspecified')}, "
        f"depart={intent['depart']}, return={intent['return_date']}, "
        f"travelers={intent['adults']}"
    )

    try:
        answer = await run_travel_pipeline(enriched_prompt)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Pipeline error: {exc}") from exc

    return SearchResponse(
        answer=answer,
        flights_found=flight_data.total_found,
        sources=flight_data.sources,
    )
