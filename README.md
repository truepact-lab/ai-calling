# TRUEPACT AI Voice Agent

A production-ready full-stack outbound B2B AI voice sales console built for **TRUEPACT** (`truepact.in`, Hyderabad) to pitch interactive browser-based **3D apartment walkthroughs** (`https://3d-sample-realestate.vercel.app/`) to high-rise apartment builders.

---

## Architecture Overview

```text
React Dashboard (Vite + Tailwind)
        │  REST (/api/leads, /api/calls/start) + WS (/api/calls/events)
        ▼
FastAPI Backend (backend/main.py)
   ├── Supabase PostgreSQL (builder_leads)
   ├── Telephony Adapter (Exotel default +91 / Twilio)
   │      └── WS /media-stream (bidirectional audio + barge-in clear)
   ├── STT: Deepgram Nova-2 WebSocket (Sarvam AI fallback)
   ├── AI Brain: Google Gemini Flash (google-genai) + tool calling
   │      ├── send_whatsapp_demo()
   │      └── update_lead_outcome()
   ├── TTS: ElevenLabs Flash v2.5 (pcm_8000 / ulaw_8000 streaming)
   └── WhatsApp API: Meta Cloud API / Interakt / Wati / Generic webhook
```

---

## Project Structure

```text
truepact-voice-agent/
├── backend/
│   ├── .env.example
│   ├── requirements.txt
│   ├── main.py
│   ├── config.py
│   ├── agent.py
│   ├── models/
│   │   └── schemas.py
│   └── services/
│       ├── telephony.py
│       ├── stt.py
│       ├── tts.py
│       ├── whatsapp.py
│       └── database.py
├── frontend/
│   ├── index.html
│   ├── package.json
│   └── src/
│       ├── App.jsx
│       ├── lib/api.js
│       └── components/
│           ├── LeadTable.jsx
│           ├── CallLogs.jsx
│           └── LiveCallModal.jsx
├── schema.sql
├── sample_leads.csv
└── README.md
```

---

## 1. Supabase Database Setup

1. Create a project at [supabase.com](https://supabase.com).
2. Open **SQL Editor → New query**, paste the contents of `schema.sql`, and click **Run**.
3. Copy your **Project URL** (`SUPABASE_URL`) and server-side **`service_role` secret key** (`SUPABASE_KEY`) into `backend/.env`.
   - **Security note:** Never place `service_role` keys in `frontend/` env variables. The `public.builder_leads` table has RLS enabled and anonymous access revoked.

---

## 2. Backend Setup (FastAPI)

```powershell
cd truepact-voice-agent\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `backend/.env` and configure:
- `GEMINI_API_KEY` (Google AI Studio)
- `DEEPGRAM_API_KEY` (and optional `SARVAM_API_KEY` for fallback / Telugu-Tenglish accuracy)
- `ELEVENLABS_API_KEY` and `ELEVENLABS_VOICE_ID`
- `TELEPHONY_PROVIDER` (`exotel` for India +91 or `twilio`) plus matching provider credentials
- `WHATSAPP_PROVIDER` (`meta`, `interakt`, `wati`, or `generic`), `WHATSAPP_API_URL`, and `WHATSAPP_API_TOKEN`
- `SUPABASE_URL` and `SUPABASE_KEY`

Run FastAPI:

```powershell
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

Verify health:

```powershell
curl http://localhost:8000/api/health
```

---

## 3. Frontend Setup (Vite + React + Tailwind)

In a new terminal:

```powershell
cd truepact-voice-agent\frontend
npm install
npm run dev
```

Open **http://localhost:5173** in your browser. Vite proxies `/api` (including WebSocket `/api/calls/events`) and `/webhooks` directly to `http://localhost:8000`.

To import sample Hyderabad builder leads, click **Upload CSV** and select `sample_leads.csv`.

---

## 4. ngrok Tunneling for Live Telephony Webhooks

Exotel and Twilio require a public HTTPS/WSS URL to reach your local backend:

```powershell
ngrok http 8000
```

1. Copy the forwarding HTTPS URL (for example, `https://abc123.ngrok-free.app`).
2. Set it in `backend/.env` (without a trailing slash):
   ```env
   PUBLIC_BASE_URL=https://abc123.ngrok-free.app
   ```
3. Restart `uvicorn` so it picks up the new `PUBLIC_BASE_URL`.

### Exotel Configuration (Default for India +91)
- Create an Exotel Flow with the **Voicebot** applet (bidirectional streaming).
- Point the Voicebot WebSocket URL to:
  ```text
  wss://abc123.ngrok-free.app/media-stream
  ```
  (Or set the dynamic callback URL to `https://abc123.ngrok-free.app/webhooks/exotel/voicebot`.)
- Audio format: Raw 16-bit signed linear PCM (`slin`), `8000` Hz, mono, base64-encoded (matches `pcm_8000` from ElevenLabs and `linear16` in Deepgram).
- Paste the Flow/App ID into `EXOTEL_APP_ID`.

### Twilio Configuration (Alternative)
- Set `TELEPHONY_PROVIDER=twilio` in `backend/.env`.
- Twilio outbound calls automatically use `POST /webhooks/twilio/voice` to return TwiML `<Connect><Stream>` pointing to `wss://<PUBLIC_BASE_URL>/media-stream` using `mulaw` at `8000` Hz.

---

## 5. End-to-End Live Test Checklist

1. **Check `/api/health`** — confirm `supabase`, `gemini`, `telephony`, `deepgram`, `elevenlabs`, and `whatsapp` show `true`.
2. **Upload CSV** — upload `sample_leads.csv` (or add a single lead with your own test phone number).
3. **Trigger a test call** — click **Call Now** on your test lead. The **Live Call Monitor** opens and displays real-time STT turns, tool calls, and Gemini replies.
4. **Verify barge-in** — interrupt the agent mid-sentence; playback stops immediately via the carrier `clear` event.
5. **Verify Tenglish switch** — speak in Telugu or Tenglish and confirm the agent naturally replies in crisp Tenglish.
6. **Verify WhatsApp trigger** — ask the agent to send the 3D walkthrough link on WhatsApp; check your WhatsApp for the exact link (`https://3d-sample-realestate.vercel.app/`) and confirm the **WhatsApp Sent** badge updates in the dashboard.
7. **Verify post-call webhook** — test manually if desired:
   ```powershell
   curl -X POST http://localhost:8000/webhooks/call-status `
     -H "Content-Type: application/json" `
     -d '{"lead_id":"<YOUR_LEAD_UUID>","CallSid":"TEST123","CallDuration":64,"CallStatus":"completed"}'
   ```
   Open the **Call Logs** tab and click the row to inspect `call_summary`, `demo_slot`, duration, and full transcript.

---

## API Endpoints Summary

| Method | Path | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Service status and integration flags |
| `GET` | `/api/leads` | List leads (optional `?status=` & `?search=`) |
| `POST` | `/api/leads` | Create a single lead |
| `PATCH` | `/api/leads/{lead_id}` | Update a lead record |
| `POST` | `/api/leads/upload` | Bulk upload CSV (`project_name, builder_name, location, contact_name, phone`) |
| `POST` | `/api/calls/start` | Trigger outbound call via Exotel or Twilio |
| `POST` | `/api/whatsapp/send-demo` | Manually send the 3D walkthrough WhatsApp link |
| `WS` | `/media-stream` | Bidirectional audio stream (Deepgram → Gemini → ElevenLabs + barge-in) |
| `WS` | `/api/calls/events` | Real-time call status & transcript feed for dashboard |
| `POST` | `/webhooks/call-status` | End-of-call webhook saving transcript, duration & AI summary |
| `POST` | `/webhooks/twilio/voice` | TwiML `<Connect><Stream>` callback |
| `GET/POST` | `/webhooks/exotel/voicebot` | Exotel Voicebot dynamic WebSocket URL callback |
