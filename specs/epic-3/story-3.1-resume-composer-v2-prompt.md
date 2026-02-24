---
id: "3.1"
epic: 3
title: "Resume Composer v2 Prompt"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: high
estimation: medium
depends_on: ["2.3", "2.4"]
---

# Story 3.1 — Resume Composer v2 Prompt

## User Story
As a job applicant, I want the resume composer to apply career-coaching writing principles and role-specific emphasis so that my generated resume uses polished, impact-driven bullets instead of raw atom text.

## Technical Context

Create `prompts/resume_composer_v2.md` following the existing prompt convention (YAML frontmatter, `{{variable}}` interpolation, versioned filename). The v1 prompt (`resume_composer_v1.md`) remains untouched.

The v2 prompt introduces several new capabilities while preserving the same `ResumeJSON` output schema for backward compatibility:

1. **Career writing principles** — injected via `{{career_writing_principles}}` interpolation variable. These principles are defined externally (by Story 2.3) and passed in at compose time. The prompt instructs the LLM to apply them to every bullet.

2. **Role-archetype emphasis** — conditional sections keyed on `{{role_archetype}}` (from `ApplicationAnalysis`). Each archetype gets tailored guidance:
   - `platform_engineering`: emphasize scale, reliability, infrastructure ownership, SLAs
   - `product_engineering`: emphasize user impact, feature delivery, cross-functional collaboration
   - `data_engineering`: emphasize pipeline throughput, data quality, schema evolution
   - `devops_sre`: emphasize uptime, incident response, automation coverage
   - `management_leadership`: emphasize team growth, strategic decisions, organizational outcomes

3. **Bullet construction formula** — `Action + What changed + Why it mattered + Evidence`. Each bullet must follow this structure. The prompt includes 3-4 before/after examples showing: raw atom text -> enriched atom text -> final resume bullet.

4. **Anti-patterns** — explicit list of patterns to avoid: task-log bullets ("Responsible for..."), tool-dump bullets ("Used Python, SQL, Docker..."), vague verbs ("Helped with...", "Worked on..."), unquantified claims without evidence anchors.

5. **Quality self-check** — the LLM is instructed to review its own output before responding, checking: every bullet follows the formula, no anti-patterns present, atom_ids are correctly cited, role-archetype emphasis is reflected.

6. **Enriched atoms input** — `{{enriched_atoms_json}}` contains an array where each atom has: `atom_id`, `text` (raw), `enriched_text` (may be null), `atom_type`, `quality_score`, `gap_labels`. The prompt instructs: prefer `enriched_text` when available, fall back to `text`, always cite the original `atom_id`.

### Prompt Header (frontmatter)

```yaml
purpose: resume_composer
version: 2
input_variables:
  - enriched_atoms_json
  - analysis_json
  - role_archetype
  - seniority_level
  - career_writing_principles
  - distinct_role_count
output_schema: ResumeJSON
date: 2026-02-24
```

## Acceptance Criteria

### AC1: Prompt File Exists with Correct Structure
- **Given** the prompts directory exists
- **When** the prompt file `prompts/resume_composer_v2.md` is created
- **Then** it has valid YAML frontmatter with purpose, version, input_variables, output_schema, and date fields
- **Then** all six input variables are listed: `enriched_atoms_json`, `analysis_json`, `role_archetype`, `seniority_level`, `career_writing_principles`, `distinct_role_count`
- **Then** the output_schema is `ResumeJSON` (identical to v1)

### AC2: Career Writing Principles Interpolation
- **Given** the prompt body
- **When** `{{career_writing_principles}}` appears in the prompt
- **Then** it is placed in a clearly delineated section that instructs the LLM to apply these principles to every bullet

### AC3: Role-Archetype Conditional Sections
- **Given** the prompt body
- **When** `{{role_archetype}}` is referenced
- **Then** the prompt contains distinct guidance blocks for at least five archetypes: platform_engineering, product_engineering, data_engineering, devops_sre, management_leadership
- **Then** each block specifies what to emphasize and what to de-emphasize for that archetype

### AC4: Bullet Construction Formula and Examples
- **Given** the prompt body
- **When** the bullet construction section is present
- **Then** it defines the formula: Action + What changed + Why it mattered + Evidence
- **Then** it includes at least 3 before/after examples (raw atom -> enriched atom -> final bullet)

### AC5: Anti-Pattern List
- **Given** the prompt body
- **When** the anti-patterns section is present
- **Then** it explicitly lists at least 4 anti-patterns with examples of what NOT to write

### AC6: Enriched Atom Handling Instructions
- **Given** the prompt body
- **When** the enriched atoms input section is present
- **Then** it instructs the LLM to prefer `enriched_text` over `text` when non-null
- **Then** it instructs the LLM to always cite the original `atom_id` regardless of which text variant is used

### AC7: V1 Prompt Untouched
- **Given** `prompts/resume_composer_v1.md` exists
- **When** this story is complete
- **Then** `resume_composer_v1.md` has not been modified (verified by unchanged git hash)

## Test Definition

### Unit Tests
- Prompt file parses as valid Markdown with valid YAML frontmatter
- All six expected `{{variable}}` placeholders are present in the prompt body
- Output schema field in frontmatter matches `ResumeJSON`
- V1 prompt file is unchanged (compare SHA-256 before/after)

### Integration/E2E Tests (if applicable)
- None. Prompt quality is validated through manual iteration and Story 3.4 wiring tests.

## Files to Create/Modify
- `prompts/resume_composer_v2.md` — v2 resume composition prompt with career coaching principles, role-archetype emphasis, bullet formula, anti-patterns, and enriched atom handling (create)
