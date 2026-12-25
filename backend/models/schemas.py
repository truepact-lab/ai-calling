"""Pydantic models for TRUEPACT AI Voice Agent API requests and responses."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

InterestLevel = Literal["new", "hot", "warm", "callback", "not_interested", "dnd"]
CallStatus = Literal[
    "pending",
    "initiated",
    "ringing",
    "in_progress",
    "completed",
    "no_answer",
    "busy",
    "failed",
]


class LeadCreate(BaseModel):
    """Payload to create a single builder lead."""

    project_name: str = Field(..., min_length=1, max_length=200)
    builder_name: Optional[str] = Field(default=None, max_length=200)
    location: Optional[str] = Field(default=None, max_length=200)
    contact_name: Optional[str] = Field(default=None, max_length=200)
    phone: str = Field(..., min_length=7, max_length=25)
    decision_maker_name: Optional[str] = Field(default=None, max_length=200)
    whatsapp_number: Optional[str] = Field(default=None, max_length=25)
    email: Optional[str] = Field(default=None, max_length=200)
    interest_level: InterestLevel = "new"


class LeadUpdate(BaseModel):
    """Partial update payload for a builder lead."""

    decision_maker_name: Optional[str] = None
    whatsapp_number: Optional[str] = None
    email: Optional[str] = None
    interest_level: Optional[InterestLevel] = None
    whatsapp_sent: Optional[bool] = None
    demo_slot: Optional[str] = None
    call_summary: Optional[str] = None
    call_transcript: Optional[str] = None
    call_duration_sec: Optional[int] = Field(default=None, ge=0)
    call_status: Optional[CallStatus] = None
    last_call_sid: Optional[str] = None
    last_called_at: Optional[datetime] = None


class LeadResponse(BaseModel):
    """Serialized builder lead returned by REST endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID | str
    project_name: str
    builder_name: Optional[str] = None
    location: Optional[str] = None
    contact_name: Optional[str] = None
    phone: str
    decision_maker_name: Optional[str] = None
    whatsapp_number: Optional[str] = None
    email: Optional[str] = None
    interest_level: str = "new"
    whatsapp_sent: bool = False
    demo_slot: Optional[str] = None
    call_summary: Optional[str] = None
    call_transcript: Optional[str] = None
    call_duration_sec: int = 0
    call_status: str = "pending"
    last_call_sid: Optional[str] = None
    last_called_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class CSVUploadResponse(BaseModel):
    """Response returned after bulk CSV lead upload."""

    inserted_count: int
    skipped_count: int
    errors: list[str] = Field(default_factory=list)
    leads: list[LeadResponse] = Field(default_factory=list)


class CallStartRequest(BaseModel):
    """Payload to initiate an outbound sales call."""

    lead_id: str = Field(..., min_length=1)
    phone: str = Field(..., min_length=7, max_length=25)
    project_name: str = Field(..., min_length=1, max_length=200)
    contact_name: Optional[str] = Field(default="", max_length=200)


class CallStartResponse(BaseModel):
    """Response returned when an outbound call is triggered."""

    success: bool
    provider: str
    call_sid: str
    lead_id: str
    status: str
    stream_url: str
    message: str


class CallStatusWebhookResponse(BaseModel):
    """Response returned by POST /webhooks/call-status."""

    received: bool
    lead_id: Optional[str] = None
    call_sid: Optional[str] = None
    duration_sec: int = 0
    summary_generated: bool = False


class HealthResponse(BaseModel):
    """Response returned by GET /api/health."""

    status: str
    service: str = "TRUEPACT AI Voice Agent"
    timestamp: datetime
    integrations: dict[str, Any]
    active_calls: int = 0
