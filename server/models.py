"""Pydantic request/response models for the server API."""

from __future__ import annotations

from typing import Any, Optional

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


class AnalyzeRequest(BaseModel):
    """Request body for POST /analyze."""

    application_id: str = Field(..., min_length=1)


class ApplicationAnalysisResponse(BaseModel):
    """Full analysis record returned by POST /analyze and GET /analysis/{id}."""

    application_id: str
    role_archetype: str
    seniority_level: str
    status: str
    rubric: dict[str, Any]
    must_haves: list[str]
    nice_to_haves: list[str]
    keywords: list[str]
    company_context: str
    role_summary: str
    analysis_version: str
    created_at: str
    updated_at: str


class ErrorResponse(BaseModel):
    """Standard error detail wrapper."""

    detail: str


class RunSummary(BaseModel):
    run_id: str
    application_id: str
    company: str
    role_title: str
    status: str
    started_at: str
    ended_at: Optional[str] = None


class RunListResponse(BaseModel):
    runs: list[RunSummary]
    total: int


class RunSelectionItem(BaseModel):
    atom_id: str
    rank_score: float
    rank_position: int
    reason_codes: list[str]
    keywords_covered: list[str]


class RunOutputs(BaseModel):
    resume_json: Optional[str] = None
    cover_letter_json: Optional[str] = None
    lint_report_json: Optional[str] = None
    resume_pdf_path: Optional[str] = None
    cover_letter_pdf_path: Optional[str] = None
    delivery_directory: Optional[str] = None


class RunDetailResponse(BaseModel):
    run_id: str
    application_id: str
    company: str
    role_title: str
    status: str
    started_at: str
    ended_at: Optional[str] = None
    pipeline_version: str
    template_versions: dict = {}
    prompt_versions: dict = {}
    model_versions: dict = {}
    failure_reason: Optional[str] = None
    hitl_overrides: dict = {}
    timing_breakdown: dict = {}
    selection: list[RunSelectionItem] = []
    outputs: Optional[RunOutputs] = None


class RunAbortResponse(BaseModel):
    run_id: str
    status: str


class BuildEmbeddingsResponse(BaseModel):
    """Response from POST /embeddings/build."""

    task_id: str
    status: str


class EmbeddingsStatusResponse(BaseModel):
    """Response from GET /embeddings/status."""

    total_atoms: int
    current: int
    stale: int
    missing: int
    last_build_at: Optional[str] = None


class TaskResponse(BaseModel):
    """Response from GET /tasks/{task_id}."""

    task_id: str
    task_type: str
    status: str
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    result_json: Optional[Any] = None
    params_json: Optional[Any] = None
