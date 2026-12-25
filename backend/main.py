"""FastAPI entry point for TRUEPACT AI Voice Agent.

Provides REST endpoints for lead management and outbound dialing,
a bidirectional `/media-stream` WebSocket for Exotel/Twilio audio streaming,
a `/api/calls/events` WebSocket for live dashboard monitoring,
and end-of-call webhook handling.
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import parse_qs

from fastapi import (
    FastAPI,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from agent import TruepactVoiceAgent, generate_call_summary
from config import get_settings
from models.schemas import (
    CSVUploadResponse,
    CallStartRequest,
    CallStartResponse,
    CallStatusWebhookResponse,
    HealthResponse,
    LeadCreate,
    LeadResponse,
    LeadUpdate,
)
from services.database import DatabaseNotConfiguredError, DatabaseService
from services.stt import StreamingSTTClient
from services.telephony import TelephonyAdapter
from services.tts import ElevenLabsTTSService
from services.whatsapp import WhatsAppService

settings = get_settings()
logger = logging.getLogger(__name__)

db_service = DatabaseService(settings=settings)
whatsapp_service = WhatsAppService(settings=settings)
telephony_adapter = TelephonyAdapter(settings=settings)
tts_service = ElevenLabsTTSService(settings=settings)


class LiveCallHub:
    """Tracks active call sessions and broadcasts real-time events to dashboard clients."""

    def __init__(self) -> None:
        self._listeners: set[WebSocket] = set()
        self.active_sessions: dict[str, dict[str, Any]] = {}
        self.recent_transcripts: dict[str, str] = {}

    async def register_listener(self, ws: WebSocket) -> None:
        await ws.accept()
        self._listeners.add(ws)
        await ws.send_json(
            {"type": "snapshot", "active_calls": list(self.active_sessions.values())}
        )

    def unregister_listener(self, ws: WebSocket) -> None:
        self._listeners.discard(ws)

    async def broadcast(self, event: dict[str, Any]) -> None:
        stale: list[WebSocket] = []
        for ws in list(self._listeners):
            try:
                await ws.send_json(event)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self._listeners.discard(ws)

    def upsert_session(self, key: str, data: dict[str, Any]) -> None:
        existing = self.active_sessions.get(key, {})
        existing.update(data)
        self.active_sessions[key] = existing

    def remove_session(self, key: str) -> Optional[dict[str, Any]]:
        return self.active_sessions.pop(key, None)


live_hub = LiveCallHub()


@asynccontextmanager
async def lifespan(_: FastAPI):
    logger.info(
        "Starting TRUEPACT AI Voice Agent | telephony=%s | stt=%s | public_url=%s",
        settings.telephony_provider,
        settings.stt_provider,
        settings.public_base_url,
    )
    yield
    logger.info("Shutting down TRUEPACT AI Voice Agent.")


app = FastAPI(
    title="TRUEPACT AI Voice Agent API",
    description=(
        "Outbound B2B real estate AI voice agent backend for Hyderabad high-rise builders "
        "pitching TRUEPACT's interactive 3D apartment walkthrough."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(DatabaseNotConfiguredError)
async def db_not_configured_handler(_: Request, exc: DatabaseNotConfiguredError):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


# -----------------------------------------------------------------------------
# Health & Monitoring
# -----------------------------------------------------------------------------
@app.get("/api/health", response_model=HealthResponse, tags=["Health"])
async def health_check() -> HealthResponse:
    """Return service health and configuration status of connected integrations."""
    return HealthResponse(
        status="ok",
        timestamp=datetime.now(timezone.utc),
        integrations=settings.integration_status(),
        active_calls=len(live_hub.active_sessions),
    )


@app.get("/api/calls/active", tags=["Calls"])
async def get_active_calls() -> dict[str, Any]:
    """Return metadata and recent transcript snippets for currently active calls."""
    return {"active_calls": list(live_hub.active_sessions.values())}


@app.websocket("/api/calls/events")
async def call_events_socket(ws: WebSocket) -> None:
    """Dashboard WebSocket streaming live call status updates and transcript events."""
    await live_hub.register_listener(ws)
    try:
        while True:
            # Keep connection alive; dashboard sends optional ping messages.
            await ws.receive_text()
    except WebSocketDisconnect:
        live_hub.unregister_listener(ws)
    except Exception:
        live_hub.unregister_listener(ws)


# -----------------------------------------------------------------------------
# Leads REST Endpoints
# -----------------------------------------------------------------------------
@app.get("/api/leads", response_model=list[LeadResponse], tags=["Leads"])
async def list_leads(
    status: Optional[str] = Query(
        default=None,
        description="Optional interest_level filter (new, hot, warm, callback, not_interested, dnd)",
    ),
    search: Optional[str] = Query(default=None, description="Optional search term"),
) -> list[dict[str, Any]]:
    """List builder leads from Supabase with optional status and text filters."""
    return await db_service.list_leads(interest_level=status, search=search)


@app.post("/api/leads", response_model=LeadResponse, status_code=201, tags=["Leads"])
async def create_lead(payload: LeadCreate) -> dict[str, Any]:
    """Create a single builder lead in Supabase."""
    return await db_service.create_lead(payload.model_dump())


@app.patch("/api/leads/{lead_id}", response_model=LeadResponse, tags=["Leads"])
async def update_lead(lead_id: str, payload: LeadUpdate) -> dict[str, Any]:
    """Partially update a builder lead record."""
    updated = await db_service.update_lead(lead_id, payload.model_dump(exclude_none=True))
    if not updated:
        raise HTTPException(status_code=404, detail=f"Lead {lead_id} not found.")
    return updated


@app.post("/api/leads/upload", response_model=CSVUploadResponse, tags=["Leads"])
async def upload_leads_csv(file: UploadFile = File(...)) -> CSVUploadResponse:
    """Accept a CSV file and bulk-insert leads into Supabase.

    Expected columns: project_name, builder_name, location, contact_name, phone
    """
    filename = (file.filename or "").lower()
    if filename and not filename.endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only .csv files are supported.")

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded CSV file is empty.")

    try:
        content = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = raw_bytes.decode("latin-1")

    reader = csv.DictReader(io.StringIO(content))
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="CSV file is missing a header row.")

    # Normalize header keys (case-insensitive, trimmed)
    normalized_headers = {h.strip().lower(): h for h in reader.fieldnames if h}
    required = {"project_name", "phone"}
    missing = [col for col in required if col not in normalized_headers]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"CSV is missing required column(s): {', '.join(missing)}",
        )

    def _get(row: dict[str, Any], col: str) -> str:
        original_key = normalized_headers.get(col)
        if not original_key:
            return ""
        return str(row.get(original_key) or "").strip()

    records: list[dict[str, Any]] = []
    errors: list[str] = []
    skipped = 0

    for idx, row in enumerate(reader, start=2):
        project_name = _get(row, "project_name")
        phone = _get(row, "phone")
        if not project_name or not phone:
            skipped += 1
            errors.append(f"Row {idx}: missing project_name or phone.")
            continue

        records.append(
            {
                "project_name": project_name,
                "builder_name": _get(row, "builder_name") or None,
                "location": _get(row, "location") or None,
                "contact_name": _get(row, "contact_name") or None,
                "phone": phone,
                "decision_maker_name": _get(row, "decision_maker_name") or None,
                "whatsapp_number": _get(row, "whatsapp_number") or None,
                "email": _get(row, "email") or None,
                "interest_level": "new",
                "call_status": "pending",
            }
        )

    if not records:
        raise HTTPException(
            status_code=400,
            detail="No valid lead rows found in the uploaded CSV.",
        )

    inserted = await db_service.bulk_create_leads(records)
    return CSVUploadResponse(
        inserted_count=len(inserted),
        skipped_count=skipped,
        errors=errors[:20],
        leads=inserted,
    )


# -----------------------------------------------------------------------------
# Outbound Calling & Manual WhatsApp Test Route
# -----------------------------------------------------------------------------
@app.post("/api/calls/start", response_model=CallStartResponse, tags=["Calls"])
async def start_outbound_call(payload: CallStartRequest) -> CallStartResponse:
    """Trigger an outbound sales call via the configured telephony adapter (Exotel/Twilio)."""
    try:
        result = await telephony_adapter.initiate_call(
            lead_id=payload.lead_id,
            phone=payload.phone,
            project_name=payload.project_name,
            contact_name=payload.contact_name or "",
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("Failed to start outbound call for lead=%s: %s", payload.lead_id, exc)
        raise HTTPException(status_code=502, detail=f"Telephony call failed: {exc}") from exc

    call_sid = result.get("call_sid") or ""
    if settings.is_supabase_configured:
        try:
            await db_service.update_lead(
                payload.lead_id,
                {
                    "call_status": "initiated",
                    "last_call_sid": call_sid or None,
                    "last_called_at": datetime.now(timezone.utc),
                },
            )
        except Exception as exc:
            logger.warning("Could not update lead call_status after dial: %s", exc)

    await live_hub.broadcast(
        {
            "type": "call_status",
            "lead_id": payload.lead_id,
            "call_sid": call_sid,
            "project_name": payload.project_name,
            "contact_name": payload.contact_name or "",
            "phone": payload.phone,
            "status": "initiated",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )

    return CallStartResponse(
        success=True,
        provider=result["provider"],
        call_sid=call_sid,
        lead_id=payload.lead_id,
        status=result["status"],
        stream_url=result["stream_url"],
        message=result["message"],
    )


@app.post("/api/whatsapp/send-demo", tags=["WhatsApp"])
async def trigger_whatsapp_demo(payload: CallStartRequest) -> dict[str, Any]:
    """Manually send the 3D walkthrough WhatsApp message to a lead from the dashboard."""
    result = await whatsapp_service.send_demo(
        phone_number=payload.phone,
        project_name=payload.project_name,
        contact_name=payload.contact_name or "there",
    )
    if result.get("sent") and settings.is_supabase_configured:
        try:
            await db_service.update_lead(
                payload.lead_id,
                {
                    "whatsapp_sent": True,
                    "whatsapp_number": result.get("recipient"),
                },
            )
        except Exception as exc:
            logger.warning("Failed to update whatsapp_sent flag: %s", exc)
    return result


# -----------------------------------------------------------------------------
# Telephony Voice Callback Endpoints (Exotel / Twilio)
# -----------------------------------------------------------------------------
@app.api_route("/webhooks/twilio/voice", methods=["GET", "POST"], tags=["Webhooks"])
async def twilio_voice_webhook(
    lead_id: str = "",
    project_name: str = "your project",
    contact_name: str = "",
    phone: str = "",
) -> Response:
    """Return TwiML instructing Twilio to connect the call audio to WS /media-stream."""
    twiml = telephony_adapter.build_twilio_twiml(
        lead_id=lead_id,
        project_name=project_name,
        contact_name=contact_name,
        phone=phone,
    )
    return Response(content=twiml, media_type="application/xml")


@app.api_route("/webhooks/exotel/voicebot", methods=["GET", "POST"], tags=["Webhooks"])
async def exotel_voicebot_webhook(
    lead_id: str = "",
    project_name: str = "your project",
    contact_name: str = "",
    phone: str = "",
) -> dict[str, Any]:
    """Return the dynamic WSS URL expected by Exotel's Voicebot applet."""
    stream_url = telephony_adapter.build_stream_url(
        lead_id=lead_id,
        project_name=project_name,
        contact_name=contact_name,
        phone=phone,
    )
    return {"url": stream_url}


# -----------------------------------------------------------------------------
# Bidirectional Live Audio WebSocket (/media-stream)
# -----------------------------------------------------------------------------
@app.websocket("/media-stream")
async def media_stream_ws(ws: WebSocket) -> None:
    """Handle real-time bidirectional audio streaming with barge-in support.

    Flow:
    Caller audio -> Deepgram Nova-2 (or Sarvam fallback) -> Gemini Flash (agent.py)
    -> ElevenLabs Flash v2.5 -> Telephony WebSocket.
    """
    await ws.accept()
    query_params = dict(ws.query_params)
    lead_id = query_params.get("lead_id", "")
    project_name = query_params.get("project_name", "your project")
    contact_name = query_params.get("contact_name", "")
    phone = query_params.get("phone", "")
    provider = query_params.get("provider", settings.telephony_provider).lower()

    # Build a call-scoped adapter if the query param explicitly specifies provider.
    adapter = telephony_adapter
    if provider in {"exotel", "twilio"} and provider != settings.telephony_provider:
        from copy import copy

        scoped_settings = copy(settings)
        scoped_settings.telephony_provider = provider  # type: ignore[assignment]
        adapter = TelephonyAdapter(settings=scoped_settings)

    stream_sid: Optional[str] = None
    call_sid: Optional[str] = None
    session_key = lead_id or f"stream-{int(time.time())}"
    started_at = time.monotonic()

    send_lock = asyncio.Lock()
    tts_task: Optional[asyncio.Task[None]] = None
    turn_lock = asyncio.Lock()
    is_speaking = False
    speech_started_at = 0.0
    opening_sent = False
    stt_client: Optional[StreamingSTTClient] = None
    agent: Optional[TruepactVoiceAgent] = None

    async def safe_send_json(payload: dict[str, Any]) -> None:
        async with send_lock:
            await ws.send_json(payload)

    async def emit_dashboard_event(role: str, text: str) -> None:
        entry = {
            "role": role,
            "text": text,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        session = live_hub.active_sessions.get(session_key)
        if session is not None:
            session.setdefault("transcript", []).append(entry)
        await live_hub.broadcast(
            {
                "type": "transcript",
                "lead_id": lead_id,
                "call_sid": call_sid,
                "project_name": project_name,
                "entry": entry,
            }
        )

    async def stop_tts_playback() -> None:
        """Cancel active TTS synthesis and flush carrier playback buffer (barge-in)."""
        nonlocal tts_task, is_speaking
        if tts_task is not None and not tts_task.done():
            tts_task.cancel()
            try:
                await tts_task
            except (asyncio.CancelledError, Exception):
                pass
            tts_task = None
        if is_speaking and stream_sid:
            is_speaking = False
            try:
                await safe_send_json(adapter.build_clear_event(stream_sid))
                logger.info("Barge-in triggered: cleared playback buffer (stream_sid=%s)", stream_sid)
            except Exception:
                pass

    async def stream_tts_reply(text: str, hangup_after: bool = False) -> None:
        nonlocal is_speaking, speech_started_at
        if not stream_sid or not text.strip():
            return
        is_speaking = True
        speech_started_at = time.monotonic()
        try:
            async for audio_chunk in tts_service.stream_speech(
                text=text,
                output_format=adapter.tts_output_format,
                chunk_size=adapter.outbound_chunk_size,
            ):
                if not is_speaking:
                    break
                await safe_send_json(adapter.build_media_event(stream_sid, audio_chunk))
                # Gentle pacing (~20% faster than real time) prevents overwhelming buffers
                # while keeping `clear` barge-in ultra responsive.
                await asyncio.sleep(0.02)
        except asyncio.CancelledError:
            logger.debug("TTS stream cancelled by caller barge-in.")
            raise
        except Exception as exc:
            logger.error("TTS streaming error: %s", exc)
        finally:
            is_speaking = False
            if hangup_after:
                await asyncio.sleep(0.4)
                try:
                    await ws.close()
                except Exception:
                    pass

    def schedule_tts(text: str, hangup_after: bool = False) -> None:
        nonlocal tts_task
        if tts_task is not None and not tts_task.done():
            tts_task.cancel()
        tts_task = asyncio.create_task(stream_tts_reply(text, hangup_after=hangup_after))

    async def on_speech_started() -> None:
        # Ignore brief line echo right at the start of the bot's turn.
        if is_speaking and (time.monotonic() - speech_started_at) > 0.35:
            await stop_tts_playback()

    async def on_transcript(text: str, is_final: bool) -> None:
        if not is_final:
            await live_hub.broadcast(
                {
                    "type": "interim",
                    "lead_id": lead_id,
                    "call_sid": call_sid,
                    "text": text,
                }
            )
            return

        if agent is None:
            return

        async with turn_lock:
            await stop_tts_playback()
            try:
                result = await agent.process_user_utterance(text)
            except Exception as exc:
                logger.error("Gemini agent error: %s", exc)
                result_text = "Sorry, I caught a brief line disturbance. Could you repeat that?"
                schedule_tts(result_text, hangup_after=False)
                return

            if result.reply_text:
                schedule_tts(result.reply_text, hangup_after=result.should_hangup)

    async def initialize_call_session(custom_params: dict[str, Any]) -> None:
        nonlocal lead_id, project_name, contact_name, phone, session_key, agent, stt_client, opening_sent
        lead_id = str(custom_params.get("lead_id") or lead_id)
        project_name = str(custom_params.get("project_name") or project_name or "your project")
        contact_name = str(custom_params.get("contact_name") or contact_name)
        phone = str(custom_params.get("phone") or phone)
        session_key = call_sid or lead_id or session_key

        agent = TruepactVoiceAgent(
            lead_id=lead_id,
            project_name=project_name,
            contact_name=contact_name,
            phone=phone,
            db_service=db_service,
            whatsapp_service=whatsapp_service,
            settings=settings,
            on_event=emit_dashboard_event,
        )

        stt_client = StreamingSTTClient(
            encoding=adapter.stt_encoding,
            sample_rate=adapter.sample_rate,
            on_transcript=on_transcript,
            on_speech_started=on_speech_started,
            settings=settings,
        )
        stt_provider_used = await stt_client.connect()

        live_hub.upsert_session(
            session_key,
            {
                "lead_id": lead_id,
                "call_sid": call_sid,
                "stream_sid": stream_sid,
                "project_name": project_name,
                "contact_name": contact_name,
                "phone": phone,
                "status": "in_progress",
                "stt_provider": stt_provider_used,
                "started_at": datetime.now(timezone.utc).isoformat(),
                "transcript": [],
            },
        )
        await live_hub.broadcast(
            {
                "type": "call_status",
                "lead_id": lead_id,
                "call_sid": call_sid,
                "project_name": project_name,
                "contact_name": contact_name,
                "phone": phone,
                "status": "in_progress",
                "stt_provider": stt_provider_used,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )

        if lead_id and settings.is_supabase_configured:
            try:
                await db_service.update_lead(
                    lead_id,
                    {"call_status": "in_progress", "last_call_sid": call_sid or None},
                )
            except Exception as exc:
                logger.warning("Could not set lead in_progress: %s", exc)

        if not opening_sent and stream_sid:
            opening_sent = True
            opening = agent.opening_line()
            await agent.record_assistant_line(opening)
            schedule_tts(opening)

    try:
        while True:
            raw_message = await ws.receive_text()
            try:
                payload = json.loads(raw_message)
            except json.JSONDecodeError:
                continue

            event = adapter.parse_incoming_event(payload)
            if event.event_type == "connected":
                logger.info("Telephony media-stream connected (provider=%s)", adapter.provider)
                continue

            if event.event_type == "start":
                stream_sid = event.stream_sid
                call_sid = event.call_sid
                logger.info(
                    "Media stream started: stream_sid=%s call_sid=%s lead_id=%s",
                    stream_sid,
                    call_sid,
                    event.custom_parameters.get("lead_id") or lead_id,
                )
                await initialize_call_session(event.custom_parameters)
                continue

            if event.event_type == "media":
                if stt_client is not None and event.audio_bytes:
                    await stt_client.send_audio(event.audio_bytes)
                continue

            if event.event_type == "stop":
                logger.info("Media stream stop event received (stream_sid=%s)", stream_sid)
                break

    except WebSocketDisconnect:
        logger.info("Media stream WebSocket disconnected (call_sid=%s)", call_sid)
    except Exception as exc:
        logger.error("Unexpected error in /media-stream: %s", exc)
    finally:
        await stop_tts_playback()
        if stt_client is not None:
            await stt_client.close()

        duration_sec = max(0, int(time.monotonic() - started_at))
        transcript_text = agent.format_transcript() if agent else ""

        if call_sid and transcript_text:
            live_hub.recent_transcripts[call_sid] = transcript_text
        if lead_id and transcript_text:
            live_hub.recent_transcripts[lead_id] = transcript_text

        live_hub.remove_session(session_key)
        await live_hub.broadcast(
            {
                "type": "call_status",
                "lead_id": lead_id,
                "call_sid": call_sid,
                "project_name": project_name,
                "status": "completed",
                "duration_sec": duration_sec,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )

        # Persist transcript & duration immediately even before status webhook arrives.
        if lead_id and settings.is_supabase_configured:
            try:
                summary = await generate_call_summary(
                    transcript=transcript_text,
                    project_name=project_name,
                    settings=settings,
                )
                updates: dict[str, Any] = {
                    "call_duration_sec": duration_sec,
                    "call_status": "completed",
                }
                if transcript_text:
                    updates["call_transcript"] = transcript_text
                if summary:
                    updates["call_summary"] = summary
                await db_service.update_lead(lead_id, updates)
            except Exception as exc:
                logger.error("Failed to finalize lead %s in Supabase: %s", lead_id, exc)


# -----------------------------------------------------------------------------
# End-of-Call Status Webhook
# -----------------------------------------------------------------------------
@app.post("/webhooks/call-status", response_model=CallStatusWebhookResponse, tags=["Webhooks"])
async def call_status_webhook(request: Request) -> CallStatusWebhookResponse:
    """Receive end-of-call webhook from Exotel/Twilio and persist transcript, duration & summary."""
    content_type = (request.headers.get("content-type") or "").lower()
    data: dict[str, Any] = {}

    if "application/json" in content_type:
        try:
            data = await request.json()
        except Exception:
            data = {}
    else:
        form = await request.form()
        data = {k: v for k, v in form.items()}

    call_sid = str(
        data.get("CallSid")
        or data.get("call_sid")
        or data.get("Sid")
        or data.get("sid")
        or ""
    ).strip()

    lead_id = str(
        request.query_params.get("lead_id")
        or data.get("lead_id")
        or ""
    ).strip()

    # Parse Exotel CustomField (`lead_id=...|project_name=...`) if present
    custom_field = str(data.get("CustomField") or "")
    if not lead_id and custom_field:
        parsed_custom = parse_qs(custom_field.replace("|", "&"))
        lead_id = (parsed_custom.get("lead_id") or [""])[0]

    raw_duration = (
        data.get("CallDuration")
        or data.get("ConversationDuration")
        or data.get("Duration")
        or data.get("duration")
        or 0
    )
    try:
        duration_sec = max(0, int(float(raw_duration)))
    except (TypeError, ValueError):
        duration_sec = 0

    raw_status = str(
        data.get("CallStatus") or data.get("Status") or data.get("status") or "completed"
    ).lower()
    status_map = {
        "completed": "completed",
        "no-answer": "no_answer",
        "no_answer": "no_answer",
        "busy": "busy",
        "failed": "failed",
        "canceled": "failed",
        "ringing": "ringing",
        "in-progress": "in_progress",
    }
    normalized_status = status_map.get(raw_status, "completed")

    transcript = str(data.get("transcript") or data.get("call_transcript") or "").strip()
    if not transcript and call_sid:
        transcript = live_hub.recent_transcripts.pop(call_sid, "")
    if not transcript and lead_id:
        transcript = live_hub.recent_transcripts.pop(lead_id, "")

    summary_generated = False
    if settings.is_supabase_configured:
        lead = None
        if lead_id:
            lead = await db_service.get_lead(lead_id)
        if lead is None and call_sid:
            lead = await db_service.get_lead_by_call_sid(call_sid)

        if lead is not None:
            lead_id = str(lead["id"])
            project_name = str(lead.get("project_name") or "your project")
            final_transcript = transcript or str(lead.get("call_transcript") or "")
            summary = await generate_call_summary(
                transcript=final_transcript,
                project_name=project_name,
                settings=settings,
            )
            updates: dict[str, Any] = {"call_status": normalized_status}
            if duration_sec > 0:
                updates["call_duration_sec"] = duration_sec
            if call_sid:
                updates["last_call_sid"] = call_sid
            if final_transcript:
                updates["call_transcript"] = final_transcript
            if summary:
                updates["call_summary"] = summary
                summary_generated = True
            await db_service.update_lead(lead_id, updates)

    return CallStatusWebhookResponse(
        received=True,
        lead_id=lead_id or None,
        call_sid=call_sid or None,
        duration_sec=duration_sec,
        summary_generated=summary_generated,
    )
