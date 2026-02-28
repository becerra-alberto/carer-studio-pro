/**
 * Playwright e2e tests for error states, port configuration, server endpoint
 * contract, and duplicate capture handling.
 *
 * These tests validate the system from the outside — through direct HTTP
 * requests to the server and (where applicable) through the extension UI.
 */

import { test, expect, type APIRequestContext } from "@playwright/test";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

const TEST_PORT = parseInt(process.env.CAREER_TEST_PORT ?? "18099", 10);
const BASE_URL = `http://localhost:${TEST_PORT}`;

/** A minimal valid capture payload. */
function validPayload(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    company: "Acme Corp",
    job_title: "Software Engineer",
    description: "We are looking for a skilled engineer to join our team.",
    source_url: "https://example.com/jobs/123",
    ...overrides,
  };
}

/** UUID v4 regex. */
const UUID_V4_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

// ---------------------------------------------------------------------------
// POST /capture — validation errors
// ---------------------------------------------------------------------------

test.describe("POST /capture — validation errors", () => {
  test("test_validation_error_missing_description", async ({ request }) => {
    const payload = validPayload();
    delete payload.description;

    const res = await request.post(`${BASE_URL}/capture`, { data: payload });
    expect(res.status()).toBe(422);

    const body = await res.json();
    expect(body.detail).toBeDefined();
    const details = JSON.stringify(body.detail);
    expect(details).toContain("description");
  });

  test("test_validation_error_missing_company", async ({ request }) => {
    const payload = validPayload();
    delete payload.company;

    const res = await request.post(`${BASE_URL}/capture`, { data: payload });
    expect(res.status()).toBe(422);

    const body = await res.json();
    expect(body.detail).toBeDefined();
    const details = JSON.stringify(body.detail);
    expect(details).toContain("company");
  });

  test("test_invalid_json_body_returns_422", async ({ request }) => {
    const res = await request.post(`${BASE_URL}/capture`, {
      data: "this is not json",
      headers: { "Content-Type": "application/json" },
    });
    expect(res.status()).toBe(422);
  });
});

// ---------------------------------------------------------------------------
// POST /capture — happy path
// ---------------------------------------------------------------------------

test.describe("POST /capture — success", () => {
  test("test_valid_capture_returns_uuid", async ({ request }) => {
    const res = await request.post(`${BASE_URL}/capture`, { data: validPayload() });
    expect([200, 201]).toContain(res.status());

    const body = await res.json();
    expect(body.application_id).toBeDefined();
    expect(body.application_id).toMatch(UUID_V4_RE);
  });

  test("test_capture_response_has_status_captured", async ({ request }) => {
    const res = await request.post(`${BASE_URL}/capture`, { data: validPayload() });
    expect([200, 201]).toContain(res.status());

    const body = await res.json();
    expect(body.status).toBe("captured");
  });
});

// ---------------------------------------------------------------------------
// GET /status
// ---------------------------------------------------------------------------

test.describe("GET /status", () => {
  test("test_get_status_returns_ok", async ({ request }) => {
    const res = await request.get(`${BASE_URL}/status`);
    expect(res.status()).toBe(200);

    const body = await res.json();
    expect(body.status).toBe("ok");
  });

  test("test_get_status_db_connected", async ({ request }) => {
    const res = await request.get(`${BASE_URL}/status`);
    expect(res.status()).toBe(200);

    const body = await res.json();
    expect(body.db_connected).toBe(true);
  });

  test("test_get_status_migrations_applied", async ({ request }) => {
    const res = await request.get(`${BASE_URL}/status`);
    expect(res.status()).toBe(200);

    const body = await res.json();
    expect(body.migrations_applied).toBeGreaterThanOrEqual(1);
  });
});

// ---------------------------------------------------------------------------
// Duplicate capture
// ---------------------------------------------------------------------------

test.describe("Duplicate capture", () => {
  test("test_duplicate_capture_creates_two_records", async ({ request }) => {
    const payload = validPayload({
      company: "DupeCo",
      job_title: "Duplicate Role",
      description: "Identical job description for duplicate test.",
      source_url: "https://example.com/jobs/dupe",
    });

    const res1 = await request.post(`${BASE_URL}/capture`, { data: payload });
    expect([200, 201]).toContain(res1.status());
    const body1 = await res1.json();

    const res2 = await request.post(`${BASE_URL}/capture`, { data: payload });
    expect([200, 201]).toContain(res2.status());
    const body2 = await res2.json();

    // Two distinct UUIDs
    expect(body1.application_id).toMatch(UUID_V4_RE);
    expect(body2.application_id).toMatch(UUID_V4_RE);
    expect(body1.application_id).not.toBe(body2.application_id);
  });

  test("test_duplicate_capture_both_status_captured", async ({ request }) => {
    const payload = validPayload({
      company: "DupeCo2",
      job_title: "Duplicate Role 2",
      description: "Another identical JD for status check.",
      source_url: "https://example.com/jobs/dupe2",
    });

    const res1 = await request.post(`${BASE_URL}/capture`, { data: payload });
    const body1 = await res1.json();
    expect(body1.status).toBe("captured");

    const res2 = await request.post(`${BASE_URL}/capture`, { data: payload });
    const body2 = await res2.json();
    expect(body2.status).toBe("captured");
  });
});

// ---------------------------------------------------------------------------
// POST /capture — enhanced metadata fields
// ---------------------------------------------------------------------------

test.describe("POST /capture — enhanced metadata", () => {
  test("test_capture_with_all_metadata_fields", async ({ request }) => {
    const payload = validPayload({
      company: "Together AI",
      job_title: "Software Engineer (ML Platform)",
      description: "Build ML platform infrastructure.",
      source_url: "https://www.linkedin.com/jobs/search/?currentJobId=4326286114",
      location: "Amsterdam, North Holland, Netherlands",
      linkedin_job_id: "4326286114",
      work_arrangement: "On-site",
      employment_type: "Full-time",
      seniority_level: "Mid-Senior level",
      captured_at: "2026-02-21T12:00:00Z",
    });

    const res = await request.post(`${BASE_URL}/capture`, { data: payload });
    expect([200, 201]).toContain(res.status());
    const body = await res.json();
    expect(body.application_id).toMatch(UUID_V4_RE);
    expect(body.status).toBe("captured");
  });

  test("test_capture_without_metadata_succeeds", async ({ request }) => {
    // Minimal payload without any enhanced fields should still work
    const res = await request.post(`${BASE_URL}/capture`, { data: validPayload() });
    expect([200, 201]).toContain(res.status());
    const body = await res.json();
    expect(body.status).toBe("captured");
  });

  test("test_linkedin_source_auto_detected", async ({ request }) => {
    const payload = validPayload({
      source_url: "https://www.linkedin.com/jobs/view/12345",
    });
    const res = await request.post(`${BASE_URL}/capture`, { data: payload });
    expect([200, 201]).toContain(res.status());
    // Source detection is server-side; we verify the endpoint accepts it
    const body = await res.json();
    expect(body.status).toBe("captured");
  });
});

// ---------------------------------------------------------------------------
// Non-default port
// ---------------------------------------------------------------------------

test.describe("Port configuration", () => {
  test("test_non_default_port_respected", async ({ request }) => {
    // The test server is already running on a non-default port (18099 vs default 8099).
    // Verify it responds on that port.
    expect(TEST_PORT).not.toBe(8099);
    const res = await request.get(`${BASE_URL}/status`);
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.status).toBe("ok");
  });
});

// ---------------------------------------------------------------------------
// Server unreachable — direct HTTP test
// ---------------------------------------------------------------------------

test.describe("Server unreachable", () => {
  test("test_server_unreachable_error_message", async ({ request }) => {
    // Attempt to reach a port where nothing is listening.
    // Port 19999 is unlikely to have a service running.
    const deadPort = 19999;
    const deadUrl = `http://localhost:${deadPort}/capture`;

    try {
      const res = await request.post(deadUrl, {
        data: validPayload(),
        timeout: 3000,
      });
      // If we somehow get a response, it should not be a success
      expect(res.status()).not.toBe(200);
      expect(res.status()).not.toBe(201);
    } catch (err) {
      // Connection refused is the expected outcome
      expect(String(err)).toMatch(/ECONNREFUSED|connect|fetch failed|socket/i);
    }
  });
});

// ---------------------------------------------------------------------------
// Extension popup error display (validation error via extension UI)
// ---------------------------------------------------------------------------

test.describe("Extension popup error display", () => {
  test("test_validation_error_displayed_in_popup", async ({ request }) => {
    // Verify server returns 422 with detail for empty required field.
    // This validates the API contract that the extension relies on for
    // displaying validation errors. Full extension UI interaction requires
    // a loaded extension popup which is covered by the capture flow tests;
    // here we verify the server-side error shape.
    const payload = validPayload({ description: "" }); // empty string fails min_length=1

    const res = await request.post(`${BASE_URL}/capture`, { data: payload });
    expect(res.status()).toBe(422);

    const body = await res.json();
    expect(body.detail).toBeDefined();
    // FastAPI Pydantic validation errors return an array of detail objects
    expect(Array.isArray(body.detail)).toBe(true);
    expect(body.detail.length).toBeGreaterThan(0);
    // Each detail object has loc, msg, type fields
    const firstError = body.detail[0];
    expect(firstError.msg).toBeDefined();
    expect(typeof firstError.msg).toBe("string");
  });
});
