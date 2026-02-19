"""Pydantic request/response models for the server API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CaptureRequest(BaseModel):
    """Incoming JD capture payload from the Chrome extension."""

    company_name: str = Field(..., min_length=1)
    role_title: str = Field(..., min_length=1)
    jd_text: str = Field(..., min_length=1)
    source_url: str = Field(..., min_length=1)
    source: str = Field(default="manual")
    location: str = Field(default="")
    notes: str = Field(default="")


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
