---
id: "3.2"
epic: 3
title: "Cover Letter Composer v2 Prompt"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: high
estimation: medium
depends_on: ["2.3", "2.4"]
---

# Story 3.2 — Cover Letter Composer v2 Prompt

## User Story
As a job applicant, I want the cover letter composer to build a flowing narrative argument for my candidacy using my strongest enriched evidence themes so that the cover letter is compelling and distinct from a prose paraphrase of resume bullets.

## Technical Context

Create `prompts/cover_letter_composer_v2.md` following the existing prompt convention. The v1 prompt (`cover_letter_composer_v1.md`) remains untouched.

The cover letter is fundamentally different from the resume. The resume is a structured evidence inventory; the cover letter is a persuasive narrative. The v2 prompt encodes this distinction explicitly.

### Narrative Structure

The prompt enforces a five-part structure:
1. **Motivation** — why this role, this company, this mission (drawn from JD analysis)
2. **Fit** — how the candidate's trajectory aligns with the role's needs
3. **Evidence** — 2-3 strongest themes from enriched atoms, woven into narrative (not bullet-listed)
4. **Differentiator** — what sets this candidate apart (drawn from highest-scoring atoms)
5. **Close** — forward-looking statement, call to next step

### Theme Selection Logic

The prompt instructs the LLM to select 2-3 evidence themes, not dump all atoms. Selection criteria:
- Prefer atoms with highest `quality_score` values
- Group atoms by theme (e.g., "scaling distributed systems", "cross-functional leadership")
- Pick themes that best address the JD's stated priorities
- Each theme is supported by 1-2 specific enriched atoms as evidence anchors

### Tone and Register by Seniority

The prompt includes seniority-specific tone guidance via `{{seniority_level}}`:
- `junior/mid`: enthusiastic, learning-oriented, specific about contributions
- `senior`: confident, results-oriented, technical depth
- `staff/principal`: strategic, systems-thinking, organizational impact
- `director/vp`: vision-setting, team-building, business outcome language

### Input Variables

```yaml
purpose: cover_letter_composer
version: 2
input_variables:
  - enriched_atoms_json
  - analysis_json
  - role_archetype
  - seniority_level
  - career_writing_principles
output_schema: CoverLetterJSON
date: 2026-02-24
```

### Key Design Decisions

- The prompt explicitly states: "This is NOT a prose version of the resume. Do not convert resume bullets into paragraphs."
- `{{career_writing_principles}}` is injected and applied to narrative prose (not bullets)
- `{{enriched_atoms_json}}` provides the full atom set but the prompt instructs selection of 2-3 themes only
- Atom citations are embedded naturally ("In my work at X, I..." referencing atom_id internally) rather than as visible footnotes

## Acceptance Criteria

### AC1: Prompt File Exists with Correct Structure
- **Given** the prompts directory exists
- **When** the prompt file `prompts/cover_letter_composer_v2.md` is created
- **Then** it has valid YAML frontmatter with purpose, version, input_variables, output_schema, and date fields
- **Then** all five input variables are listed: `enriched_atoms_json`, `analysis_json`, `role_archetype`, `seniority_level`, `career_writing_principles`
- **Then** the output_schema is `CoverLetterJSON` (identical to v1)

### AC2: Five-Part Narrative Structure
- **Given** the prompt body
- **When** the narrative structure section is present
- **Then** it defines all five parts: Motivation, Fit, Evidence, Differentiator, Close
- **Then** each part has clear guidance on content source and writing approach

### AC3: Theme Selection Rules
- **Given** the prompt body
- **When** the theme selection section is present
- **Then** it instructs the LLM to select exactly 2-3 themes (not all atoms)
- **Then** selection is guided by atom quality scores and JD priority alignment
- **Then** the prompt explicitly prohibits dumping all atoms into the letter

### AC4: Seniority-Based Tone Guidance
- **Given** the prompt body
- **When** `{{seniority_level}}` is referenced
- **Then** the prompt contains distinct tone guidance for at least four seniority tiers
- **Then** each tier specifies vocabulary register, confidence level, and framing approach

### AC5: Anti-Resume-Paraphrase Instruction
- **Given** the prompt body
- **When** the composition instructions are present
- **Then** the prompt explicitly states that the cover letter must not be a prose paraphrase of resume bullets
- **Then** it provides at least one example of what NOT to do (resume bullet turned into paragraph) versus what TO do (narrative evidence weaving)

### AC6: Career Writing Principles Integration
- **Given** the prompt body
- **When** `{{career_writing_principles}}` appears
- **Then** it is applied to narrative prose quality, not bullet construction
- **Then** the prompt clarifies how principles apply differently in narrative vs. resume context

### AC7: V1 Prompt Untouched
- **Given** `prompts/cover_letter_composer_v1.md` exists
- **When** this story is complete
- **Then** `cover_letter_composer_v1.md` has not been modified

## Test Definition

### Unit Tests
- Prompt file parses as valid Markdown with valid YAML frontmatter
- All five expected `{{variable}}` placeholders are present in the prompt body
- Output schema field in frontmatter matches `CoverLetterJSON`
- V1 prompt file is unchanged (compare SHA-256 before/after)

### Integration/E2E Tests (if applicable)
- None. Prompt quality is validated through manual iteration and Story 3.4 wiring tests.

## Files to Create/Modify
- `prompts/cover_letter_composer_v2.md` — v2 cover letter composition prompt with narrative structure, theme selection, seniority tone guidance, and enriched atom handling (create)
