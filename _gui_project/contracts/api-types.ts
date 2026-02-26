// CSP GUI — API Response Type Contracts (Phase 1)
// Source of truth for data shapes the GUI consumes.
// Derived from actual Pydantic models in server/models.py.
// GAS prototypes MUST render data matching these shapes.

// --- GET /status ---

export interface StatusResponse {
  status: "ok";
  db_connected: boolean;
  migrations_applied: number;
  uptime_seconds: number;
}

// --- GET /dashboard ---

export type ApplicationStatus =
  | "captured"
  | "drafted"
  | "applied"
  | "interviewing"
  | "rejected"
  | "offer";

export interface IntermediateStateApplication {
  application_id: string; // UUID
  company: string;
  job_title: string;
  status: ApplicationStatus;
  reason: "captured with no runs" | "drafted with no outputs";
}

export interface DashboardResponse {
  applications_by_status: Record<ApplicationStatus, number>; // all 6 keys always present, zero-filled
  last_application_at: string | null; // ISO timestamp or null
  this_week_count: number;
  this_month_count: number;
  avg_lint_score: number | null; // 0.00-1.00, rounded to 2 decimals; null if no runs
  intermediate_state_applications: IntermediateStateApplication[];
}

// --- GET /applications/search ---

export interface ApplicationSearchParams {
  company?: string; // case-insensitive LIKE match
  role?: string; // case-insensitive LIKE match on job_title
  status?: ApplicationStatus;
  since?: string; // ISO date lower bound (inclusive)
  until?: string; // ISO date upper bound (inclusive)
  atom_id?: string;
  limit?: number; // 1-200, default 50
}

export interface ApplicationSearchResult {
  application_id: string;
  company: string;
  job_title: string;
  status: ApplicationStatus;
  captured_at: string; // ISO timestamp
  lint_score: number | null; // 0.00-1.00 or null
}

export interface ApplicationSearchResponse {
  results: ApplicationSearchResult[];
  total: number; // count of returned results (NOT full match count)
}

// --- GET /atoms/health ---

export interface CoverageGap {
  role_id: string;
  company: string;
  title: string;
}

export interface AtomHealthResponse {
  last_ingestion_date: string | null; // ISO timestamp
  last_updated_date: string | null; // ISO timestamp
  recency_buckets: Record<"<6mo" | "6-18mo" | "18-36mo" | "3+yr", number>;
  pending_count: number;
  unquantified_count: number;
  zero_selection_count: number;
  retired_count: number;
  coverage_gaps: CoverageGap[];
}

// --- POST /capture ---

export interface CaptureRequest {
  job_title: string; // required, min 1 char
  company: string; // required, min 1 char
  source_url: string; // required, min 1 char
  description?: string;
  location?: string;
  notes?: string;
  captured_at?: string; // ISO timestamp; server generates if omitted
  linkedin_job_id?: string;
  work_arrangement?: string;
  employment_type?: string;
  seniority_level?: string;
}

export interface CaptureResponse {
  application_id: string; // UUID
  status: "captured";
}

// --- SSE Events (GET /api/v1/events/stream) ---

export type SSEEvent =
  | { type: "application.captured"; data: { application_id: string } }
  | { type: "analysis.completed"; data: { application_id: string } }
  | { type: "run.completed"; data: { run_id: string; application_id: string } };
