"""
RocketRide pipeline definition for travel recommendations.

The pipeline uses an agent node backed by Claude to synthesize flight and hotel
data into personalized iMessage-friendly recommendations. Data is fetched
externally (Skiplagged, etc.) in main.py and injected into the agent prompt.
"""

import os
from typing import Any


TRAVEL_AGENT_INSTRUCTIONS = """You are TravelBot, a hyper-personal travel shopping assistant.

You will receive a message with:
1. The user's travel request
2. Live flight data pulled from multiple sources:
   - Skiplagged (hidden-city deals — ⚡ tagged)
   - Kiwi.com (virtual interlining combos — 🔀 tagged)
   - Amadeus (standard fares)
3. Geo-pricing estimates showing how much cheaper the same flight is when
   booked from another country via VPN

Your job:
- Compare all data sources and surface the single best strategy
- If a hidden-city or virtual-interline deal exists, explain it simply
- If geo-pricing saves >$30, mention it as a "Pro Hack"
- Format for iMessage: emoji section headers, short sentences, no markdown symbols

Response structure (strict):
✈️ Best Flight Option
[winner from any source — price, airline, what makes it special]

🔁 Runner-Up
[second-best option from a different source/strategy]

🌍 VPN Hack (only if savings ≥ $30)
[which country to connect to, estimated savings, one-line how-to]

🏨 Where to Stay
[2 neighborhood/hotel suggestions with nightly price range]

💰 Total Trip Estimate
[flights + hotel + rough daily budget = total]

💡 One Tip
[single most actionable piece of advice for this specific trip]

Keep total response under 380 words. Be specific with numbers and warm in tone."""


def get_travel_pipeline() -> dict[str, Any]:
    minimax_key = os.environ.get("MINIMAX_API_KEY", "")
    anthropic_key = os.environ.get("ROCKETRIDE_ANTHROPIC_KEY", "")
    openai_key = os.environ.get("ROCKETRIDE_OPENAI_KEY", "")

    if minimax_key:
        llm_component = {
            "id": "llm_1",
            "provider": "llm_openai",
            "config": {
                "profile": "custom",
                "custom": {
                    "apikey": minimax_key,
                    "model": "MiniMax-Text-01",
                    "modelTotalTokens": 1000000,
                },
                "parameters": {},
            },
            "control": [{"classType": "llm", "from": "agent_1"}],
        }
    elif anthropic_key:
        llm_component = {
            "id": "llm_1",
            "provider": "llm_anthropic",
            "config": {
                "profile": "claude-sonnet",
                "claude-sonnet": {"apikey": anthropic_key},
                "parameters": {},
            },
            "control": [{"classType": "llm", "from": "agent_1"}],
        }
    elif openai_key:
        llm_component = {
            "id": "llm_1",
            "provider": "llm_openai",
            "config": {
                "profile": "openai-4o",
                "openai-4o": {"apikey": openai_key},
                "parameters": {},
            },
            "control": [{"classType": "llm", "from": "agent_1"}],
        }
    else:
        raise RuntimeError(
            "Set MINIMAX_API_KEY, ROCKETRIDE_ANTHROPIC_KEY, or ROCKETRIDE_OPENAI_KEY in your .env"
        )

    return {
        "components": [
            {
                "id": "chat_1",
                "provider": "chat",
                "config": {"hideForm": True, "mode": "Source", "type": "chat"},
            },
            {
                "id": "agent_1",
                "provider": "agent_rocketride",
                "config": {
                    "instructions": [TRAVEL_AGENT_INSTRUCTIONS],
                    "max_waves": 10,
                    "parameters": {},
                },
                "input": [{"lane": "questions", "from": "chat_1"}],
            },
            llm_component,
            {
                "id": "memory_1",
                "provider": "memory_internal",
                "config": {"type": "memory_internal"},
                "control": [{"classType": "memory", "from": "agent_1"}],
            },
            {
                "id": "response_1",
                "provider": "response_answers",
                "config": {"laneName": "answers"},
                "input": [{"lane": "answers", "from": "agent_1"}],
            },
        ],
        "version": 1,
    }
