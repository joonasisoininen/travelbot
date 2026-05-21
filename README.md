# travelbot

Hyper-personal travel shopping assistant for HackWithSeattle 2026.

Text your travel request via iMessage → get personalized flight deals (including Skiplagged hidden-city options) synthesized by a RocketRide AI agent.

## Quick start

```bash
cp .env.example .env   # fill in your keys
make install
make dev               # starts backend (port 8000) + bot
```

## Credentials needed

| Service | Where to get |
|---------|-------------|
| RocketRide | [rocketride.ai](https://rocketride.ai) |
| Anthropic (Claude) | [console.anthropic.com](https://console.anthropic.com) |
| Photon Spectrum | [app.photon.codes](https://app.photon.codes) — promo code `HACKWITHPHOTON` |

See `CLAUDE.md` for full architecture and development guide.
