---
id: "4.2"
epic: 4
title: "Quality Evaluator and Repair Module with Prompts"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: critical
estimation: large
depends_on: ["4.1", "1.3"]
---

# Story 4.2 — Quality Evaluator and Repair Module with Prompts

## User Story
As a job applicant, I want my generated resume and cover letter to be evaluated for writing quality beyond structural compliance so that weak bullets are identified and automatically repaired before I review the output.

## Technical Context
This story creates the core quality gate module (`pipeline/quality_gate.py`) and its two prompts. The module sits between structural lint and HITL Gate C in the generation pipeline (wiring happens in Story 4.3).

**Evaluator flow:**
1. Receives composed resume JSON, cover letter JSON, JD analysis, and enriched atoms (if available).
2. Builds the quality evaluator prompt by interpolating these inputs into `prompts/quality_evaluator_v1.md`.
3. Invokes the LLM via `IntelligenceProvider` from the registry (stage: `"quality_gate"`).
4. Parses the structured JSON response into a list of `BulletQualityScore` objects.
5. Applies the configurable threshold to determine `quality_pass`.
6. Returns `QualityGateResult`.

**Repair flow:**
1. Receives the list of failing `BulletQualityScore` objects (those below the score threshold).
2. Builds the quality repair prompt with each bullet's text, its issues, and its `revision_instruction`.
3. Invokes the LLM via `IntelligenceProvider` (same stage, can be different provider).
4. Returns a list of improved bullet strings, positionally matched to the input.

**Quality evaluator prompt checks:**
- Task-only bullets with no outcome or impact
- Vague action verbs (e.g., "helped", "assisted", "worked on")
- No commercial relevance to the target role
- No seniority signal appropriate to the candidate level
- Excessive tool/technology listing without context
- Unsupported claims (no evidence or quantification)
- Low specificity (could apply to anyone in the field)
- Repetitive sentence structures across bullets
- Poor alignment between bullet content and the target role

**Provider usage:** The module resolves its provider from the intelligence provider registry (Story 1.3) using stage `"quality_gate"`. A different provider than the composer is recommended for diversity of judgment but not enforced.

**Fail-closed rule:** If the LLM response fails JSON parse or schema validation, the quality gate returns a failing `QualityGateResult` with `quality_failures` containing the parse error. Quality data is never silently skipped.

## Acceptance Criteria

### AC1: evaluate_quality returns valid QualityGateResult
- **Given** a composed resume JSON, cover letter JSON, and JD analysis
- **When** `evaluate_quality()` is called
- **Then** it returns a `QualityGateResult` with per-bullet scores matching the bullets in the input, an overall score, and a correct `quality_pass` verdict against the configured threshold

### AC2: Weak bullets are correctly flagged
- **Given** a resume containing task-only bullets with no outcomes
- **When** `evaluate_quality()` is called
- **Then** those bullets have `overall` scores below 3.0, non-empty `issues` lists, and populated `revision_instruction` fields

### AC3: Strong bullets pass cleanly
- **Given** a resume containing well-crafted bullets with outcomes, metrics, and role alignment
- **When** `evaluate_quality()` is called
- **Then** those bullets have `overall` scores above 3.0 and empty `issues` lists

### AC4: repair_quality returns improved bullets
- **Given** a list of flagged `BulletQualityScore` objects with revision instructions
- **When** `repair_quality()` is called
- **Then** it returns a list of replacement bullet strings, one per input, positionally matched

### AC5: Quality evaluator prompt exists with correct frontmatter
- **Given** `prompts/quality_evaluator_v1.md`
- **When** the file is read
- **Then** it has YAML frontmatter with purpose, input variables, expected output schema, version, and date; the body uses `{{resume_json}}`, `{{cover_letter_json}}`, `{{analysis_json}}`, `{{enriched_atoms_json}}` interpolation variables; and the expected output schema matches `list[BulletQualityScore]`

### AC6: Quality repair prompt exists with correct frontmatter
- **Given** `prompts/quality_repair_v1.md`
- **When** the file is read
- **Then** it has YAML frontmatter with purpose, input variables, expected output schema, version, and date; the body uses `{{flagged_bullets_json}}` interpolation variable; and the expected output schema is `list[str]`

### AC7: Fail-closed on invalid LLM output
- **Given** the LLM returns unparseable output for the evaluator
- **When** `evaluate_quality()` processes the response
- **Then** it returns a `QualityGateResult` with `quality_pass=False` and `quality_failures` containing a description of the parse/validation error

### AC8: Provider resolved from registry
- **Given** an intelligence provider is registered for stage `"quality_gate"`
- **When** `evaluate_quality()` or `repair_quality()` is called
- **Then** the call is routed through that provider, and `quality_provider` in the result reflects the provider name

## Test Definition

### Unit Tests
- Mock provider returns valid evaluator JSON for a fixture resume; assert `QualityGateResult` fields are correctly populated.
- Mock provider returns valid evaluator JSON with 3/10 bullets below threshold; assert `quality_pass=True` at default 30% threshold.
- Mock provider returns valid evaluator JSON with 5/10 bullets below threshold; assert `quality_pass=False` at default 30% threshold.
- Mock provider returns garbage text; assert `quality_pass=False` and `quality_failures` contains parse error.
- Mock provider returns valid repair JSON; assert returned strings are positionally matched to input bullets.
- Verify `evaluate_quality` calls provider with stage `"quality_gate"`.
- Verify prompts are loaded from `prompts/quality_evaluator_v1.md` and `prompts/quality_repair_v1.md`.
- When enriched atoms are `None`, evaluator still runs (prompt has empty atoms context).

## Files to Create/Modify
- `pipeline/quality_gate.py` — `evaluate_quality()` and `repair_quality()` functions (create)
- `prompts/quality_evaluator_v1.md` — Quality evaluator prompt with YAML frontmatter (create)
- `prompts/quality_repair_v1.md` — Quality repair prompt with YAML frontmatter (create)
