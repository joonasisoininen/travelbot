.PHONY: install backend bot dev test

install:
	cd backend && pip install -r requirements.txt
	cd bot && bun install

backend:
	cd backend && uvicorn main:app --reload --port 8000

bot:
	cd bot && bun --env-file=../.env dev

test:
	cd backend && /Library/Frameworks/Python.framework/Versions/3.10/bin/python3.10 -m pytest tests/ -v

# Run backend and bot concurrently (requires GNU make or `make -j2`)
dev:
	$(MAKE) -j2 backend bot
