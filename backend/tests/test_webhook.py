"""Tests for the /webhook endpoint — HMAC verification and payload routing."""

import hashlib
import hmac
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import main


SECRET = "testsecret"
VALID_PAYLOAD = {
    "event": "messages",
    "message": {
        "content": {"type": "text", "text": "flights from SEA to NYC"},
        "sender": {"id": "sender-123"},
    },
    "space": {"chatGuid": "any;-;+12065551234"},
}


def _sign(body: bytes, secret: str = SECRET) -> str:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return f"v0={digest}"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "_WEBHOOK_SECRET", SECRET)

    # Mock the RocketRide client so the lifespan doesn't try to connect
    mock_rr = AsyncMock()
    mock_rr.connect = AsyncMock()
    mock_rr.disconnect = AsyncMock()
    mock_rr.use = AsyncMock(return_value={"token": "fake-token"})
    mock_rr.chat = AsyncMock(return_value={"answers": ["test answer"]})

    with patch("main.RocketRideClient", return_value=mock_rr):
        with TestClient(main.app, raise_server_exceptions=False) as c:
            yield c


class TestWebhookHMAC:
    def test_valid_signature_returns_200(self, client):
        body = json.dumps(VALID_PAYLOAD).encode()
        r = client.post("/webhook", content=body,
                        headers={"x-spectrum-signature": _sign(body)})
        assert r.status_code == 200

    def test_wrong_signature_returns_403(self, client):
        body = json.dumps(VALID_PAYLOAD).encode()
        r = client.post("/webhook", content=body,
                        headers={"x-spectrum-signature": "v0=badhash"})
        assert r.status_code == 403

    def test_no_signature_header_passes_through(self, client):
        # When no sig header is present the current code logs a warning and allows
        body = json.dumps(VALID_PAYLOAD).encode()
        r = client.post("/webhook", content=body)
        assert r.status_code == 200

    def test_photon_signature_header_also_accepted(self, client):
        body = json.dumps(VALID_PAYLOAD).encode()
        r = client.post("/webhook", content=body,
                        headers={"x-photon-signature": _sign(body)})
        assert r.status_code == 200

    def test_raw_hex_signature_without_v0_prefix_accepted(self, client):
        body = json.dumps(VALID_PAYLOAD).encode()
        raw_hex = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
        r = client.post("/webhook", content=body,
                        headers={"x-spectrum-signature": raw_hex})
        assert r.status_code == 200


class TestWebhookPayloadRouting:
    def test_non_messages_event_returns_200_silently(self, client):
        body = json.dumps({"event": "ping"}).encode()
        r = client.post("/webhook", content=body,
                        headers={"x-spectrum-signature": _sign(body)})
        assert r.status_code == 200

    def test_non_text_message_returns_200_silently(self, client):
        payload = {
            "event": "messages",
            "message": {"content": {"type": "image"}, "sender": {"id": "x"}},
            "space": {"id": "s"},
        }
        body = json.dumps(payload).encode()
        r = client.post("/webhook", content=body,
                        headers={"x-spectrum-signature": _sign(body)})
        assert r.status_code == 200

    def test_empty_text_returns_200_silently(self, client):
        payload = {
            "event": "messages",
            "message": {"content": {"type": "text", "text": "   "}, "sender": {"id": "x"}},
            "space": {"id": "s"},
        }
        body = json.dumps(payload).encode()
        r = client.post("/webhook", content=body,
                        headers={"x-spectrum-signature": _sign(body)})
        assert r.status_code == 200

    def test_valid_text_message_triggers_background_task(self, client, monkeypatch):
        called_with = {}

        def capture_task(coro):
            called_with["coro"] = coro
            coro.close()  # prevent "coroutine was never awaited" warning

        monkeypatch.setattr("asyncio.create_task", capture_task)
        body = json.dumps(VALID_PAYLOAD).encode()
        client.post("/webhook", content=body,
                    headers={"x-spectrum-signature": _sign(body)})
        assert "coro" in called_with

    def test_chat_guid_preferred_over_space_id(self, client, monkeypatch):
        """space.chatGuid takes priority over space.id for chat routing."""
        mock_handler = AsyncMock()
        monkeypatch.setattr(main, "_handle_webhook_message", mock_handler)

        payload = {
            "event": "messages",
            "message": {"content": {"type": "text", "text": "SEA to NYC"}, "sender": {"id": "s"}},
            "space": {"id": "space-id", "chatGuid": "any;-;+14251234567"},
        }
        body = json.dumps(payload).encode()

        with patch("asyncio.create_task", side_effect=lambda c: c.close()):
            client.post("/webhook", content=body,
                        headers={"x-spectrum-signature": _sign(body)})

        mock_handler.assert_called_once()
        _query, _sender, chat_id = mock_handler.call_args.args
        assert chat_id == "any;-;+14251234567"
