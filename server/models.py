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


# ── Regression models ─────────────────────────────────────────────────────


class RegressionRunRequest(BaseModel):
    """Request body for POST /regressions/run."""

    fixture: Optional[str] = None
    live: bool = False


class RegressionRunResponse(BaseModel):
    """Response from POST /regressions/run."""

    task_id: str
    status: str


class RegressionRunSummary(BaseModel):
    """Summary of a regression run for listing."""

    regression_run_id: str
    started_at: str
    ended_at: Optional[str] = None
    overall_status: str
    mode: str
    fixture_names: list[str]


class RegressionRunListResponse(BaseModel):
    """Response from GET /regressions/runs."""

    runs: list[RegressionRunSummary]


class RegressionFixtureResult(BaseModel):
    """Per-fixture result within a regression report."""

    fixture_name: str
    analysis_status: str
    selection_status: str
    lint_status: str
    overall_status: str
    analysis_diffs: Optional[dict[str, Any]] = None
    selection_diffs: Optional[dict[str, Any]] = None
    lint_scores: Optional[dict[str, Any]] = None
    lint_threshold_results: Optional[dict[str, Any]] = None


class RegressionReportResponse(BaseModel):
    """Full regression report for GET /regressions/runs/{id}."""

    regression_run_id: str
    started_at: str
    ended_at: Optional[str] = None
    overall_status: str
    mode: str
    fixture_names: list[str]
    prompt_versions: dict[str, str]
    report_json: Optional[str] = None
    fixture_results: list[RegressionFixtureResult]


class RegressionDiffFixture(BaseModel):
    """Per-fixture diff between two regression runs."""

    fixture_name: str
    baseline_status: str
    current_status: str
    direction: str
    selection_changes: Optional[dict[str, Any]] = None
    metric_changes: Optional[dict[str, Any]] = None


class RegressionDiffResponse(BaseModel):
    """Structured diff between two regression runs."""

    baseline_id: str
    current_id: str
    changed_prompts: dict[str, dict[str, str]]
    fixtures: list[RegressionDiffFixture]
    summary: dict[str, Any]


# ── Module J (Application Tracker) models ─────────────────────────────────


class DashboardResponse(BaseModel):
    """Response from GET /dashboard."""

    applications_by_status: dict[str, int]
    last_application_at: Optional[str] = None
    this_week_count: int
    this_month_count: int
    avg_lint_score: Optional[float] = None
    intermediate_state_applications: list[dict[str, Any]]


class UpdateStatusRequest(BaseModel):
    """Request body for POST /applications/{id}/status."""

    status: str = Field(..., min_length=1)
    note: Optional[str] = None


class UpdateStatusResponse(BaseModel):
    """Response from POST /applications/{id}/status."""

    application_id: str
    old_status: str
    new_status: str
    changed_at: str
    note: Optional[str] = None


class ApplicationSearchResult(BaseModel):
    """Single application result from GET /applications/search."""

    application_id: str
    company: str
    job_title: str
    status: str
    captured_at: str
    lint_score: Optional[float] = None


class ApplicationSearchResponse(BaseModel):
    """Response from GET /applications/search."""

    results: list[ApplicationSearchResult]
    total: int


# ── Module K -- Atom Health & Operations models ─────────────────────────────


class CoverageGap(BaseModel):
    """A role with no accepted non-retired atoms."""

    role_id: str
    company: str
    title: str


class AtomHealthResponse(BaseModel):
    """Response from GET /atoms/health."""

    last_ingestion_date: Optional[str] = None
    last_updated_date: Optional[str] = None
    recency_buckets: dict[str, int] = {}
    pending_count: int
    unquantified_count: int
    zero_selection_count: int
    retired_count: int
    coverage_gaps: list[CoverageGap] = []


class CreateAtomRequest(BaseModel):
    """Request body for POST /atoms."""

    atom_type: str = Field(..., min_length=1)
    text_canonical: str = Field(..., min_length=1)
    role_id: Optional[str] = None
    tags: Optional[list[str]] = None


class CreateAtomResponse(BaseModel):
    """Response from POST /atoms."""

    atom_id: str
    atom_type: str
    text_canonical: str
    review_status: str
    created_at: str


class RetireAtomRequest(BaseModel):
    """Request body for PATCH /atoms/{atom_id}/retire."""

    reason: Optional[str] = None


class RetireAtomResponse(BaseModel):
    """Response from PATCH /atoms/{atom_id}/retire."""

    atom_id: str
    retirement_status: str
    retirement_reason: Optional[str] = None
    text_canonical_preview: str
    updated_at: str


# ── Module S — Intelligence Provider endpoints ──────────────────────────────


class IntelligenceStageStatus(BaseModel):
    """Health and routing status for a single pipeline stage."""

    stage: str
    provider_name: str
    model_id: str
    healthy: bool
    latency_ms: Optional[float] = None


class IntelligenceProviderInfo(BaseModel):
    """Available intelligence provider type with description."""

    provider_type: str
    description: str


# ── Story 5.1 — Enrichment and Scoring API models ───────────────────────────


class EnrichmentDetail(BaseModel):
    """Enrichment data for a single atom (nested inside EnrichmentResponse)."""

    enrichment_id: str
    enriched_text: str
    enrichment_version: str
    provider_name: str
    model_id: str
    score_technical_depth: float
    score_commercial_relevance: float
    score_seniority_signal: float
    score_evidence_quality: float
    score_clarity: float
    score_overall: float
    gap_labels: list[str] = []
    transformations_applied: list[str] = []
    support_flags: list[str] = []
    metric_placeholders: list[str] = []
    review_verdict: str
    review_reasons: list[str] = []
    reviewer_provider: Optional[str] = None
    created_at: str
    updated_at: str


class EnrichmentResponse(BaseModel):
    """Response from GET /atoms/{atom_id}/enrichment."""

    atom_id: str
    text_canonical: str
    review_status: str
    enrichment: Optional[EnrichmentDetail] = None


class AtomScoreResponse(BaseModel):
    """Response from GET /atoms/{atom_id}/scores."""

    atom_id: str
    score_id: str
    scorer_version: str
    provider_name: str
    model_id: str
    technical_depth: float
    commercial_relevance: float
    seniority_signal: float
    evidence_quality: float
    clarity: float
    overall: float
    gap_labels: list[str] = []
    rationale: dict[str, Any] = {}
    created_at: str


class EnrichmentStatusResponse(BaseModel):
    """Response from GET /atoms/enrichment/status."""

    enriched_count: int
    pending_count: int
    flagged_count: int
    by_provider: dict[str, int] = {}


class EnrichBatchRequest(BaseModel):
    """Request body for POST /atoms/enrich."""

    force: bool = False
    provider: Optional[str] = Field(default=None, min_length=1)
    model: Optional[str] = Field(default=None, min_length=1)


class ScoreBatchRequest(BaseModel):
    """Request body for POST /atoms/score."""

    provider: Optional[str] = Field(default=None, min_length=1)
    model: Optional[str] = Field(default=None, min_length=1)


class BatchTriggerResponse(BaseModel):
    """Response from POST /atoms/enrich and POST /atoms/score."""

    task_id: str
