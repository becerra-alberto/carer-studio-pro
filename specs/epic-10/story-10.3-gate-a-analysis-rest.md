---
id: "10.3"
epic: 10
title: "Gate A Analysis Review via REST"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["10.2"]
---

# Story 10.3 — Gate A Analysis Review via REST

## User Story
As a GUI user, I want the generation pipeline to pause at Gate A when the JD analysis has not been confirmed so that I can review, edit, and approve the analysis through the browser before the pipeline continues to atom retrieval.

## Technical Context

Gate A (analysis review) currently lives outside `generate.py`. The existing flow is:
1. User runs `POST /analyze` to trigger JD analysis (produces `status='draft'`).
2. User confirms analysis via CLI (`display_analysis()` in `pipeline/hitl.py`), setting `status='confirmed'`.
3. User triggers generation, which requires `status='confirmed'` in `application_analysis`.

In REST mode, the generate endpoint must handle the full flow. When `gate_mode="rest"` and the analysis is not yet confirmed:
1. The pipeline serializes the analysis as Gate A state.
2. Writes to `run_gate_state` with `gate_name='gate_a'`, `status='pending'`.
3. Publishes SSE `run.gate_reached` event with `gate: "gate_a"`.
4. Blocks on `threading.Event.wait()`.
5. On approval, reads any modifications from `run_gate_state.user_modifications`.
6. Applies modifications (edited analysis fields, adjusted rubric weights) and persists the confirmed analysis to `application_analysis`.
7. Proceeds to scoring/enrichment/retrieval.

### Gate A vs. Other Gates

Gate A is unique because it may or may not be needed. If the analysis is already `status='confirmed'`, the pipeline skips Gate A entirely. The generate endpoint must check:

```python
analysis_row = conn.execute(
    "SELECT status FROM application_analysis WHERE application_id = ?",
    (application_id,)
).fetchone()

if analysis_row and analysis_row[0] == "confirmed":
    # Skip Gate A, proceed directly
elif gate_mode == "rest":
    # Serialize Gate A state, pause, wait for approval
elif gate_mode == "stdin":
    # Interactive display_analysis() flow
elif gate_mode == "skip":
    # Auto-confirm draft analysis
```

### Gate A State Contents

The serialized state for Gate A includes:

```python
gate_a_state = {
    "application_id": application_id,
    "analysis": {
        "role_archetype": analysis["role_archetype"],
        "seniority_level": analysis["seniority_level"],
        "rubric": analysis["rubric"],
        "must_haves": analysis["must_haves"],
        "nice_to_haves": analysis["nice_to_haves"],
        "keywords": analysis["keywords"],
        "company_context": analysis["company_context"],
        "role_summary": analysis["role_summary"],
    },
    "rubric_weights": analysis["rubric"],  # duplicated for clarity in the GUI
}

# Decision 14: dealbreakers is optional metadata
if "dealbreakers" in analysis and analysis["dealbreakers"]:
    gate_a_state["dealbreakers"] = analysis["dealbreakers"]
```

### Applying Gate A Modifications

When Gate A is approved with modifications, the handler applies edits to the analysis:

```python
def apply_gate_a_modifications(conn, application_id, modifications):
    """Apply user edits from Gate A approval to application_analysis."""
    if modifications is None:
        # Approved as-is, just confirm
        _confirm(conn, application_id)
        return

    # modifications may contain any subset of editable fields
    editable = {"must_haves", "nice_to_haves", "keywords", "rubric",
                "role_archetype", "seniority_level"}
    for field, value in modifications.items():
        if field in editable:
            _persist_field(conn, application_id, field, value)

    _confirm(conn, application_id)
```

This reuses the same field persistence logic as the existing `_edit_flow` in `pipeline/hitl.py` but without the interactive loop.

### Integration with generate.py

In `run_generation_pipeline()`, the Gate A check happens before Stage 1 (validate confirmed analysis). The current Stage 1 code (lines 508-566) raises `ValueError` if no confirmed analysis exists. With REST mode:

1. If analysis is `draft` and `gate_mode="rest"`, enter Gate A (serialize, wait, apply).
2. If analysis is `draft` and `gate_mode="skip"`, auto-confirm (existing behavior).
3. If analysis is `draft` and `gate_mode="stdin"`, the existing interactive flow via `display_analysis()` must be called before `run_generation_pipeline()` by the caller (unchanged).
4. If analysis is `confirmed`, skip Gate A entirely (all modes).

For REST mode, the Gate A handling is inserted before Stage 1 in `generate.py`, and on successful approval the pipeline falls through to the existing Stage 1 validation which now finds `status='confirmed'`.

## Acceptance Criteria

### AC1: Unconfirmed analysis triggers Gate A in REST mode
- **Given** an application with `application_analysis.status = 'draft'` and `gate_mode="rest"`
- **When** `run_generation_pipeline()` is called
- **Then** the pipeline writes a Gate A state to `run_gate_state` with `gate_name='gate_a'`, `status='pending'`, and blocks

### AC2: Confirmed analysis skips Gate A
- **Given** an application with `application_analysis.status = 'confirmed'` and `gate_mode="rest"`
- **When** `run_generation_pipeline()` is called
- **Then** no Gate A row is written to `run_gate_state` and the pipeline proceeds directly to retrieval

### AC3: Gate A approval confirms analysis and resumes
- **Given** the pipeline is blocked at Gate A in REST mode
- **When** the gate is approved (status='approved', no modifications) and the event is signaled
- **Then** `application_analysis.status` is updated to `'confirmed'` and the pipeline proceeds past Stage 1

### AC4: Gate A approval with modifications applies edits
- **Given** the pipeline is blocked at Gate A in REST mode
- **When** the gate is approved with `modifications = {"must_haves": ["Python 3+", "AWS"], "rubric": {"keyword_coverage": 0.4, "domain_fit": 0.2, "impact": 0.2, "leadership": 0.2}}`
- **Then** the `application_analysis` row is updated with the modified `must_haves` and `rubric`, status is set to `'confirmed'`, and the pipeline resumes with the updated analysis

### AC5: Dealbreakers present in serialized state
- **Given** an analysis containing `dealbreakers: ["Requires active security clearance"]`
- **When** Gate A state is serialized
- **Then** the serialized JSON includes `"dealbreakers": ["Requires active security clearance"]`

### AC6: Dealbreakers absent when not in analysis
- **Given** an analysis without a `dealbreakers` field (or with empty list)
- **When** Gate A state is serialized
- **Then** the serialized JSON does not contain a `dealbreakers` key

### AC7: Skip mode auto-confirms draft analysis
- **Given** an application with `application_analysis.status = 'draft'` and `gate_mode="skip"`
- **When** `run_generation_pipeline()` is called
- **Then** the analysis is auto-confirmed (status updated to `'confirmed'`) without any gate state write

## Test Definition

### Unit Tests
- `test_gate_a_triggered_for_draft_rest_mode` -- Draft analysis + `gate_mode="rest"` writes Gate A state to DB, blocks.
- `test_gate_a_skipped_for_confirmed` -- Confirmed analysis + `gate_mode="rest"` skips Gate A entirely (no gate state row).
- `test_gate_a_approval_confirms_analysis` -- Approve Gate A, verify `application_analysis.status = 'confirmed'`.
- `test_gate_a_approval_with_edits` -- Approve Gate A with modified must_haves and rubric, verify DB fields updated and status confirmed.
- `test_gate_a_dealbreakers_in_state` -- Analysis with dealbreakers, verify they appear in serialized Gate A state.
- `test_gate_a_dealbreakers_absent` -- Analysis without dealbreakers, verify key absent in serialized Gate A state.
- `test_gate_a_skip_mode_auto_confirms` -- Draft analysis + `gate_mode="skip"` auto-confirms without gate state write.
- `test_gate_a_modifications_only_editable_fields` -- Modifications with an unknown field key are silently ignored.

### Integration/E2E Tests
- Covered by Story 10.6 (HITL E2E Tests), test scenario 2: Gate A round-trip.

## Files to Create/Modify
- `pipeline/generate.py` -- Add Gate A handling before Stage 1: check analysis status, branch by gate_mode, serialize/wait/apply for REST mode (modify)
- `pipeline/gate_state.py` -- Add `serialize_gate_a_state()` and `apply_gate_a_modifications()` functions (modify)
- `pipeline/hitl.py` -- Add `gate_mode` parameter to `display_analysis()` for REST branching; existing stdin logic unchanged (modify)
