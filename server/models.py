"""Pydantic request/response models for the server API."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class CaptureRequest(BaseModel):
    """Incoming JD capture payload from the Chrome extension."""

    job_title: str = Field(..., min_length=1)
    company: str = Field(..., min_length=1)
    description: Optional[str] = Field(default=None)
    source_url: str = Field(..., min_length=1)
    location: str = Field(default="")
    notes: str = Field(default="")
    captured_at: Optional[str] = Field(default=None)
    linkedin_job_id: Optional[str] = Field(default=None)
    work_arrangement: Optional[str] = Field(default=None)
    employment_type: Optional[str] = Field(default=None)
    seniority_level: Optional[str] = Field(default=None)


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
