"""Pydantic request/response models for the server API."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class CaptureRequest(BaseModel):
    """Incoming JD capture payload from the Chrome extension."""

    job_title: str = Field(..., min_length=1)
    company: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    source_url: str = Field(..., min_length=1)
    location: str = Field(default="")
    notes: str = Field(default="")
    captured_at: Optional[str] = Field(default=None)


class CaptureResponse(BaseModel):
    """Response after successfully capturing a JD."""

    application_id: str
    status: str


class StatusResponse(BaseModel):
    """Health check response."""

    status: str
    db_connected: bool
    migrations_applied: int
    uptime_seconds: float
