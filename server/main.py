"""TokoPintar Voice — real-time Indonesian voice AI hotline for small online shops.

Built for the Twilio Voice AI Hackathon (Devpost, Track 1: The Voice AI Agent).

Flow:
    Caller --(phone)--> Twilio number --(ConversationRelay, wss)--> this server
    This server: receives transcripts -> Gemini (via LiteLLM) -> sends text back
    Twilio handles ASR (speech-to-text) and TTS (text-to-speech) in Indonesian.

Endpoints:
    GET  /health     Health check (also used by the Render keep-alive monitor).
    GET  /           Small status page.
    POST /voice      Returns TwiML with <ConversationRelay> for incoming calls.
    WS   /ws         ConversationRelay WebSocket (setup / prompt / interrupt / dtmf).
    POST /outbound   Optional: trigger an outbound call to a judge's phone number
                     (requires Twilio credentials; used as the judging fallback).
"""

import asyncio
import json
import logging
import os
from typing import Any

import litellm
from dotenv import load_dotenv
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, Response

from .prompts import SYSTEM_PROMPT, WELCOME_GREETING
from .catalog import build_catalog_text, lookup_order

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("tokopintar-voice")

PORT = int(os.getenv("PORT", "8080"))
LLM_MODEL = os.getenv("LLM_MODEL", "gemini/gemini-2.0-flash")
PUBLIC_WS_HOST = os.getenv("PUBLIC_WS_HOST", "")  # e.g. tokopintar-voice.onrender.com
TTS_PROVIDER = os.getenv("TTS_PROVIDER", "google")
TTS_VOICE = os.getenv("TTS_VOICE", "id-ID-Standard-A")
TTS_LANGUAGE = os.getenv("TTS_LANGUAGE", "id-ID")
TRANSCRIPTION_PROVIDER = os.getenv("TRANSCRIPTION_PROVIDER", "google")
SPEECH_MODEL = os.getenv("SPEECH_MODEL", "phone_call")
MAX_HISTORY_TURNS = int(os.getenv("MAX_HISTORY_TURNS", "10"))

TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_NUMBER = os.getenv("TWILIO_NUMBER", "")

app = FastAPI(title="TokoPintar Voice")

# call_sid -> {"messages": [...], "task": asyncio.Task | None, "last_reply": str}
SESSIONS: dict[str, dict[str, Any]] = {}


def _ws_url(request: Request) -> str:
    host = PUBLIC_WS_HOST or request.headers.get("host", f"localhost:{PORT}")
    return f"wss://{host}/ws"


def _twiml(ws_url: str) -> str:
    greeting = WELCOME_GREETING.replace('"', "&quot;")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        "  <Connect>\n"
        f'    <ConversationRelay url="{ws_url}" '
        f'welcomeGreeting="{greeting}" '
        f'language="{TTS_LANGUAGE}" '
        f'ttsProvider="{TTS_PROVIDER}" voice="{TTS_VOICE}" '
        f'transcriptionProvider="{TRANSCRIPTION_PROVIDER}" '
        f'speechModel="{SPEECH_MODEL}" '
        'interruptByDtmf="true" />\n'
        "  </Connect>\n"
        "</Response>"
    )


@app.get("/health")
async def health() -> JSONResponse:
    return JSONResponse({"status": "ok", "service": "tokopintar-voice"})


@app.get("/", response_class=HTMLResponse)
async def index() -> str:
    return (
        "<h1>TokoPintar Voice</h1>"
        "<p>Real-time Indonesian voice AI hotline for small online shops.</p>"
        "<p>Built for the Twilio Voice AI Hackathon (Track 1).</p>"
        "<p>Health: <a href='/health'>/health</a> | "
        "Voice webhook: POST /voice | WebSocket: /ws</p>"
    )


@app.post("/voice")
async def voice(request: Request) -> Response:
    """Return TwiML that connects the incoming call to ConversationRelay."""
    xml = _twiml(_ws_url(request))
    return Response(content=xml, media_type="text/xml")


@app.post("/outbound")
async def outbound(request: Request) -> JSONResponse:
    """Trigger an outbound call from the Twilio number to a given phone number.

    Body: {"to": "+6281234567890"}
    Judging fallback: if judges prefer to be called instead of dialling in.
    Requires TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_NUMBER.
    """
    if not (TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_NUMBER):
        return JSONResponse(
            {"error": "Twilio credentials not configured on the server"},
            status_code=503,
        )
    from twilio.rest import Client

    body = await request.json()
    to = str(body.get("to", "")).strip()
    if not to:
        return JSONResponse({"error": "Missing 'to' phone number"}, status_code=400)
    client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
    ws_url = _ws_url(request)
    call = client.calls.create(
        to=to,
        from_=TWILIO_NUMBER,
        twiml=(
            "<Response><Connect>"
            f'<ConversationRelay url="{ws_url}" welcomeGreeting="{WELCOME_GREETING}" '
            f'language="{TTS_LANGUAGE}" ttsProvider="{TTS_PROVIDER}" '
            f'voice="{TTS_VOICE}" transcriptionProvider="{TRANSCRIPTION_PROVIDER}" '
            f'speechModel="{SPEECH_MODEL}" interruptByDtmf="true" />'
            "</Connect></Response>"
        ),
    )
    return JSONResponse({"status": "calling", "call_sid": call.sid, "to": to})


async def _llm_reply(messages: list[dict[str, str]]) -> str:
    """One non-streaming LLM call (used for short replies / fallbacks)."""
    response = await litellm.acompletion(model=LLM_MODEL, messages=messages)
    return str(response.choices[0].message.content or "")


async def _stream_llm(
    websocket: WebSocket, call_sid: str, messages: list[dict[str, str]]
) -> None:
    """Stream the LLM reply to Twilio as text tokens."""
    full_reply = ""
    try:
        stream = await litellm.acompletion(
            model=LLM_MODEL, messages=messages, stream=True
        )
        async for chunk in stream:
            delta = chunk.choices[0].delta.content or ""
            if not delta:
                continue
            full_reply += delta
            await websocket.send_text(
                json.dumps({"type": "text", "token": delta, "last": False})
            )
    except asyncio.CancelledError:
        logger.info("LLM stream cancelled (caller interrupted) for %s", call_sid)
        raise
    except Exception as exc:  # noqa: BLE001 - keep the call alive on LLM errors
        logger.exception("LLM error on %s: %s", call_sid, exc)
        full_reply = (
            "Maaf, saya sedang mengalami gangguan sebentar. "
            "Boleh diulangi pertanyaannya?"
        )
        await websocket.send_text(
            json.dumps({"type": "text", "token": full_reply, "last": False})
        )
    finally:
        await websocket.send_text(
            json.dumps({"type": "text", "token": "", "last": True})
        )
        session = SESSIONS.get(call_sid)
        if session is not None and full_reply:
            session["messages"].append({"role": "assistant", "content": full_reply})
            session["last_reply"] = full_reply


def _maybe_answer_from_catalog(text: str) -> str | None:
    """Answer order-status questions from the demo catalog without the LLM.

    Callers say e.g. 'cek pesanan TP-1001' / 'status order TP-1002'.
    Returns None when the message is not an order-status question.
    """
    lowered = text.lower()
    if "tp-" not in lowered and "pesanan" not in lowered and "order" not in lowered:
        return None
    import re

    match = re.search(r"tp-?\s?(\d+)", lowered)
    if not match:
        return (
            "Boleh sebutkan nomor pesanannya? Contohnya TP-1001, "
            "diucapkan: T P satu nol nol satu."
        )
    order_id = f"TP-{match.group(1)}"
    return lookup_order(order_id)


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await websocket.accept()
    call_sid: str | None = None
    try:
        while True:
            data = await websocket.receive_text()
            message = json.loads(data)
            mtype = message.get("type")

            if mtype in ("connected", "setup"):
                call_sid = message.get("callSid") or message.get("call_sid")
                if not call_sid:
                    continue
                SESSIONS[call_sid] = {
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {
                            "role": "system",
                            "content": "Katalog produk toko hari ini:\n"
                            + build_catalog_text(),
                        },
                    ],
                    "task": None,
                    "last_reply": "",
                }
                logger.info("Call started: %s", call_sid)

            elif mtype == "prompt":
                if not call_sid or call_sid not in SESSIONS:
                    continue
                session = SESSIONS[call_sid]
                # Stop any reply still being generated (caller spoke again).
                if session.get("task") and not session["task"].done():
                    session["task"].cancel()
                voice_prompt = str(message.get("voicePrompt", "")).strip()
                if not voice_prompt:
                    continue
                logger.info("Prompt (%s): %s", call_sid, voice_prompt)
                session["messages"].append({"role": "user", "content": voice_prompt})

                direct = _maybe_answer_from_catalog(voice_prompt)
                if direct is not None:
                    session["messages"].append(
                        {"role": "assistant", "content": direct}
                    )
                    session["last_reply"] = direct
                    await websocket.send_text(
                        json.dumps({"type": "text", "token": direct, "last": True})
                    )
                    continue

                # Keep history bounded so latency and cost stay low.
                history = session["messages"][-MAX_HISTORY_TURNS * 2 - 2 :]
                session["task"] = asyncio.create_task(
                    _stream_llm(websocket, call_sid, history)
                )
                try:
                    await session["task"]
                except asyncio.CancelledError:
                    pass

            elif mtype == "interrupt":
                if call_sid and call_sid in SESSIONS:
                    task = SESSIONS[call_sid].get("task")
                    if task and not task.done():
                        task.cancel()
                logger.info("Caller interrupted TTS (%s)", call_sid)

            elif mtype == "dtmf":
                digit = str(message.get("digit", ""))
                logger.info("DTMF %s (%s)", digit, call_sid)
                if digit == "0" and call_sid and call_sid in SESSIONS:
                    closing = (
                        "Baik, terima kasih sudah menelepon TokoPintar. "
                        "Admin kami akan segera menghubungi Anda kembali. "
                        "Selamat berbelanja, sampai jumpa!"
                    )
                    await websocket.send_text(
                        json.dumps({"type": "text", "token": closing, "last": True})
                    )
                    await websocket.send_text(
                        json.dumps(
                            {"type": "end", "reason": "caller asked for a human"}
                        )
                    )
                elif digit == "1" and call_sid and call_sid in SESSIONS:
                    last = SESSIONS[call_sid].get("last_reply") or (
                        "Maaf, belum ada yang bisa saya ulangi."
                    )
                    await websocket.send_text(
                        json.dumps({"type": "text", "token": last, "last": True})
                    )

            elif mtype == "error":
                logger.warning(
                    "ConversationRelay error (%s): %s",
                    call_sid,
                    message.get("description"),
                )
            else:
                logger.info("Unhandled message type %s (%s)", mtype, call_sid)
    except WebSocketDisconnect:
        logger.info("WebSocket closed (%s)", call_sid)
    finally:
        if call_sid:
            session = SESSIONS.pop(call_sid, None)
            if session and session.get("task") and not session["task"].done():
                session["task"].cancel()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=PORT)
