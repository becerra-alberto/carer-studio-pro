---
id: "2.3"
epic: 2
title: "Career Writing Principles Reference Document"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: high
estimation: small
depends_on: []
---

# Story 2.3 — Career Writing Principles Reference Document

## User Story
As a pipeline developer, I want a shared career writing principles reference document so that all composition and enrichment prompts apply consistent transformation rules, scoring rubrics, and quality standards without duplicating content across prompt files.

## Technical Context
This story produces a reference document, not a standalone prompt. It is included by other prompts via the `{{career_writing_principles}}` interpolation variable in `pipeline/llm.py`'s `load_prompt()` template rendering.

**Contents of the reference document:**

1. **Bullet review checklist** — the five qualities every career bullet must exhibit:
   - Business relevance: connects to revenue, users, or organizational goals
   - Technical substance: names specific tools, architectures, or techniques
   - Seniority signal: demonstrates ownership, scope, influence, or decision-making
   - Evidence: includes metrics, timelines, team sizes, or other concrete details
   - Clarity: readable by a non-specialist hiring manager in under 5 seconds

2. **Transformation rules** — deterministic rewriting patterns the enricher must apply:
   - Task to outcome: "Managed database migrations" -> "Reduced deployment downtime 40% by automating zero-downtime database migrations across 12 microservices"
   - Technical to commercial: "Refactored authentication module" -> "Eliminated 2,300 monthly support tickets by rebuilding authentication to support SSO and MFA"
   - Implicit seniority to explicit ownership/scope/influence: "Helped with hiring" -> "Designed and led technical interview process for 15-person platform team, improving offer acceptance rate from 60% to 85%"

3. **Strong verb inventory** — categorized by achievement type:
   - Delivery: shipped, launched, deployed, released, delivered
   - Scale: scaled, optimized, reduced, accelerated, automated
   - Leadership: led, directed, mentored, championed, established
   - Design: architected, designed, built, created, engineered
   - Impact: increased, decreased, eliminated, improved, transformed

4. **Anti-pattern catalog** — patterns the enricher must detect and fix:
   - Passive voice ("was responsible for" -> active ownership)
   - Duty description without outcome ("managed CI/CD pipeline" -> what improved?)
   - Vague quantifiers ("several", "many", "various" -> specific numbers or `[X]` placeholder)
   - Buzzword stuffing without substance ("leveraged cutting-edge AI" -> what specifically?)
   - Missing actor ("the system was redesigned" -> who did it?)

5. **Before/after examples library** — organized by role type:
   - Platform engineering (3 examples)
   - Product engineering (3 examples)
   - Data engineering (3 examples)
   - Engineering leadership (3 examples)
   Each example shows: raw atom text, identified gaps, transformation applied, enriched result.

6. **Scoring rubric definitions** — the canonical definitions for score levels 1-5 across all five dimensions, referenced by both the scorer prompt and the enrichment reviewer. This is the single source of truth for what each score level means.

**Prompt registry compliance:**
- File: `prompts/career_writing_principles_v1.md`
- Has YAML frontmatter: purpose, version, date, type (reference)
- Versioned and immutable once created. New versions create `_v2.md`, etc.
- Other prompts reference it via `{{career_writing_principles}}` — each caller loads this file via `load_prompt('career_writing_principles_v1.md')` and passes the content in the `variables` dict to `interpolate()`. `load_prompt()` does NOT auto-resolve reference documents.

## Acceptance Criteria

### AC1: File Exists with Correct Structure
- **Given** the file `prompts/career_writing_principles_v1.md` exists
- **When** inspected
- **Then** it has YAML frontmatter with fields: purpose, version (1), date, type ("reference"). The body contains all 6 sections listed in the technical context.

### AC2: Bullet Review Checklist Complete
- **Given** the reference document body
- **When** the bullet review checklist section is read
- **Then** it defines exactly 5 qualities (business_relevance, technical_substance, seniority_signal, evidence, clarity) with clear definitions and pass/fail criteria for each

### AC3: Transformation Rules with Examples
- **Given** the reference document body
- **When** the transformation rules section is read
- **Then** it contains at least 3 transformation patterns (task_to_outcome, technical_to_commercial, implicit_to_explicit_seniority), each with a before/after example

### AC4: Anti-Pattern Catalog
- **Given** the reference document body
- **When** the anti-pattern catalog section is read
- **Then** it contains at least 5 named anti-patterns, each with a detection rule and fix pattern

### AC5: Before/After Examples by Role Type
- **Given** the reference document body
- **When** the examples library section is read
- **Then** it contains at least 3 examples each for platform engineering, product engineering, data engineering, and engineering leadership (12 minimum total)

### AC6: Interpolation Variable Works
- **Given** a caller loads the principles file via `load_prompt('career_writing_principles_v1.md')` which returns `(template, path, hash)` with frontmatter stripped
- **When** the caller passes `{"career_writing_principles": template}` as a variable to `interpolate()` on another prompt containing `{{career_writing_principles}}`
- **Then** `{{career_writing_principles}}` is replaced with the full body content of `prompts/career_writing_principles_v1.md` (frontmatter already stripped by `load_prompt`)
- **Note:** `load_prompt()` does NOT auto-resolve reference documents. The caller (enricher, composer, quality gate) is responsible for loading the principles file and including its content in the `variables` dict passed to `interpolate()`. This is the established pattern: callers build the variables dict, `interpolate()` does simple `{{key}}` replacement.

### AC7: Scoring Rubric Definitions
- **Given** the reference document body
- **When** the scoring rubric section is read
- **Then** it defines score levels 1 through 5 for each of the 5 dimensions (technical_depth, commercial_relevance, seniority_signal, evidence_quality, clarity)

## Test Definition

### Unit Tests
- Verify `prompts/career_writing_principles_v1.md` exists and is valid YAML frontmatter + markdown body
- Verify all 6 required sections are present (search for section headings)
- Verify at least 12 before/after examples exist in the examples library
- Verify `load_prompt()` correctly interpolates `{{career_writing_principles}}` into a template that references it (mock a simple prompt file with the variable, verify substitution)

### Integration/E2E Tests
- Not applicable (this is a static reference document; integration is validated when the enricher and scorer prompts are tested in Stories 2.2 and 2.4)

## Files to Create/Modify
- `prompts/career_writing_principles_v1.md` — shared reference document for career writing standards (create)
