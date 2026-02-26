---
id: "8.9"
epic: 8
title: "Capture Schema Versioning"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: medium
estimation: small
depends_on: ["6.2"]
---

# Story 8.9 — Capture Schema Versioning

## User Story
As an API maintainer, I want the capture endpoint to accept both `url` and `source_url` field names and enforce schema versioning so that the GAS prototype's `url` field works without breaking the Chrome extension's `source_url`, and future breaking changes are caught at the API boundary.

## Technical Context

The Chrome extension sends `source_url`. The GUI contract type says `source_url`. But some GAS prototype code sends `url`. The `POST /api/v1/capture` endpoint must accept both field names, with `source_url` as the canonical field going forward.

Additionally, a `schema_version` field is added to the capture request (Decision 9 — versioned capture payload). The server rejects payloads with an unsupported schema version with a clear error message.

Implementation: Add a `model_validator(mode="before")` to the existing `CaptureRequest` model in `server/models.py`:

```python
class CaptureRequest(BaseModel):
    schema_version: int = Field(default=1)
    job_title: str = Field(..., min_length=1)
    company: str = Field(..., min_length=1)
    description: Optional[str] = Field(default=None)
    source_url: str = Field(..., min_length=1)
    url: str | None = Field(default=None, exclude=True)
    location: str = Field(default="")
    notes: str = Field(default="")
    captured_at: Optional[str] = Field(default=None)
    linkedin_job_id: Optional[str] = Field(default=None)
    work_arrangement: Optional[str] = Field(default=None)
    employment_type: Optional[str] = Field(default=None)
    seniority_level: Optional[str] = Field(default=None)

    @model_validator(mode="before")
    @classmethod
    def normalize_and_validate(cls, data):
        if isinstance(data, dict):
            # Schema version check (Decision 9)
            sv = data.get("schema_version", 1)
            if sv != 1:
                raise ValueError(
                    f"schema_version {sv} not supported, expected 1"
                )
            # Field normalization: url -> source_url
            if "url" in data and "source_url" not in data:
                data["source_url"] = data.pop("url")
        return data
```

Key behaviors:
- `url` is an alias for backward compatibility only. If both `url` and `source_url` are provided, `source_url` takes precedence (the `url` field is ignored because the `if` condition only fires when `source_url` is absent).
- `schema_version` defaults to `1` for backward compatibility with existing extension code that does not send it.
- Version bumps happen only on breaking changes (removed or renamed required fields), not on additive changes.
- The `url` field has `exclude=True` so it does not appear in serialized responses or OpenAPI schema output fields.

No changes to the capture handler logic in `server/main.py` are needed beyond what the model validator handles. The stored field is always `source_url`.

## Acceptance Criteria

### AC1: Send with url field (no source_url)
- **Given** a capture payload with `"url": "https://example.com/job/123"` and no `source_url` field
- **When** I call `POST /api/v1/capture` with this payload
- **Then** the response is 201 and the application is stored with `source_url = "https://example.com/job/123"`

### AC2: Send with source_url field (canonical)
- **Given** a capture payload with `"source_url": "https://example.com/job/456"` and no `url` field
- **When** I call `POST /api/v1/capture` with this payload
- **Then** the response is 201 and the application is stored with `source_url = "https://example.com/job/456"`

### AC3: Both url and source_url provided
- **Given** a capture payload with both `"url": "https://old.com"` and `"source_url": "https://canonical.com"`
- **When** I call `POST /api/v1/capture` with this payload
- **Then** the response is 201 and the application is stored with `source_url = "https://canonical.com"` (source_url takes precedence)

### AC4: Unsupported schema version rejected (Decision 9)
- **Given** a capture payload with `"schema_version": 2`
- **When** I call `POST /api/v1/capture` with this payload
- **Then** the response is 422 with error message containing `"schema_version 2 not supported, expected 1"`

### AC5: Missing schema_version defaults to 1
- **Given** a capture payload with no `schema_version` field (as existing extension code sends)
- **When** I call `POST /api/v1/capture` with this payload
- **Then** the response is 201 (defaults to schema_version=1, succeeds)

### AC6: Neither url nor source_url provided
- **Given** a capture payload with neither `url` nor `source_url`
- **When** I call `POST /api/v1/capture` with this payload
- **Then** the response is 422 (source_url is required)

### AC7: url field excluded from response
- **Given** a successful capture using the `url` field alias
- **When** the response is returned
- **Then** the response body does not contain a `url` field (only `application_id` and `status` per `CaptureResponse`)

## Test Definition

### Unit Tests
- `test_capture_url_alias_accepted` — Send payload with `url` only; verify 201 and `source_url` stored correctly
- `test_capture_source_url_canonical` — Send payload with `source_url` only; verify 201
- `test_capture_both_url_and_source_url` — Send both; verify `source_url` takes precedence
- `test_capture_schema_version_2_rejected` — Send `schema_version: 2`; verify 422 with clear error message
- `test_capture_schema_version_0_rejected` — Send `schema_version: 0`; verify 422
- `test_capture_no_schema_version_defaults` — Omit `schema_version`; verify 201 (defaults to 1)
- `test_capture_missing_both_url_fields` — Omit both `url` and `source_url`; verify 422
- `test_capture_url_field_excluded_from_serialization` — Verify `url` not in Pydantic `model_dump()` output

### Integration/E2E Tests
- Extend existing Playwright capture test to verify both `url` and `source_url` field names work on `POST /api/v1/capture`. Port 18104.

## Files to Create/Modify
- `server/models.py` — Update `CaptureRequest` with `schema_version` field, `url` alias field, and `model_validator` (modify)
