/**
 * Playwright e2e tests for Phase 4 server endpoints.
 *
 * Covers all six new endpoints added in Stories 18.1 and 18.2:
 *   - GET  /dashboard                        (Module J)
 *   - POST /applications/{id}/status         (Module J)
 *   - GET  /applications/search              (Module J)
 *   - GET  /atoms/health                     (Module K)
 *   - POST /atoms                            (Module K)
 *   - PATCH /atoms/{id}/retire               (Module K)
 *
 * Server is started by the global setup (global-setup.ts) on CAREER_TEST_PORT
 * (default 18099) with an isolated temp SQLite database. Data is seeded within
 * each describe block via POST /capture or POST /atoms.
 */

import { test, expect, type APIRequestContext } from "@playwright/test";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

const TEST_PORT = parseInt(process.env.CAREER_TEST_PORT ?? "18099", 10);
const BASE_URL = `http://localhost:${TEST_PORT}`;

/** UUID v4 regex. */
const UUID_V4_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

/** A minimal valid capture payload. */
function capturePayload(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    company: "Acme Corp",
    job_title: "Software Engineer",
    description: "We are looking for a skilled engineer to join our team.",
    source_url: "https://example.com/jobs/phase4-test",
    ...overrides,
  };
}

/** A minimal valid atom creation payload. */
function atomPayload(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    atom_type: "achievement",
    text_canonical: "Increased revenue by 40% through optimization of the checkout funnel.",
    ...overrides,
  };
}

/** Create an application via POST /capture and return the application_id. */
async function seedApplication(request: APIRequestContext, overrides: Record<string, unknown> = {}): Promise<string> {
  const res = await request.post(`${BASE_URL}/capture`, { data: capturePayload(overrides) });
  expect([200, 201]).toContain(res.status());
  const body = await res.json();
  return body.application_id as string;
}

/** Create an atom via POST /atoms and return the atom_id. */
async function seedAtom(request: APIRequestContext, overrides: Record<string, unknown> = {}): Promise<string> {
  const res = await request.post(`${BASE_URL}/atoms`, { data: atomPayload(overrides) });
  expect(res.status()).toBe(201);
  const body = await res.json();
  return body.atom_id as string;
}

// ---------------------------------------------------------------------------
// GET /dashboard
// ---------------------------------------------------------------------------

test.describe("GET /dashboard", () => {
  test("test_dashboard_returns_correct_structure", async ({ request }) => {
    const res = await request.get(`${BASE_URL}/dashboard`);
    expect(res.status()).toBe(200);

    const body = await res.json();
    expect(body).toHaveProperty("applications_by_status");
    expect(body).toHaveProperty("last_application_at");
    expect(body).toHaveProperty("this_week_count");
    expect(body).toHaveProperty("this_month_count");
    expect(body).toHaveProperty("avg_lint_score");
    expect(body).toHaveProperty("intermediate_state_applications");

    expect(typeof body.applications_by_status).toBe("object");
    expect(typeof body.this_week_count).toBe("number");
    expect(typeof body.this_month_count).toBe("number");
    expect(Array.isArray(body.intermediate_state_applications)).toBe(true);
  });

  test("test_dashboard_counts_captured_applications", async ({ request }) => {
    // Seed two applications with a unique company so we can track them
    await seedApplication(request, { company: "DashboardTestCo", job_title: "Role A" });
    await seedApplication(request, { company: "DashboardTestCo", job_title: "Role B" });

    const res = await request.get(`${BASE_URL}/dashboard`);
    expect(res.status()).toBe(200);

    const body = await res.json();
    expect(body.applications_by_status).toHaveProperty("captured");
    // At least 2 captured (there may be others from parallel tests)
    expect(body.applications_by_status.captured).toBeGreaterThanOrEqual(2);
  });

  test("test_dashboard_empty_database", async ({ request }) => {
    // This test relies on the overall dashboard structure being valid even
    // when the database is still relatively empty at the start of the suite.
    const res = await request.get(`${BASE_URL}/dashboard`);
    expect(res.status()).toBe(200);

    const body = await res.json();
    // All status buckets should be present with numeric values
    expect(typeof body.this_week_count).toBe("number");
    expect(typeof body.this_month_count).toBe("number");
    // avg_lint_score may be null when no runs exist
    expect(body.avg_lint_score === null || typeof body.avg_lint_score === "number").toBe(true);
    // intermediate_state_applications is always an array
    expect(Array.isArray(body.intermediate_state_applications)).toBe(true);
  });
});

// ---------------------------------------------------------------------------
// POST /applications/{id}/status
// ---------------------------------------------------------------------------

test.describe("POST /applications/{id}/status", () => {
  test.describe.configure({ mode: "serial" });

  let appId: string;

  test("test_valid_transition_captured_to_drafted", async ({ request }) => {
    appId = await seedApplication(request, {
      company: "StatusTransitionCo",
      job_title: "Transition Test Role",
    });

    const res = await request.post(`${BASE_URL}/applications/${appId}/status`, {
      data: { status: "drafted" },
    });
    expect(res.status()).toBe(200);

    const body = await res.json();
    expect(body.application_id).toBe(appId);
    expect(body.old_status).toBe("captured");
    expect(body.new_status).toBe("drafted");
    expect(typeof body.changed_at).toBe("string");
    expect(body.changed_at.length).toBeGreaterThan(0);
  });

  test("test_valid_transition_with_note", async ({ request }) => {
    // appId is now in "drafted" from previous test; advance to "applied" with a note
    const note = "Applied via LinkedIn Easy Apply";
    const res = await request.post(`${BASE_URL}/applications/${appId}/status`, {
      data: { status: "applied", note },
    });
    expect(res.status()).toBe(200);

    const body = await res.json();
    expect(body.new_status).toBe("applied");
    expect(body.note).toBe(note);
  });

  test("test_invalid_transition_returns_422", async ({ request }) => {
    // appId is now in "applied"; going back to "captured" is invalid
    const res = await request.post(`${BASE_URL}/applications/${appId}/status`, {
      data: { status: "captured" },
    });
    expect(res.status()).toBe(422);

    const body = await res.json();
    const detail = JSON.stringify(body.detail);
    expect(detail).toMatch(/[Ii]nvalid transition/);
  });

  test("test_not_found_returns_404", async ({ request }) => {
    const fakeId = "00000000-0000-4000-8000-000000000000";
    const res = await request.post(`${BASE_URL}/applications/${fakeId}/status`, {
      data: { status: "drafted" },
    });
    expect(res.status()).toBe(404);
  });
});

// ---------------------------------------------------------------------------
// GET /applications/search
// ---------------------------------------------------------------------------

test.describe("GET /applications/search", () => {
  test.beforeAll(async ({ request }) => {
    // Seed known applications for search tests
    await seedApplication(request, {
      company: "SearchTestAcme",
      job_title: "Backend Engineer",
      description: "Backend role at Acme.",
      source_url: "https://example.com/jobs/search-acme-1",
    });
    await seedApplication(request, {
      company: "SearchTestAcme",
      job_title: "Frontend Engineer",
      description: "Frontend role at Acme.",
      source_url: "https://example.com/jobs/search-acme-2",
    });
    await seedApplication(request, {
      company: "SearchTestBeta",
      job_title: "Product Manager",
      description: "PM role at Beta Inc.",
      source_url: "https://example.com/jobs/search-beta-1",
    });
  });

  test("test_search_by_company", async ({ request }) => {
    const res = await request.get(`${BASE_URL}/applications/search?company=SearchTestAcme`);
    expect(res.status()).toBe(200);

    const body = await res.json();
    expect(Array.isArray(body.results)).toBe(true);
    expect(body.results.length).toBeGreaterThanOrEqual(2);
    expect(typeof body.total).toBe("number");
    expect(body.total).toBeGreaterThanOrEqual(2);

    // All results should be from SearchTestAcme
    for (const result of body.results) {
      expect(result.company).toBe("SearchTestAcme");
    }
  });

  test("test_search_by_status", async ({ request }) => {
    const res = await request.get(`${BASE_URL}/applications/search?company=SearchTestBeta&status=captured`);
    expect(res.status()).toBe(200);

    const body = await res.json();
    expect(Array.isArray(body.results)).toBe(true);
    // The seeded Beta application starts as captured
    expect(body.results.length).toBeGreaterThanOrEqual(1);
    for (const result of body.results) {
      expect(result.status).toBe("captured");
    }
  });

  test("test_search_combined_filters", async ({ request }) => {
    const res = await request.get(
      `${BASE_URL}/applications/search?company=SearchTestAcme&status=captured`
    );
    expect(res.status()).toBe(200);

    const body = await res.json();
    expect(Array.isArray(body.results)).toBe(true);
    // Both Acme applications start as captured
    expect(body.results.length).toBeGreaterThanOrEqual(2);
    for (const result of body.results) {
      expect(result.company).toBe("SearchTestAcme");
      expect(result.status).toBe("captured");
    }
  });

  test("test_search_no_results", async ({ request }) => {
    const res = await request.get(`${BASE_URL}/applications/search?company=NoSuchCompanyXYZ`);
    expect(res.status()).toBe(200);

    const body = await res.json();
    expect(Array.isArray(body.results)).toBe(true);
    expect(body.results.length).toBe(0);
    expect(body.total).toBe(0);
  });
});

// ---------------------------------------------------------------------------
// GET /atoms/health
// ---------------------------------------------------------------------------

test.describe("GET /atoms/health", () => {
  test("test_atom_health_returns_correct_structure", async ({ request }) => {
    const res = await request.get(`${BASE_URL}/atoms/health`);
    expect(res.status()).toBe(200);

    const body = await res.json();
    expect(body).toHaveProperty("last_ingestion_date");
    expect(body).toHaveProperty("last_updated_date");
    expect(body).toHaveProperty("recency_buckets");
    expect(body).toHaveProperty("pending_count");
    expect(body).toHaveProperty("unquantified_count");
    expect(body).toHaveProperty("zero_selection_count");
    expect(body).toHaveProperty("retired_count");
    expect(body).toHaveProperty("coverage_gaps");

    expect(typeof body.recency_buckets).toBe("object");
    expect(typeof body.pending_count).toBe("number");
    expect(typeof body.unquantified_count).toBe("number");
    expect(typeof body.zero_selection_count).toBe("number");
    expect(typeof body.retired_count).toBe("number");
    expect(Array.isArray(body.coverage_gaps)).toBe(true);
  });

  test("test_atom_health_empty_database", async ({ request }) => {
    // At the start of the suite, the DB may have very few or no atoms
    const res = await request.get(`${BASE_URL}/atoms/health`);
    expect(res.status()).toBe(200);

    const body = await res.json();
    // Counts should be non-negative numbers (may be 0)
    expect(body.pending_count).toBeGreaterThanOrEqual(0);
    expect(body.retired_count).toBeGreaterThanOrEqual(0);
    expect(body.zero_selection_count).toBeGreaterThanOrEqual(0);
    // Dates can be null when no atoms exist
    expect(body.last_ingestion_date === null || typeof body.last_ingestion_date === "string").toBe(true);
    expect(body.last_updated_date === null || typeof body.last_updated_date === "string").toBe(true);
  });

  test("test_atom_health_reflects_created_atoms", async ({ request }) => {
    // Get baseline
    const baseRes = await request.get(`${BASE_URL}/atoms/health`);
    expect(baseRes.status()).toBe(200);
    const base = await baseRes.json();

    // Seed a new atom
    await seedAtom(request, {
      text_canonical: "Health check test atom: built distributed system serving 1M requests/day.",
    });

    const afterRes = await request.get(`${BASE_URL}/atoms/health`);
    expect(afterRes.status()).toBe(200);
    const after = await afterRes.json();

    // pending_count should have increased by at least 1
    expect(after.pending_count).toBeGreaterThan(base.pending_count);
  });
});

// ---------------------------------------------------------------------------
// POST /atoms
// ---------------------------------------------------------------------------

test.describe("POST /atoms", () => {
  test("test_create_atom_valid", async ({ request }) => {
    const res = await request.post(`${BASE_URL}/atoms`, {
      data: {
        atom_type: "achievement",
        text_canonical: "Increased revenue by 40% through optimization of the checkout funnel.",
      },
    });
    expect(res.status()).toBe(201);

    const body = await res.json();
    expect(body.atom_id).toBeDefined();
    expect(body.atom_id).toMatch(UUID_V4_RE);
    expect(body.atom_type).toBe("achievement");
    expect(body.review_status).toBe("pending");
    expect(typeof body.created_at).toBe("string");
    expect(body.created_at.length).toBeGreaterThan(0);
  });

  test("test_create_atom_invalid_type_returns_422", async ({ request }) => {
    const res = await request.post(`${BASE_URL}/atoms`, {
      data: {
        atom_type: "totally_invalid_type",
        text_canonical: "Some valid text here.",
      },
    });
    expect(res.status()).toBe(422);
  });

  test("test_create_atom_empty_text_returns_422", async ({ request }) => {
    const res = await request.post(`${BASE_URL}/atoms`, {
      data: {
        atom_type: "achievement",
        text_canonical: "",
      },
    });
    expect(res.status()).toBe(422);
  });
});

// ---------------------------------------------------------------------------
// PATCH /atoms/{id}/retire
// ---------------------------------------------------------------------------

test.describe("PATCH /atoms/{id}/retire", () => {
  test.describe.configure({ mode: "serial" });

  let atomId: string;

  test("test_retire_atom_with_reason", async ({ request }) => {
    atomId = await seedAtom(request, {
      text_canonical: "Led migration from monolith to microservices for core billing service.",
    });

    const res = await request.patch(`${BASE_URL}/atoms/${atomId}/retire`, {
      data: { reason: "No longer relevant to my target roles." },
    });
    expect(res.status()).toBe(200);

    const body = await res.json();
    expect(body.atom_id).toBe(atomId);
    expect(body.retirement_status).toBe("retired");
    expect(body.retirement_reason).toBe("No longer relevant to my target roles.");
    expect(typeof body.text_canonical_preview).toBe("string");
    expect(body.text_canonical_preview.length).toBeGreaterThan(0);
    expect(typeof body.updated_at).toBe("string");
    expect(body.updated_at.length).toBeGreaterThan(0);
  });

  test("test_retire_atom_without_reason", async ({ request }) => {
    const id = await seedAtom(request, {
      text_canonical: "Designed onboarding flow reducing time-to-first-value by 30%.",
    });

    const res = await request.patch(`${BASE_URL}/atoms/${id}/retire`, {
      data: {},
    });
    expect(res.status()).toBe(200);

    const body = await res.json();
    expect(body.atom_id).toBe(id);
    expect(body.retirement_status).toBe("retired");
    expect(body.retirement_reason === null || body.retirement_reason === undefined).toBe(true);
  });

  test("test_retire_atom_not_found_returns_404", async ({ request }) => {
    const fakeId = "00000000-0000-4000-8000-000000000001";
    const res = await request.patch(`${BASE_URL}/atoms/${fakeId}/retire`, {
      data: { reason: "test" },
    });
    expect(res.status()).toBe(404);
  });

  test("test_retire_reflects_in_health_report", async ({ request }) => {
    // Get health before
    const beforeRes = await request.get(`${BASE_URL}/atoms/health`);
    expect(beforeRes.status()).toBe(200);
    const before = await beforeRes.json();

    // Create and retire a new atom
    const id = await seedAtom(request, {
      text_canonical: "Built real-time analytics dashboard processing 500K events/hour.",
    });
    await request.patch(`${BASE_URL}/atoms/${id}/retire`, {
      data: { reason: "Retirement health report test." },
    });

    // Get health after
    const afterRes = await request.get(`${BASE_URL}/atoms/health`);
    expect(afterRes.status()).toBe(200);
    const after = await afterRes.json();

    // retired_count should have increased
    expect(after.retired_count).toBeGreaterThan(before.retired_count);
  });
});
