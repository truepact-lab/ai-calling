"""Supabase PostgreSQL CRUD service for builder_leads."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone
from typing import Any, Optional

from supabase import Client, create_client

from config import Settings, get_settings

logger = logging.getLogger(__name__)

TABLE_NAME = "builder_leads"
VALID_INTEREST_LEVELS = {"new", "hot", "warm", "callback", "not_interested", "dnd"}
VALID_CALL_STATUSES = {
    "pending",
    "initiated",
    "ringing",
    "in_progress",
    "completed",
    "no_answer",
    "busy",
    "failed",
}


class DatabaseNotConfiguredError(RuntimeError):
    """Raised when Supabase credentials are missing or still placeholders."""


def normalize_indian_phone(raw_phone: str) -> str:
    """Normalize a phone string into digits (prepending 91 for 10-digit Indian numbers)."""
    digits = re.sub(r"\D", "", raw_phone or "")
    if not digits:
        return ""
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        return f"91{digits}"
    return digits


class DatabaseService:
    """Async-friendly wrapper around the Supabase Python client."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self._client: Optional[Client] = None

    @property
    def client(self) -> Client:
        if not self.settings.is_supabase_configured:
            raise DatabaseNotConfiguredError(
                "Supabase is not configured. Set SUPABASE_URL and SUPABASE_KEY in backend/.env."
            )
        if self._client is None:
            self._client = create_client(self.settings.supabase_url, self.settings.supabase_key)
        return self._client

    async def list_leads(
        self,
        interest_level: Optional[str] = None,
        search: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """List leads ordered by most recent creation time, with optional filters."""

        def _run() -> list[dict[str, Any]]:
            query = self.client.table(TABLE_NAME).select("*").order("created_at", desc=True)
            if interest_level and interest_level in VALID_INTEREST_LEVELS:
                query = query.eq("interest_level", interest_level)
            response = query.execute()
            rows = list(response.data or [])
            if search:
                needle = search.strip().lower()
                rows = [
                    r
                    for r in rows
                    if needle in (r.get("project_name") or "").lower()
                    or needle in (r.get("builder_name") or "").lower()
                    or needle in (r.get("location") or "").lower()
                    or needle in (r.get("contact_name") or "").lower()
                    or needle in (r.get("phone") or "").lower()
                    or needle in (r.get("decision_maker_name") or "").lower()
                ]
            return rows

        return await asyncio.to_thread(_run)

    async def get_lead(self, lead_id: str) -> Optional[dict[str, Any]]:
        """Fetch a single lead by UUID."""

        def _run() -> Optional[dict[str, Any]]:
            response = (
                self.client.table(TABLE_NAME).select("*").eq("id", lead_id).limit(1).execute()
            )
            data = response.data or []
            return data[0] if data else None

        return await asyncio.to_thread(_run)

    async def get_lead_by_call_sid(self, call_sid: str) -> Optional[dict[str, Any]]:
        """Fetch a lead by the most recent telephony call SID."""
        if not call_sid:
            return None

        def _run() -> Optional[dict[str, Any]]:
            response = (
                self.client.table(TABLE_NAME)
                .select("*")
                .eq("last_call_sid", call_sid)
                .limit(1)
                .execute()
            )
            data = response.data or []
            return data[0] if data else None

        return await asyncio.to_thread(_run)

    async def create_lead(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Insert a single lead record into Supabase."""
        record = {
            "project_name": payload["project_name"].strip(),
            "builder_name": (payload.get("builder_name") or None),
            "location": (payload.get("location") or None),
            "contact_name": (payload.get("contact_name") or None),
            "phone": payload["phone"].strip(),
            "decision_maker_name": (payload.get("decision_maker_name") or None),
            "whatsapp_number": (payload.get("whatsapp_number") or None),
            "email": (payload.get("email") or None),
            "interest_level": (
                payload.get("interest_level")
                if payload.get("interest_level") in VALID_INTEREST_LEVELS
                else "new"
            ),
        }

        def _run() -> dict[str, Any]:
            response = self.client.table(TABLE_NAME).insert(record).execute()
            if not response.data:
                raise RuntimeError("Supabase returned no row after insert.")
            return response.data[0]

        return await asyncio.to_thread(_run)

    async def bulk_create_leads(self, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Bulk-insert multiple lead rows in a single Supabase call."""
        if not records:
            return []

        def _run() -> list[dict[str, Any]]:
            inserted: list[dict[str, Any]] = []
            # Insert in chunks of 200 to stay well under PostgREST payload limits.
            chunk_size = 200
            for i in range(0, len(records), chunk_size):
                chunk = records[i : i + chunk_size]
                response = self.client.table(TABLE_NAME).insert(chunk).execute()
                inserted.extend(response.data or [])
            return inserted

        return await asyncio.to_thread(_run)

    async def update_lead(self, lead_id: str, updates: dict[str, Any]) -> Optional[dict[str, Any]]:
        """Update allowed fields on a lead record."""
        clean: dict[str, Any] = {}
        allowed_fields = {
            "decision_maker_name",
            "whatsapp_number",
            "email",
            "interest_level",
            "whatsapp_sent",
            "demo_slot",
            "call_summary",
            "call_transcript",
            "call_duration_sec",
            "call_status",
            "last_call_sid",
            "last_called_at",
        }
        for key, value in updates.items():
            if key not in allowed_fields or value is None:
                continue
            if key == "interest_level" and value not in VALID_INTEREST_LEVELS:
                logger.warning("Ignoring invalid interest_level=%s for lead=%s", value, lead_id)
                continue
            if key == "call_status" and value not in VALID_CALL_STATUSES:
                logger.warning("Ignoring invalid call_status=%s for lead=%s", value, lead_id)
                continue
            if key == "last_called_at" and isinstance(value, datetime):
                clean[key] = value.astimezone(timezone.utc).isoformat()
                continue
            clean[key] = value

        if not clean:
            return await self.get_lead(lead_id)

        clean["updated_at"] = datetime.now(timezone.utc).isoformat()

        def _run() -> Optional[dict[str, Any]]:
            response = (
                self.client.table(TABLE_NAME).update(clean).eq("id", lead_id).execute()
            )
            data = response.data or []
            return data[0] if data else None

        return await asyncio.to_thread(_run)

    async def append_transcript(self, lead_id: str, transcript: str) -> None:
        """Persist the latest full transcript for a lead without failing the call flow."""
        if not lead_id or not transcript:
            return
        try:
            await self.update_lead(lead_id, {"call_transcript": transcript})
        except Exception as exc:
            logger.error("Failed to save transcript for lead=%s: %s", lead_id, exc)
