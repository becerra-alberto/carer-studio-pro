---
id: "7.2"
epic: 7
title: "Repair Provenance"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: small
depends_on: []
---

# Story 7.2 — Repair Provenance

## User Story
As a job applicant reviewing generated output, I want repaired bullets to retain their original text and repair reason so that I can understand what changed, why it changed, and revert to the original if preferred.

## Technical Context

When the quality gate identifies bullets scoring below the `FAILING_SCORE_THRESHOLD` (3.0), `repair_quality()` in `pipeline/quality_gate.py` generates improved text. The `_substitute_repaired_bullets()` function in `pipeline/generate.py` (line 374) then replaces the bullet text in-place:

```python
# Current behavior — overwrites with no trace
bullet["text"] = text
```

This destroys the original text. There is no record that a repair occurred, what the original said, or why the repair was needed. The provenance chain breaks: `atom_ids` on the bullet still reference atoms that sourced the original text, but the visible text is now different.

**After this story**, `_substitute_repaired_bullets()` annotates each repaired bullet with metadata before overwriting:

```python
bullet["repaired"] = True
bullet["original_text"] = bullet["text"]  # preserve pre-repair text
bullet["repair_reason"] = score.revision_instruction or "; ".join(score.issues)
bullet["text"] = text  # apply repaired text
```

**Key design decisions:**
- `atom_ids` are left unchanged on repaired bullets. The atoms are provenance for the *content*, not the *phrasing*. The repair is a phrasing transformation, not a content change. This is an intentional design choice documented in the PRD.
- `repair_reason` is derived from the `BulletQualityScore.revision_instruction` field (preferred) or falls back to joining `BulletQualityScore.issues` with "; " if `revision_instruction` is None.
- Bullets that are NOT repaired (passing bullets, or bullets where substitution fails) must NOT have the `repaired` flag. The absence of `repaired` key or `repaired=False` both indicate an unrepaired bullet.
- The GUI (future story) renders repaired bullets with a badge and an expandable before/after diff. A "Use Original" button restores `original_text` as `text` and removes the `repaired` flag.
- No database schema change required. Repair annotations live in the in-memory resume dict and are serialized to `run_outputs.resume_json` as part of the normal generation flow.

**BulletQualityScore fields used:**
- `location`: e.g., `"experience[0].bullets[2]"` — used for matching
- `issues`: `list[str]` — detected problems
- `revision_instruction`: `str | None` — targeted repair instruction from the quality gate
- `overall`: `float` — score used for threshold comparison

## Acceptance Criteria

### AC1: Repaired bullet has metadata
- **Given** a bullet that fails quality with score below 3.0 and is successfully repaired
- **When** `_substitute_repaired_bullets()` completes
- **Then** the bullet dict contains `repaired=True`, `original_text` set to the pre-repair text, `repair_reason` set to the quality gate's revision instruction, and `text` set to the repaired text

### AC2: Original text preserved exactly
- **Given** a bullet with text "Led team of 5" that is repaired to "Directed cross-functional team of 5 engineers"
- **When** `_substitute_repaired_bullets()` completes
- **Then** `bullet["original_text"]` is exactly "Led team of 5" (no trimming, no modification)

### AC3: atom_ids unchanged after repair
- **Given** a bullet with `atom_ids=["abc-123", "def-456"]` that is repaired
- **When** `_substitute_repaired_bullets()` completes
- **Then** `bullet["atom_ids"]` remains `["abc-123", "def-456"]` — identical to pre-repair

### AC4: Unrepaired bullets have no repaired flag
- **Given** bullets that passed quality (score >= 3.0) or were not in the failing set
- **When** `_substitute_repaired_bullets()` completes
- **Then** those bullets do NOT have a `repaired` key, or have `repaired=False`

### AC5: Repair reason falls back to issues
- **Given** a failing `BulletQualityScore` where `revision_instruction` is `None` and `issues` is `["Lacks quantification", "Vague scope"]`
- **When** `_substitute_repaired_bullets()` processes this bullet
- **Then** `bullet["repair_reason"]` is `"Lacks quantification; Vague scope"`

### AC6: Failed substitution does not add repaired flag
- **Given** a failing bullet whose location string cannot be parsed (e.g., `"invalid_location"`)
- **When** `_substitute_repaired_bullets()` skips this bullet with a warning
- **Then** no `repaired` flag is added to any bullet in the resume dict for that location

## Test Definition

### Unit Tests
- `test_repaired_bullet_has_metadata` — Mock a resume dict with one failing bullet. Call `_substitute_repaired_bullets()` with a repaired text. Verify `repaired=True`, `original_text` matches the old text, `repair_reason` matches the `BulletQualityScore.revision_instruction`, and `text` is the repaired string.
- `test_original_text_preserved_exactly` — Set bullet text to a string with leading spaces and special characters. After repair, verify `original_text` is byte-for-byte identical to the pre-repair text.
- `test_atom_ids_unchanged_after_repair` — Set `atom_ids` on a bullet dict before repair. Verify `atom_ids` is unchanged after `_substitute_repaired_bullets()` runs.
- `test_unrepaired_bullets_no_flag` — Create resume dict with 3 bullets, only 1 failing. After repair, verify the 2 passing bullets do not have a `repaired` key.
- `test_repair_reason_falls_back_to_issues` — Create `BulletQualityScore` with `revision_instruction=None` and `issues=["A", "B"]`. Verify `repair_reason` is `"A; B"`.
- `test_failed_substitution_no_repaired_flag` — Pass an unparseable location string. Verify no `repaired` key appears on any bullet in the resume dict.

### Integration/E2E Tests
- Covered by Story 7.1 integration test and existing quality gate e2e tests. The repair annotations are serialized as part of `resume_json` in `run_outputs` and require no separate e2e verification.

## Files to Create/Modify
- `pipeline/generate.py` — Modify `_substitute_repaired_bullets()` to annotate bullets with `repaired`, `original_text`, and `repair_reason` before overwriting `text` (modify)
- `tests/unit/test_repair_provenance.py` — Unit tests for repair annotation logic (create)
