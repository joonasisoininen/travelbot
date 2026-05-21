"""
TravelBot FastAPI backend.

Receives a travel query from the Spectrum bot, fetches flight data from
Skiplagged + Kiwi + Amadeus in parallel, enriches the question with that data,
then runs the RocketRide agent pipeline (demo.pipe) for synthesis.

Run: uvicorn main:app --reload --port 8000
"""

import asyncio
import hashlib
import hmac
import json
import os
import re
from contextlib import asynccontextmanager
from datetime import date, timedelta

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel
from rocketride import RocketRideClient
from rocketride.schema import Question

from flights import search_all, format_for_prompt

load_dotenv()

_rr_client: RocketRideClient | None = None
_rr_token: str | None = None

# Webhook signing secret (set after registering webhook with Photon)
_WEBHOOK_SECRET = os.getenv("PHOTON_WEBHOOK_SECRET", "")

# Bot reply URL — the TypeScript bot exposes a /send endpoint
_BOT_URL = os.getenv("BOT_URL", "http://localhost:3001")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _rr_client, _rr_token
    _rr_client = RocketRideClient()  # reads ROCKETRIDE_URI + ROCKETRIDE_APIKEY from .env
    await _rr_client.connect()
    result = await _rr_client.use(filepath="../demo.pipe", use_existing=True)
    _rr_token = result["token"]
    print(f"[rocketride] pipeline ready, token={_rr_token}")
    yield
    if _rr_client:
        await _rr_client.disconnect()


app = FastAPI(title="TravelBot API", lifespan=lifespan)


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

# Common English 3-letter words that aren't airport codes — filter before code extraction
_COMMON_WORDS = {
    "THE", "AND", "FOR", "NOT", "YOU", "ARE", "CAN", "HAS", "WAS", "ALL", "ITS",
    "HAD", "HER", "HIM", "HIS", "HOW", "OUR", "OUT", "WHO", "GET", "GOT", "USE",
    "TWO", "WAY", "MAY", "SAY", "SET", "NEW", "PUT", "OWN", "TOO", "TRY", "HIT",
    "LET", "BUT", "NOW", "OLD", "SEE", "FEW", "FAR", "OFF", "RUN", "END", "BIG",
    "ONE", "FLY", "AGO", "AGE", "AID", "AIM", "AIR", "ACE", "ACT", "BAD", "ODD",
    "DAY", "SIT", "TAX", "PAY", "RAW", "LOW", "TOP", "SIX", "TEN", "WIN",
}


def _extract_travel_intent(query: str) -> dict:
    raw_codes = _AIRPORT_RE.findall(query.upper())
    codes = [c for c in raw_codes if c not in _COMMON_WORDS]
    today = date.today()
    depart = today + timedelta(days=30)

    adults_match = _ADULTS_RE.search(query)
    one_way = bool(re.search(r"\bone[\s-]?way\b", query, re.I))

    return {
        "origin": codes[0] if len(codes) >= 1 else "SEA",
        "destination": codes[1] if len(codes) >= 2 else None,
        "depart": depart,
        "return_date": None if one_way else depart + timedelta(days=7),
        "adults": int(adults_match.group(1)) if adults_match else 1,
    }


# ---------------------------------------------------------------------------
# RocketRide pipeline call
# ---------------------------------------------------------------------------


async def run_travel_pipeline(query: str, flight_data_text: str, intent_text: str) -> str:
    if _rr_client is None or _rr_token is None:
        raise RuntimeError("RocketRide pipeline not initialized")

    question = Question()
    question.addQuestion(query)
    question.addContext(flight_data_text)
    question.addContext(intent_text)

    response = await _rr_client.chat(token=_rr_token, question=question)

    if "answers" not in response or not response["answers"]:
        raise RuntimeError("No answer returned from RocketRide pipeline")

    return response["answers"][0]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/webhook")
async def webhook(request: Request):
    body = await request.body()

    # Log all headers so we can learn Photon's exact signature header/format
    print(f"[webhook] headers: { {k: v for k, v in request.headers.items()} }")
    print(f"[webhook] body: {body[:500]}")

    # Verify HMAC signature when secret is configured
    if _WEBHOOK_SECRET:
        sig_header = (
            request.headers.get("x-spectrum-signature")
            or request.headers.get("x-photon-signature")
            or request.headers.get("x-webhook-signature")
            or ""
        )
        digest = hmac.new(_WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
        expected_v0 = "v0=" + digest
        expected_raw = digest
        print(f"[webhook] sig_header={sig_header!r} expected_v0={expected_v0!r}")
        if sig_header and sig_header not in (expected_v0, expected_raw):
            print("[webhook] HMAC mismatch — blocking")
            return Response(status_code=403)
        elif not sig_header:
            print("[webhook] no signature header found — allowing through for debugging")

    payload = json.loads(body)
    print(f"[webhook] event={payload.get('event')} keys={list(payload.keys())}")
    if payload.get("event") != "messages":
        return Response(status_code=200)

    msg = payload.get("message", {})
    space = payload.get("space", {})
    if msg.get("content", {}).get("type") != "text":
        return Response(status_code=200)

    query = msg["content"].get("text", "").strip()
    sender = msg.get("sender", {}).get("id", "user")
    chat_id = space.get("id") or space.get("chatGuid") or sender

    if not query:
        return Response(status_code=200)

    # Process async — return 200 immediately so Photon doesn't retry
    asyncio.create_task(_handle_webhook_message(query, sender, chat_id))
    return Response(status_code=200)


async def _handle_webhook_message(query: str, sender: str, chat_id: str):
    import httpx
    try:
        intent = _extract_travel_intent(query)
        flight_data = await search_all(
            origin=intent["origin"],
            destination=intent["destination"],
            depart_date=intent["depart"],
            return_date=intent["return_date"],
            adults=intent["adults"],
        )
        answer = await run_travel_pipeline(
            query,
            format_for_prompt(flight_data),
            f"origin={intent['origin']}, destination={intent.get('destination','?')}, "
            f"depart={intent['depart']}, return={intent['return_date']}, travelers={intent['adults']}",
        )
        footer = f"\n\n📊 Searched {flight_data.total_found} flight options" if flight_data.total_found > 0 else ""
        print(f"[webhook] sending reply to {chat_id}")
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(f"{_BOT_URL}/send", json={"chatId": chat_id, "text": answer + footer})
            print(f"[webhook] bot /send → {r.status_code} {r.text[:120]}")
    except Exception as exc:
        print(f"[webhook] error handling message: {exc}")
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(f"{_BOT_URL}/send", json={
                    "chatId": chat_id,
                    "text": "Sorry, something went wrong. Try again in a moment.",
                })
        except Exception:
            pass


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

    flight_data_text = format_for_prompt(flight_data)
    intent_text = (
        f"Extracted intent: origin={intent['origin']}, "
        f"destination={intent.get('destination', 'unspecified')}, "
        f"depart={intent['depart']}, return={intent['return_date']}, "
        f"travelers={intent['adults']}"
    )

    try:
        answer = await run_travel_pipeline(req.query, flight_data_text, intent_text)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Pipeline error: {exc}") from exc

    return SearchResponse(
        answer=answer,
        flights_found=flight_data.total_found,
        sources=flight_data.sources,
    )
