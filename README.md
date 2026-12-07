# TokoPintar Voice

A real-time Indonesian voice AI hotline for small online shops — built for the
[Twilio Voice AI Hackathon](https://twilio.devpost.com/) (Track 1: The Voice AI Agent).

Callers phone a Twilio number and talk to **Tari**, a voice assistant that
answers product questions, takes orders, and checks order status — in Bahasa
Indonesia. It runs on [Twilio Conversation Relay](https://www.twilio.com/docs/voice/conversationrelay)
(Twilio handles speech-to-text and text-to-speech) with Google Gemini as the
brain, connected over a WebSocket.

```
Caller --(phone)--> Twilio number --(ConversationRelay, wss)--> FastAPI server
                                                              --> Gemini (LiteLLM)
```

## Try it

Call the Twilio number listed on our Devpost submission (or use the outbound
trigger below) and try:

- *"Ada keripik singkong nggak?"* — ask about a product
- *"Saya mau pesan dua kopi robusta"* — place an order
- *"Cek pesanan TP-1001"* — check a demo order status
- Press `1` to hear the last reply again, `0` to speak to a human

Demo shop: **Toko Bu Linda** (fictional catalog in `server/catalog.py`).
Demo order numbers: `TP-1001`, `TP-1002`, `TP-1003`.

## How it works

| Piece | Choice |
|---|---|
| Voice transport | Twilio Conversation Relay (ASR + TTS by Twilio) |
| ASR / TTS | Google Cloud STT / TTS, language `id-ID` (Indonesian) |
| LLM | Google Gemini (`gemini-2.0-flash`) via LiteLLM |
| Server | Python FastAPI + Uvicorn, WebSocket `/ws`, TwiML at `POST /voice` |
| Hosting | Render free tier (`render.yaml`), public `wss://` URL |

Conversation Relay sends transcripts (`prompt` events) to the server; the
server streams Gemini's reply back as text tokens, which Twilio speaks.
Interruptions cancel the in-flight LLM stream, and per-call conversation
history is kept in memory.

## Run locally

```bash
cp .env.example .env   # fill in GEMINI_API_KEY (free at Google AI Studio)
pip install -r requirements.txt
python -m server.main  # or: uvicorn server.main:app --port 8080
```

Expose it for Twilio with ngrok (dev only), then set the Twilio number's
voice webhook to `https://<your-ngrok-host>/voice`:

```bash
ngrok http 8080
```

## Deploy (free)

1. Push this repo to GitHub.
2. Create a free [Render](https://render.com) web service from this repo
   (the included `render.yaml` blueprint works, or create it manually:
   build `pip install -r requirements.txt`, start
   `uvicorn server.main:app --host 0.0.0.0 --port $PORT`).
3. Set the environment variables in Render: `GEMINI_API_KEY`,
   `PUBLIC_WS_HOST` (your `*.onrender.com` host), and optionally the
   `TWILIO_*` values for outbound calls.
4. **Keep-alive:** Render's free tier sleeps after 15 minutes of no traffic.
   Create a free [UptimeRobot](https://uptimerobot.com) monitor that hits
   `https://<your-app>.onrender.com/health` every 5 minutes so the hotline
   stays awake for callers and judges.
5. In the Twilio Console, point your phone number's voice webhook to
   `https://<your-app>.onrender.com/voice`.

## Twilio setup (what you need)

1. A Twilio account with a voice-capable phone number.
2. **Conversation Relay access** (Console → Voice → ConversationRelay →
   Onboarding). Access is not instant — start it early. It is not available
   on trial accounts: request the hackathon's free $25 promo code and apply
   it to upgrade (see the hackathon rules for the request form and deadline).
3. Accept the AI/ML features addendum in Console → Voice → Settings →
   Privacy & Security.

## Judging fallback: outbound call

If you would rather be called than dial in, the server can place an outbound
call to your number (needs `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`,
`TWILIO_NUMBER` set on the server):

```bash
curl -X POST https://<your-app>.onrender.com/outbound \
  -H 'Content-Type: application/json' \
  -d '{"to": "+6281234567890"}'
```

## Tests

```bash
pytest -q
```

## License

MIT — see [LICENSE](LICENSE).
