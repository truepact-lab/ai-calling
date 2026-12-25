"""Modular telephony adapter for Exotel (India +91 default) and Twilio."""

from __future__ import annotations

import base64
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import urlencode
from xml.sax.saxutils import escape as xml_escape

import httpx

from config import Settings, get_settings

logger = logging.getLogger(__name__)


def format_exotel_number(phone: str) -> str:
    """Format Indian phone numbers for Exotel (0XXXXXXXXXX or +91XXXXXXXXXX)."""
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 12 and digits.startswith("91"):
        return f"0{digits[2:]}"
    if len(digits) == 10:
        return f"0{digits}"
    return phone.strip()


def format_twilio_e164(phone: str) -> str:
    """Format phone numbers into E.164 format (+91XXXXXXXXXX for 10-digit Indian numbers)."""
    raw = (phone or "").strip()
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10:
        return f"+91{digits}"
    if len(digits) == 11 and digits.startswith("0"):
        return f"+91{digits[1:]}"
    if len(digits) == 12 and digits.startswith("91"):
        return f"+{digits}"
    return f"+{digits}" if digits and not raw.startswith("+") else raw


@dataclass
class StreamEvent:
    """Normalized event parsed from either Exotel or Twilio Media Stream JSON."""

    event_type: str  # connected | start | media | stop | mark | other
    stream_sid: Optional[str] = None
    call_sid: Optional[str] = None
    audio_bytes: bytes = b""
    custom_parameters: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)


class TelephonyAdapter:
    """Handles outbound dialing and bidirectional audio frame translation."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()

    @property
    def provider(self) -> str:
        return self.settings.telephony_provider

    @property
    def stt_encoding(self) -> str:
        """Deepgram audio encoding matching the telephony stream."""
        return "linear16" if self.provider == "exotel" else "mulaw"

    @property
    def sample_rate(self) -> int:
        """Audio sample rate (Hz) used by both Exotel and Twilio PSTN streams."""
        return 8000

    @property
    def tts_output_format(self) -> str:
        """ElevenLabs output_format matching the active telephony stream."""
        return "pcm_8000" if self.provider == "exotel" else "ulaw_8000"

    @property
    def outbound_chunk_size(self) -> int:
        """Recommended raw byte chunk size (~100 ms per frame for clean barge-in).

        - Exotel PCM 16-bit 8kHz: 16,000 bytes/sec -> 1,600 bytes = 100 ms (multiple of 320)
        - Twilio mu-law 8-bit 8kHz: 8,000 bytes/sec -> 800 bytes = 100 ms
        """
        return 1600 if self.provider == "exotel" else 800

    def build_stream_url(
        self,
        lead_id: str,
        project_name: str,
        contact_name: str,
        phone: str,
    ) -> str:
        """Build the public WebSocket URL passed to the telephony provider."""
        params = urlencode(
            {
                "lead_id": lead_id,
                "project_name": project_name,
                "contact_name": contact_name,
                "phone": phone,
                "provider": self.provider,
            }
        )
        return f"{self.settings.ws_base_url}/media-stream?{params}"

    def parse_incoming_event(self, payload: dict[str, Any]) -> StreamEvent:
        """Normalize an incoming WebSocket message from Exotel or Twilio."""
        event = str(payload.get("event") or "").lower()
        stream_sid = payload.get("stream_sid") or payload.get("streamSid")

        if event == "start":
            start_data = payload.get("start") or {}
            stream_sid = (
                stream_sid
                or start_data.get("stream_sid")
                or start_data.get("streamSid")
            )
            call_sid = start_data.get("call_sid") or start_data.get("callSid")
            custom = (
                start_data.get("custom_parameters")
                or start_data.get("customParameters")
                or {}
            )
            return StreamEvent(
                event_type="start",
                stream_sid=stream_sid,
                call_sid=call_sid,
                custom_parameters=custom if isinstance(custom, dict) else {},
                raw=payload,
            )

        if event == "media":
            media = payload.get("media") or {}
            b64_payload = media.get("payload") or ""
            audio_bytes = b""
            if b64_payload:
                try:
                    audio_bytes = base64.b64decode(b64_payload)
                except Exception:
                    logger.warning("Failed to base64-decode incoming audio frame.")
            return StreamEvent(
                event_type="media",
                stream_sid=stream_sid,
                audio_bytes=audio_bytes,
                raw=payload,
            )

        if event in {"connected", "stop", "mark"}:
            return StreamEvent(event_type=event, stream_sid=stream_sid, raw=payload)

        return StreamEvent(event_type="other", stream_sid=stream_sid, raw=payload)

    def build_media_event(self, stream_sid: str, audio_bytes: bytes) -> dict[str, Any]:
        """Wrap raw synthesized audio bytes in the provider's WebSocket media event."""
        encoded = base64.b64encode(audio_bytes).decode("ascii")
        if self.provider == "twilio":
            return {
                "event": "media",
                "streamSid": stream_sid,
                "media": {"payload": encoded},
            }
        return {
            "event": "media",
            "stream_sid": stream_sid,
            "media": {"payload": encoded},
        }

    def build_clear_event(self, stream_sid: str) -> dict[str, Any]:
        """Build a barge-in clear command to drop queued TTS playback on the carrier."""
        if self.provider == "twilio":
            return {"event": "clear", "streamSid": stream_sid}
        return {"event": "clear", "stream_sid": stream_sid}

    def build_twilio_twiml(
        self,
        lead_id: str,
        project_name: str,
        contact_name: str,
        phone: str,
    ) -> str:
        """Generate TwiML <Connect><Stream> XML pointing to WS /media-stream."""
        stream_ws = f"{self.settings.ws_base_url}/media-stream"
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<Response>"
            "<Connect>"
            f'<Stream url="{xml_escape(stream_ws)}">'
            f'<Parameter name="lead_id" value="{xml_escape(lead_id)}" />'
            f'<Parameter name="project_name" value="{xml_escape(project_name)}" />'
            f'<Parameter name="contact_name" value="{xml_escape(contact_name)}" />'
            f'<Parameter name="phone" value="{xml_escape(phone)}" />'
            '<Parameter name="provider" value="twilio" />'
            "</Stream>"
            "</Connect>"
            "</Response>"
        )

    async def initiate_call(
        self,
        lead_id: str,
        phone: str,
        project_name: str,
        contact_name: str = "",
    ) -> dict[str, Any]:
        """Place an outbound call via Exotel (default) or Twilio."""
        stream_url = self.build_stream_url(
            lead_id=lead_id,
            project_name=project_name,
            contact_name=contact_name,
            phone=phone,
        )

        if not self.settings.is_telephony_configured:
            raise RuntimeError(
                f"Telephony provider '{self.provider}' is not configured. "
                f"Fill in the {self.provider.upper()}_* keys in backend/.env."
            )

        if self.provider == "exotel":
            return await self._initiate_exotel_call(
                lead_id=lead_id,
                phone=phone,
                project_name=project_name,
                contact_name=contact_name,
                stream_url=stream_url,
            )
        return await self._initiate_twilio_call(
            lead_id=lead_id,
            phone=phone,
            project_name=project_name,
            contact_name=contact_name,
            stream_url=stream_url,
        )

    async def _initiate_exotel_call(
        self,
        lead_id: str,
        phone: str,
        project_name: str,
        contact_name: str,
        stream_url: str,
    ) -> dict[str, Any]:
        """Trigger an outbound call through Exotel Connect API wired to the Voicebot applet."""
        exotel_sid = self.settings.exotel_sid
        subdomain = self.settings.exotel_subdomain.strip() or "api.exotel.com"
        endpoint = f"https://{subdomain}/v1/Accounts/{exotel_sid}/Calls/connect.json"

        app_id = self.settings.exotel_app_id.strip()
        if app_id:
            flow_url = f"http://my.exotel.com/{exotel_sid}/exoml/start_voice/{app_id}"
        else:
            query = urlencode(
                {
                    "lead_id": lead_id,
                    "project_name": project_name,
                    "contact_name": contact_name,
                    "phone": phone,
                }
            )
            flow_url = f"{self.settings.public_base_url}/webhooks/exotel/voicebot?{query}"

        status_callback = f"{self.settings.public_base_url}/webhooks/call-status"
        form_data = {
            "From": format_exotel_number(phone),
            "CallerId": self.settings.exotel_phone_number,
            "Url": flow_url,
            "CallType": "trans",
            "CustomField": f"lead_id={lead_id}|project_name={project_name}|contact_name={contact_name}",
            "StatusCallback": status_callback,
            "StatusCallbackEvents[0]": "terminal",
            "StatusCallbackContentType": "application/json",
        }

        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(
                endpoint,
                data=form_data,
                auth=(self.settings.exotel_api_key, self.settings.exotel_token),
            )
            response.raise_for_status()
            data = response.json()

        call_obj = data.get("Call") or data
        call_sid = str(call_obj.get("Sid") or call_obj.get("sid") or "")
        status = str(call_obj.get("Status") or "initiated").lower()
        logger.info("Exotel outbound call started: call_sid=%s lead_id=%s", call_sid, lead_id)
        return {
            "success": True,
            "provider": "exotel",
            "call_sid": call_sid,
            "status": status,
            "stream_url": stream_url,
            "message": f"Exotel outbound call queued to {phone}.",
        }

    async def _initiate_twilio_call(
        self,
        lead_id: str,
        phone: str,
        project_name: str,
        contact_name: str,
        stream_url: str,
    ) -> dict[str, Any]:
        """Trigger an outbound call through Twilio Programmable Voice REST API."""
        sid = self.settings.twilio_account_sid
        endpoint = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json"
        query = urlencode(
            {
                "lead_id": lead_id,
                "project_name": project_name,
                "contact_name": contact_name,
                "phone": phone,
            }
        )
        twiml_url = f"{self.settings.public_base_url}/webhooks/twilio/voice?{query}"
        status_callback = f"{self.settings.public_base_url}/webhooks/call-status?lead_id={lead_id}"

        form_data = {
            "To": format_twilio_e164(phone),
            "From": self.settings.twilio_phone_number,
            "Url": twiml_url,
            "Method": "POST",
            "StatusCallback": status_callback,
            "StatusCallbackMethod": "POST",
            "StatusCallbackEvent": "completed",
        }

        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(
                endpoint,
                data=form_data,
                auth=(sid, self.settings.twilio_auth_token),
            )
            response.raise_for_status()
            data = response.json()

        call_sid = str(data.get("sid") or "")
        status = str(data.get("status") or "initiated").lower()
        logger.info("Twilio outbound call started: call_sid=%s lead_id=%s", call_sid, lead_id)
        return {
            "success": True,
            "provider": "twilio",
            "call_sid": call_sid,
            "status": status,
            "stream_url": stream_url,
            "message": f"Twilio outbound call queued to {phone}.",
        }
