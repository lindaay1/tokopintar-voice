"""Smoke tests for the TokoPintar Voice server (no secrets, no network)."""

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from catalog import build_catalog_text, lookup_order  # noqa: E402
from main import app  # noqa: E402

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_index_page():
    response = client.get("/")
    assert response.status_code == 200
    assert "TokoPintar Voice" in response.text


def test_voice_twiml_contains_conversation_relay():
    response = client.post("/voice")
    assert response.status_code == 200
    assert "ConversationRelay" in response.text
    assert 'language="id-ID"' in response.text
    assert "wss://" in response.text
    assert "TokoPintar" in response.text or "Tari" in response.text


def test_outbound_without_credentials_returns_503():
    response = client.post("/outbound", json={"to": "+6281234567890"})
    assert response.status_code == 503


def test_catalog_lists_products():
    text = build_catalog_text()
    assert "Keripik Singkong Balado" in text
    assert "lima belas ribu rupiah" in text


def test_order_lookup_known_and_unknown():
    assert "TP-1001" in lookup_order("TP-1001")
    assert "sudah dikirim" in lookup_order("TP-1001")
    assert "tidak menemukan" in lookup_order("TP-9999")


def test_websocket_prompt_flow():
    """Drive a full prompt round-trip over the WebSocket with a stubbed LLM."""
    import main as server_module

    async def fake_stream(websocket, call_sid, messages):
        await websocket.send_text(
            json.dumps({"type": "text", "token": "Halo, ada yang bisa saya bantu?", "last": True})
        )
        session = server_module.SESSIONS.get(call_sid)
        if session is not None:
            session["messages"].append(
                {"role": "assistant", "content": "Halo, ada yang bisa saya bantu?"}
            )
            session["last_reply"] = "Halo, ada yang bisa saya bantu?"

    original_stream = server_module._stream_llm
    server_module._stream_llm = fake_stream
    try:
        with client.websocket_connect("/ws") as websocket:
            websocket.send_text(json.dumps({"type": "setup", "callSid": "CAtest123"}))
            websocket.send_text(
                json.dumps({"type": "prompt", "voicePrompt": "Halo, ada kopi apa saja?"})
            )
            reply = json.loads(websocket.receive_text())
            assert reply["type"] == "text"
            assert reply["last"] is True
            assert "Halo" in reply["token"]
    finally:
        server_module._stream_llm = original_stream
