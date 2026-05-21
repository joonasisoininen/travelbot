# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project overview

TravelBot is a hyper-personal travel shopping assistant built for HackWithSeattle 2026. Users text their travel request via iMessage and receive personalized flight recommendations sourced from Skiplagged (hidden-city deals) and synthesized by a RocketRide AI agent backed by MiniMax.

**Stack:**
- `backend/` — Python FastAPI service that fetches flight data and runs the RocketRide pipeline
- `bot/` — TypeScript Node.js service using Photon `spectrum-ts` for iMessage integration
- `demo.pipe` — RocketRide pipeline definition (visual editor + live request path)

## Commands

```bash
# Install
cd backend && pip install -r requirements.txt
cd bot && bun install

# Run backend (port 8000) — requires RocketRide engine running in VS Code
cd backend && uvicorn main:app --reload --port 8000

# Run bot
cd bot && bun --env-file=../.env dev

# Run both together
make dev   # uses make -j2

# Hit the API directly (test without bot)
curl -X POST http://localhost:8000/search \
  -H "Content-Type: application/json" \
  -d '{"query": "flights from SEA to NYC next month, 2 people, $600 budget"}'
```

## Architecture & data flow

```
iMessage → Photon Spectrum (bot/src/index.ts)
         → POST /search (backend/main.py)
         → Skiplagged + Kiwi + Amadeus (backend/flights.py) — parallel flight search
         → RocketRide pipeline (demo.pipe)
              chat_1 → agent_rocketride_1 (MiniMax-M2.5 via llm_openai_1) + memory_internal_1
              → response_answers_1
         → synthesized recommendation
         → message.reply() back to iMessage
```

## Key files

| File | Role |
|------|------|
| `backend/main.py` | FastAPI app; connects to RocketRide at startup, `POST /search` orchestrates everything |
| `backend/flights.py` | `search_all()` runs all three sources in parallel; `format_for_prompt()` renders context block |
| `backend/skiplagged.py` | Source 1 — hidden-city deals via unofficial endpoint |
| `backend/kiwi_client.py` | Source 2 — virtual interlining via Kiwi Tequila API |
| `backend/amadeus_client.py` | Source 3 — standard fares via Amadeus Self-Service SDK |
| `backend/travel_pipeline.py` | `TRAVEL_AGENT_INSTRUCTIONS` constant (now only used as reference; instructions live in `demo.pipe`) |
| `demo.pipe` | RocketRide pipeline — chat → agent_rocketride → response_answers; llm_openai (MiniMax custom profile) + memory_internal via control |
| `bot/src/index.ts` | Spectrum app; receives iMessage, calls backend, replies |

## RocketRide pipeline (demo.pipe)

Pipeline structure: `chat_1` → `agent_rocketride_1` → `response_answers_1`, with `llm_openai_1` and `memory_internal_1` wired via `control`.

The `llm_openai_1` node uses `profile: "custom"` with:
- `model: "MiniMax-M2.5"`
- `apikey: "${ROCKETRIDE_MINIMAX_KEY}"` (substituted from `.env` by Python SDK)
- `base_url: "https://api.minimaxi.chat/v1"` (custom field — requires patched engine, see below)

**Engine patch 1 — `base_url` support**: `nodes/llm_openai/openai_client.py` was patched to read `base_url` from node config and pass it to `ChatOpenAI`. File:
```
~/Library/Application Support/Code/User/globalStorage/rocketride.rocketride/engines/server-v3.1.2--484db9c5/nodes/llm_openai/openai_client.py
```
Re-apply if engine updates: add `base_url = config.get('base_url') or None` and pass `base_url=base_url` to `ChatOpenAI` when set.

**Engine patch 2 — MiniMax JSON fallback**: `nodes/agent_rocketride/rocketride_agent.py` was patched to handle models (like MiniMax-M2.5) that don't reliably output JSON. Without this patch, `agent_rocketride` returns `LLM error: Failed to get valid JSON response` because MiniMax outputs plain text instead of the required JSON planning format. File:
```
~/Library/Application Support/Code/User/globalStorage/rocketride.rocketride/engines/server-v3.1.2--484db9c5/nodes/agent_rocketride/rocketride_agent.py
```
Two changes (search for these lines to re-apply):
1. In `_run()`, the `except Exception as exc` handler: change `return f'LLM error: {exc}', trace` → `break` (falls through to synthesis)
2. In `_synthesize()`, `q.role = ...` line: change `'You are a helpful assistant.'` → `self._instructions[0] if self._instructions else 'You are a helpful assistant.'`

## RocketRide client pattern (current)

```python
from contextlib import asynccontextmanager
from rocketride import RocketRideClient
from rocketride.schema import Question

_rr_client: RocketRideClient | None = None
_rr_token: str | None = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global _rr_client, _rr_token
    _rr_client = RocketRideClient()  # reads ROCKETRIDE_URI + ROCKETRIDE_APIKEY from .env
    await _rr_client.connect()
    result = await _rr_client.use(filepath="../demo.pipe", use_existing=True)
    _rr_token = result["token"]
    yield
    await _rr_client.disconnect()

# Per-request call:
question = Question()
question.addQuestion(user_query)
question.addContext(flight_data_text)
question.addContext(intent_text)
response = await _rr_client.chat(token=_rr_token, question=question)
answer = response["answers"][0]
```

**Critical rules:**
- `response["answers"][0]` — correct. NOT `response["data"]["answer"].getText()`
- Start pipeline ONCE at startup with `use_existing=True`; reuse `_rr_token` per request
- `filepath` is relative to CWD when uvicorn starts (`backend/`), so `"../demo.pipe"`

## Photon Spectrum pattern

```typescript
import { Spectrum } from "spectrum-ts";
import { imessage } from "spectrum-ts/providers/imessage";

const app = await Spectrum({ projectId, projectSecret, providers: [imessage.config()] });

for await (const [space, message] of app.messages) {
  if (message.content.type !== "text") continue;
  await space.responding(async () => {
    await message.reply("response here");
  });
}
```

**iMessage status**: The bot currently fails with `SpectrumCloudError: iMessage is not enabled for this project`. The Photon dashboard iMessage toggle is ON but the API returns 403. This is an unresolved Photon routing issue. Use `terminal` provider for local dev testing.

## Environment setup

`.env` lives at repo root. The backend reads it via `python-dotenv`; the bot reads it via `bun --env-file=../.env`.

Required vars:
```
ROCKETRIDE_URI=http://localhost:5565
ROCKETRIDE_APIKEY=localdev123
ROCKETRIDE_MINIMAX_KEY=<minimax api key>   # used for ${ROCKETRIDE_MINIMAX_KEY} substitution in demo.pipe
MINIMAX_API_KEY=<same value>               # legacy, kept for reference
PROJECT_ID=<photon project id>
PROJECT_SECRET=<photon project secret>
```

RocketRide engine must be running (VS Code extension, connected, port 5565).

## Flight sources

All three sources are queried in parallel via `asyncio.gather` in `flights.py`. Each silently returns `[]` on failure — the agent prompt includes whichever sources responded.

**Shared flight dict schema** (all sources output this):
```python
{
    "source": "skiplagged" | "kiwi" | "amadeus",
    "price_usd": float,
    "airlines": str,
    "duration_min": int,
    "depart": str,
    "arrive": str,
    "stops": int,
    "is_hidden_city": bool,
    "is_virtual_interline": bool,
    "deep_link": str,
}
```

**Geo-pricing**: `flights.py` appends estimated savings for India, Turkey, Indonesia, Mexico (5–18%). Transparent estimates; users need a VPN to book at those prices.

**Amadeus test env**: Free dev tier returns synthetic data. Upgrade to production in Amadeus dashboard for real prices.

**Kiwi API key**: Register at tequila.kiwi.com. Key goes in `apikey` header (not `Authorization`). Date format `dd/mm/yyyy`.

**Skiplagged**: Unofficial endpoint — silently fails if schema changes.

<!-- ROCKETRIDE:BEGIN -->

# RocketRide — AI Pipeline Builder

Use RocketRide when building AI pipelines, document processing, RAG systems, or data integration.

## Documentation

Full docs: `.rocketride/docs/`

**Read the relevant doc(s) before generating any RocketRide code.**

| File                              | Read when...                                                      |
| --------------------------------- | ----------------------------------------------------------------- |
| ROCKETRIDE_README.md              | Starting any RocketRide work — overview + mandatory setup steps   |
| ROCKETRIDE_QUICKSTART.md          | Writing first pipeline — complete working examples (Python & TS)  |
| ROCKETRIDE_PIPELINE_RULES.md      | Defining pipelines — structure, lane wiring, config rules         |
| ROCKETRIDE_COMPONENT_REFERENCE.md | Choosing/configuring components — all providers and config fields |
| ROCKETRIDE_COMMON_MISTAKES.md     | Before finalizing — known pitfalls to avoid                       |
| ROCKETRIDE_python_API.md          | Python SDK — client methods, types, patterns                      |
| ROCKETRIDE_typescript_API.md      | TypeScript SDK — client methods, types, patterns                  |

## Before Writing ANY RocketRide Code

1. Read `.rocketride/docs/ROCKETRIDE_README.md` for mandatory setup requirements
2. Read the relevant API doc (Python or TypeScript) for your language
3. Read `.rocketride/docs/ROCKETRIDE_PIPELINE_RULES.md` + `.rocketride/docs/ROCKETRIDE_COMPONENT_REFERENCE.md`
4. Read `.rocketride/docs/ROCKETRIDE_COMMON_MISTAKES.md` before finalizing
<!-- ROCKETRIDE:END -->
