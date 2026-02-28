declare global {
  interface Window {
    __appState: any;
  }
}

export interface DashboardData {
  applications_by_status: {
    captured: number;
    drafted: number;
    applied: number;
    interviewing: number;
    rejected: number;
    offer: number;
  };
  last_application_at: string | null;
  this_week_count: number;
  this_month_count: number;
  avg_lint_score: number | null;
  intermediate_state_applications: Array<{
    application_id: string;
    company: string;
    job_title: string;
    status: string;
    reason: string;
  }>;
}

export interface SearchResult {
  application_id: string;
  company: string;
  job_title: string;
  status: string;
  captured_at: string;
  lint_score: number | null;
}

export interface SearchResponse {
  results: SearchResult[];
  total: number;
}

export interface AtomsHealth {
  last_ingestion_date: string | null;
  last_updated_date: string | null;
  recency_buckets: {
    "<6mo": number;
    "6-18mo": number;
    "18-36mo": number;
    "3+yr": number;
  };
  pending_count: number;
  unquantified_count: number;
  zero_selection_count: number;
  retired_count: number;
  coverage_gaps: Array<{
    role_id: string;
    company: string;
    title: string;
  }>;
}

export interface ServerStatus {
  status: string;
  db_connected: boolean;
  migrations_applied: number;
  uptime_seconds: number;
}
