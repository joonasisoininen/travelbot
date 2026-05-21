.PHONY: install backend bot dev

install:
	cd backend && pip install -r requirements.txt
	cd bot && bun install

backend:
	cd backend && uvicorn main:app --reload --port 8000

bot:
	cd bot && bun dev

# Run backend and bot concurrently (requires GNU make or `make -j2`)
dev:
	$(MAKE) -j2 backend bot
