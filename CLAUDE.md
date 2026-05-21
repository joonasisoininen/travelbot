# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project overview

TravelBot is a hyper-personal travel shopping assistant built for HackWithSeattle 2026. Users text their travel request via iMessage and receive personalized flight recommendations sourced from Skiplagged (hidden-city deals) and synthesized by a RocketRide AI agent.

**Stack:**
- `backend/` — Python FastAPI service that fetches Skiplagged data and runs the RocketRide pipeline
- `bot/` — TypeScript Node.js service using Photon `spectrum-ts` for iMessage integration

## Commands

```bash
# Install
cd backend && pip install -r requirements.txt
cd bot && bun install

# Run backend (port 8000)
cd backend && uvicorn main:app --reload --port 8000

# Run bot
cd bot && bun dev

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
         → Skiplagged API (backend/skiplagged.py) — enriches prompt with real flight data
         → RocketRide chat pipeline (backend/travel_pipeline.py)
              agent_rocketride node + Claude (llm_anthropic) + memory
         → synthesized recommendation
         → message.reply() back to iMessage
```

## Key files

| File | Role |
|------|------|
| `backend/main.py` | FastAPI app; `POST /search` orchestrates everything |
| `backend/flights.py` | `search_all()` runs all three sources in parallel; `format_for_prompt()` renders context block |
| `backend/skiplagged.py` | Source 1 — hidden-city deals via unofficial endpoint |
| `backend/kiwi_client.py` | Source 2 — virtual interlining via Kiwi Tequila API |
| `backend/amadeus_client.py` | Source 3 — standard fares via Amadeus Self-Service SDK |
| `backend/travel_pipeline.py` | RocketRide pipeline dict + agent instructions |
| `bot/src/index.ts` | Spectrum app; receives iMessage, calls backend, replies |

## RocketRide pipeline format

Pipelines are Python dicts (not `.pipe` files) passed directly to `client.use(pipeline=...)`. The pipeline has three layers:

1. **Source** — `chat` provider (receives questions via `client.chat()`)
2. **Agent** — `agent_rocketride` with instructions + controlled sub-nodes (LLM, memory)
3. **Response** — `response_answers` collects the agent's `answers` lane

Control nodes (LLM, memory, tools) attach via `"control": [{"classType": "llm"|"memory"|"tool", "from": "agent_id"}]`.

## RocketRide client pattern

```python
from rocketride import RocketRideClient, Question
from travel_pipeline import get_travel_pipeline

client = RocketRideClient(uri=ROCKETRIDE_URI, auth=ROCKETRIDE_APIKEY)
await client.connect()
result = await client.use(pipeline=get_travel_pipeline())
token = result["token"]

question = Question()
question.addQuestion("your prompt here")
response = await client.chat(token=token, question=question)
answer = response["data"]["answer"].getText()

await client.terminate(token)
await client.disconnect()
```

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

`terminal` provider mirrors iMessage locally — use it for development without needing iMessage credentials.

## Environment setup

Copy `.env.example` to `.env` in the repo root. The backend reads it via `python-dotenv`. The bot reads it as shell environment variables (set them before running or use a `.env` loader).

Required:
- `ROCKETRIDE_APIKEY` + at least one LLM key (`ROCKETRIDE_ANTHROPIC_KEY` preferred)
- `PROJECT_ID` + `PROJECT_SECRET` from [app.photon.codes](https://app.photon.codes) (promo: `HACKWITHPHOTON`)

## Flight sources

All three sources are queried in parallel via `asyncio.gather` in `flights.py`. Each silently returns `[]` on failure — the agent prompt includes whichever sources responded.

**Shared flight dict schema** (all sources output this):
```python
{
    "source": "skiplagged" | "kiwi" | "amadeus",
    "price_usd": float,
    "airlines": str,           # comma-separated carrier codes/names
    "duration_min": int,
    "depart": str,             # ISO datetime or time string
    "arrive": str,
    "stops": int,
    "is_hidden_city": bool,    # Skiplagged only
    "is_virtual_interline": bool,  # Kiwi only
    "deep_link": str,          # booking URL when available
}
```

**Geo-pricing**: After aggregation, `flights.py` appends estimated savings for India, Turkey, Indonesia, Mexico — based on published airline geo-pricing research (5–18% savings typical). These are transparent estimates, not live queries; users need a VPN to actually book at those prices.

**Amadeus test env**: The free dev tier returns cached/synthetic flight data, not live prices. Good enough for demo. Upgrade to production in the Amadeus dashboard for real data.

**Kiwi API key**: Register free at tequila.kiwi.com. The `apikey` goes in the `apikey` request header (not `Authorization`). Date format is `dd/mm/yyyy`.

**Skiplagged**: Unofficial endpoint — silently fails if they change the schema. Update field names in `skiplagged.py:search_flights()` if needed.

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
