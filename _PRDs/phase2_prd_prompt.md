# Phase 2 PRD: Job Application Asset Pipeline — Thin Slice End-to-End Generation

## Context & Purpose

Phase 1 established two foundations: a SQLite knowledge base of structured career atoms
(from ingested career documents) and a captured job description (from the Chrome extension).
Phase 2 connects them. It is the first phase in which the system performs its core job:
taking a captured job description and a populated atom database and producing two tailored,
linted, rendered PDF documents — a resume and a cover letter — delivered to a Finder folder.

Phase 2 is called a "thin slice" because retrieval is intentionally naive (keyword matching,
no embeddings), composition quality is functional but not optimised, and the linter enforces
structure rather than polish. The goal is a working, auditable end-to-end pipeline. Quality
optimisation is Phase 3.

Phase 2 builds four sequential modules:

1. **Module C — JD Analyzer**: Extracts structured requirements, keywords, and a rubric from
   a captured JD.
2. **Module D — Retriever & Ranker (v1)**: Selects and ranks atoms from the knowledge base
   using keyword matching and a HITL selection gate.
3. **Module E — Composer**: Generates schema-validated resume and cover letter JSON with
   full atom citation.
4. **Module F — Linter, Renderer & Deliverer**: Validates composition outputs, renders PDFs
   from HTML templates, and delivers files to a deterministic Finder path with a full run
   audit trail.

These modules are sequential. Each module's output is the next module's input. They must
be independently executable via CLI commands with explicit inputs and outputs at every
boundary.

Phase 2 also introduces the run tracking tables (`runs`, `run_selection`, `run_outputs`)
that form the audit trail for every generation run.

---

## System Constraints (Inherited from Phase 1 — Non-Negotiable)

- Local-first. No data leaves the machine except via `claude -p` subprocess calls.
- macOS only.
- Deterministic outputs. Same inputs must produce same outputs.
- Fail closed. Invalid or schema-failing LLM output halts the current run with a logged
  error. Nothing is written to the database or filesystem on failure.
- All LLM calls use `claude -p` as a subprocess. Prompts are passed as string arguments.
  Output is written to a temp file and read back. The Anthropic SDK is never used.
- All prompts live in `/prompts/` as versioned `.md`/`.txt` files. Prompts are never
  inlined in code.
- Schema validation is mandatory on every LLM output before any write.
- All SQLite writes are transactional.
- Every run is fully auditable: inputs, selections, outputs, prompt versions, and model
  versions are all recorded.

---

## Phase 2 Constraints (Additional)

- **No embeddings in Phase 2.** Retrieval uses keyword matching only. Embedding-based
  semantic retrieval is Phase 3. Do not scaffold or stub embedding infrastructure.
- **Composition must cite atoms.** Every bullet and every paragraph in the composed output
  must reference the `atom_id`(s) it was derived from. Uncited content is a validation
  failure.
- **No new facts.** The composer may rephrase and combine atoms but may not introduce
  claims, metrics, or details not present in the selected atom set.
- **Templates are fixed structure.** The renderer uses pre-defined HTML/CSS templates.
  Template structure does not change based on LLM output. The JSON schema drives content
  population only.
- **Repair loop is single-pass.** If composition output fails the linter, one repair
  invocation is attempted. If the repaired output still fails, the run halts at HITL
  Gate C and the user decides how to proceed.
- **PDF rendering uses headless Chromium.** No other rendering approach is permitted.

---

## Tech Stack

- **Python** — all pipeline modules (analyzer, retriever, composer, linter, deliverer).
- **FastAPI** — local server extended with new endpoints for Phase 2 run management.
- **SQLite** — extended with Phase 2 tables via numbered migrations.
- **`claude -p`** — all LLM invocations (JD analysis, composition, repair).
- **HTML/CSS templates** — resume and cover letter layout. Stored in `/templates/`.
- **Headless Chromium** — PDF rendering from HTML templates.
- **Playwright** — e2e tests for all new server endpoints.

---

## New CLI Commands in Phase 2

All commands display `--help` documentation. All commands operate against the configured
SQLite database and log to the rotating log file from Phase 1.

- `analyze_jd --application_id <uuid>` — runs JD analysis for a captured application.
- `generate_assets --application_id <uuid>` — runs the full generation pipeline:
  retrieval → HITL gate → composition → lint → HITL gate → render → deliver.
- `generate_assets --application_id <uuid> --skip-hitl` — non-interactive mode for
  automated testing. Uses automatic atom selection and skips all HITL gates.
- `list_runs` — lists all runs with status, application_id, company, role, and timestamp.
- `show_run --run_id <uuid>` — displays full details of a completed or failed run.

---

## Module C: JD Analyzer

### Purpose

Transform a raw captured JD (stored in the `applications` table) into a structured
`application_analysis` record that the retriever and composer can consume deterministically.

### User Journey

1. User runs `analyze_jd --application_id <uuid>`.
2. The CLI retrieves the JD text from the `applications` table.
3. It invokes `claude -p` with the versioned JD analysis prompt, passing the JD text.
4. The output is schema-validated against the `application_analysis` schema.
5. On validation success, the record is written to `application_analysis` with
   `status = draft`.
6. **HITL Gate A**: The CLI displays the extracted analysis fields for the user to review.
   The user can confirm as-is, edit any field inline, or abort.
7. On confirmation, the record is updated to `status = confirmed`.
8. On abort, the record remains `status = draft` and no further processing occurs.

### JD Analysis Output Schema

The `application_analysis` record must contain:

- `must_haves` — json array of strings. Skills, experiences, or qualifications described
  as required, essential, or must-have in the JD.
- `nice_to_haves` — json array of strings. Skills described as preferred, bonus, or
  nice-to-have.
- `responsibilities` — json array of strings. The core things this role does day-to-day.
- `keywords` — json array of strings. All high-signal technical and domain terms extracted
  from the JD, including those implicit in responsibilities.
- `role_archetype` — enum: `engineering | product | data | design | operations |
  leadership | other`.
- `seniority_level` — enum: `junior | mid | senior | staff | principal | lead | manager |
  director | vp | exec`.- `rubric` — json object with weights summing to 1.0:
  `{keyword_coverage, domain_fit, impact, leadership}`. Weights are suggested by the
  LLM based on JD emphasis and are editable at HITL Gate A.
- `dealbreakers` — json array of strings. Requirements that if unmet make the application
  non-viable (e.g. "must have active security clearance", "must be based in NYC").
- `analysis_version` — string. Hash of the prompt file version and model used.

Validation failures: if any required field is missing or empty, or if rubric weights do
not sum to 1.0 (within floating point tolerance of 0.001), the output is a validation
failure. The raw output is logged, the record is not written, and the CLI surfaces the
specific error.

### HITL Gate A Display Format

```
=== JD Analysis: [Role Title] at [Company] ===

Seniority:     [level]
Archetype:     [archetype]

Must-haves:
  1. [item]
  2. [item]
  ...

Nice-to-haves:
  1. [item]
  ...

Top keywords:  [comma-separated list]

Rubric weights:
  Keyword coverage:  [weight]
  Domain fit:        [weight]
  Impact:            [weight]
  Leadership:        [weight]

Dealbreakers:
  [item or "none detected"]

[C]onfirm  [E]dit  [A]bort >
```

Editing opens the specific field for inline modification. After editing, the display
refreshes and the user confirms again. Edits are persisted to the `application_analysis`
record before confirmation.

---

## Module D: Retriever & Ranker (v1)

### Purpose

Given a confirmed `application_analysis`, select a ranked set of atoms from the knowledge
base that best satisfies the JD requirements, and present the selection to the user for
review before composition begins.

### Retrieval Logic (v1 — Keyword Matching Only)

No embeddings. No vector search. The following deterministic scoring logic applies to every
atom in the database with `review_status = accepted` and `confidentiality != private`:

1. **Keyword coverage score**: Count how many JD `keywords` appear in the concatenation of
   `atom.text_canonical + atom.domain_tags + atom.tool_tags`. Divide by total JD keyword
   count. Weight: `rubric.keyword_coverage`.
2. **Domain fit score**: Count tag overlaps between atom tags and JD keywords, normalised
   to 0–1. Weight: `rubric.domain_fit`.
3. **Impact score**: Use `atom.strength_score` directly. Weight: `rubric.impact`.
4. **Leadership score**: 1.0 if `atom.atom_type = leadership`, else 0.0.
   Weight: `rubric.leadership`.
5. **Recency multiplier**: `atom.recency_score` applied as a tiebreaker multiplier.
   Not a rubric component.
6. **Diversity penalty**: For atoms sharing the same `role_id`, apply a configurable
   diminishing returns penalty to the second, third, etc. atom selected from that role.
   This prevents all selected atoms coming from one job.

Final score = (weighted sum of components 1–4) × recency multiplier × diversity penalty.

Rank all atoms by final score descending. Select the top N candidates where N is
configurable per output type (default: resume selects top 12, cover letter selects top 5
from the same ranked list).

This logic is fully deterministic: given the same atom database and the same confirmed
`application_analysis`, the same atoms are always selected in the same order.

### Coverage Checklist

After scoring, compute a coverage checklist against `must_haves`:

For each must-have, check whether at least one selected atom's tags or canonical text
contains a keyword match for that must-have. Mark each must-have as `covered` or
`uncovered`.

Uncovered must-haves are surfaced prominently at HITL Gate B. They are not a blocking
failure but require explicit user acknowledgement.

### Run Initialisation

A `runs` record is created with `status = in_progress` at the start of retrieval.
If the pipeline fails at any subsequent stage, the run is updated to `status = failed`
with the failure reason logged. Partial runs are not resumable mid-pipeline — the user
starts a new run, which creates a new `runs` record.

### HITL Gate B Display Format

```
=== Atom Selection: [Role Title] at [Company] ===

Selected atoms (ranked):

 #   Score  Type                    Preview
 1   0.94   achievement             Reduced deployment time by 40%...
 2   0.91   project                 Built internal analytics dashboard...
 3   0.88   skill_evidence          Extensive use of dbt, Airflow...
 ...

Coverage checklist:
  ✓ Python                 (covered by atoms #3, #7)
  ✓ Data pipeline design   (covered by atom #2)
  ✗ Stakeholder management (NOT COVERED — no matching atom found)

[C]onfirm  [S]wap <#> <replacement_rank>  [A]dd <atom_id>  [R]emove <#>  [A]bort >
```

Swap shows the next-ranked atoms not currently in the selection as candidates. The
selection is written to `run_selection` on confirmation with each atom's `rank_score`,
`rank_position`, `reason_codes`, and `keywords_covered`.

---

## Module E: Composer

### Purpose

Given a confirmed atom selection, produce schema-validated `resume.json` and
`cover_letter.json`. All content must derive from the selected atoms. No new facts may
be introduced.

### Two Separate Composition Invocations

Resume and cover letter are composed by two separate `claude -p` subprocess calls using
two separate versioned prompts. They run sequentially. Each is independently
schema-validated and citation-audited.

Both prompts receive:
- The confirmed `application_analysis` (must-haves, keywords, rubric, role context).
- The selected atom set: `text_canonical`, `atom_type`, `domain_tags`, `tool_tags`,
  `metrics` for each atom.
- The target output JSON schema.
- Hard constraints: max word counts per section, required sections, citation requirement.

### Resume JSON Schema

```json
{
  "resume": {
    "header": {
      "name": "string",
      "email": "string",
      "phone": "string",
      "location": "string",
      "linkedin_url": "string (optional)"
    },
    "summary": {
      "text": "string (2-3 sentences, max 60 words)",
      "atom_ids": ["uuid"]
    },
    "experience": [
      {
        "company": "string",
        "title": "string",
        "start_date": "string",
        "end_date": "string",
        "location": "string",
        "bullets": [
          {
            "text": "string (single action-oriented bullet, max 25 words)",
            "atom_ids": ["uuid"],
            "keywords_covered": ["string"]
          }
        ]
      }
    ],
    "skills": {
      "categories": [
        {
          "name": "string",
          "items": ["string"]
        }
      ],
      "atom_ids": ["uuid"]
    },
    "education": [
      {
        "institution": "string",
        "degree": "string",
        "field": "string",
        "graduation_year": "string"
      }
    ]
  }
}
```

Resume validation rules:
- `summary.atom_ids` must not be empty.
- Every bullet must have at least one `atom_id`.
- Every `atom_id` referenced must exist in the confirmed selection set.
- No bullet may exceed 25 words.
- Summary may not exceed 60 words.
- At least 3 experience entries must be present if the atom database contains atoms
  from 3 or more distinct roles.
- `skills` section is required and non-empty.

### Cover Letter JSON Schema

```json
{
  "cover_letter": {
    "recipient": {
      "company": "string",
      "role_title": "string"
    },
    "opening": {
      "text": "string (1 paragraph, max 80 words)",
      "atom_ids": ["uuid"]
    },
    "body": [
      {
        "paragraph": "string (max 100 words per paragraph)",
        "atom_ids": ["uuid"],
        "must_haves_addressed": ["string"]
      }
    ],
    "closing": {
      "text": "string (1 paragraph, max 60 words)",
      "atom_ids": ["uuid"]
    }
  }
}
```

Cover letter validation rules:
- Opening, body (minimum 2 paragraphs), and closing are all required.
- Every section and paragraph must cite at least one `atom_id`.
- Every `atom_id` referenced must exist in the confirmed selection set.
- No paragraph may exceed its word limit.
- At least one body paragraph must list a `must_haves_addressed` entry matching an item
  in `application_analysis.must_haves`.

### Citation Audit

After schema validation, run a deterministic citation audit on each output:
- Collect all `atom_ids` referenced across the entire document.
- Verify every referenced `atom_id` exists in `run_selection` for this run.
- Verify no atom from outside the selection set is cited.
- If either check fails: validation failure, halt, log raw output.

### Composition Failure and Repair Loop

If either composition call fails schema validation or citation audit:
1. Log the failure: item identifier, prompt version, raw output, specific validation errors.
2. Invoke the repair prompt via `claude -p`, passing the original failing output, the
   schema, and the specific errors as a structured list.
3. Re-validate the repaired output.
4. If repaired output passes: continue to linting.
5. If repaired output also fails: update run to `status = failed`, surface all errors at
   HITL Gate C, halt rendering. The user may abort or (with explicit override) trigger a
   fresh composition attempt from scratch.

---

## Module F: Linter, Renderer & Deliverer

### Linter

Runs after composition, before rendering. Fully deterministic — no LLM involved.

Lint checks:
- **Keyword coverage**: Percentage of `application_analysis.keywords` appearing in the
  resume output. Default threshold: 70% (configurable).
- **Quantification rate**: Percentage of experience bullets containing a numeric metric.
  Default threshold: 50% (configurable).
- **Repetition check**: Flag any phrase of 5+ words appearing more than once across the
  resume body.
- **Length estimate**: Estimate rendered page count from word count and template structure.
  Flag if resume exceeds 2 pages or cover letter exceeds 1 page.
- **Section completeness**: All required sections present and non-empty.
- **Bullet length**: Flag bullets exceeding 25 words.
- **Readability**: Flesch-Kincaid grade level on cover letter body. Flag if above grade 14.

Lint result schema:
```json
{
  "pass": true | false,
  "scores": {
    "keyword_coverage": 0.0,
    "quantification_rate": 0.0,
    "repetition_count": 0,
    "estimated_resume_pages": 0.0,
    "estimated_cover_letter_pages": 0.0,
    "readability_grade": 0.0
  },
  "failures": ["string"],
  "warnings": ["string"],
  "fix_suggestions": [
    {
      "location": "string (e.g. experience[0].bullets[2])",
      "issue": "string",
      "suggestion": "string"
    }
  ]
}
```

Pass is determined by zero failures. Warnings do not block. All thresholds are defined
in a settings file — never hardcoded in lint logic.

If lint fails, the repair loop is triggered for the specific failing locations only.
The full output is not recomposed — only flagged sections are repaired (single pass).

### HITL Gate C Display Format

```
=== Generation Review: [Role Title] at [Company] ===

Lint:     PASS | FAIL
Keywords: [score]% ([threshold]% required)
Bullets:  [score]% quantified ([threshold]% required)
Length:   Resume ~[N] pages  /  Cover letter ~[N] pages
Grade:    [N]

[Warnings]
[Failures + fix suggestions]

Atoms used:       [count]
Must-haves:       [covered]/[total] covered
Uncovered:        [list or "none"]

[P]review HTML  [R]ender and save  [A]bort >
```

"Preview HTML" opens rendered HTML in the default browser without saving any files.
"Render and save" triggers the renderer and deliverer.
"Abort" marks the run `aborted` and halts.

If lint failed after repair exhaustion, Gate C prominently displays remaining failures.
The user may still choose to render (override). Override is logged in `runs.hitl_overrides`.

### Renderer

Inputs: `resume.json`, `cover_letter.json`, versioned HTML/CSS templates.
Outputs: `resume.html`, `cover_letter.html`, `resume.pdf`, `cover_letter.pdf`.

Template conventions:
- Templates live in `/templates/` versioned by filename: `resume_v1.html`,
  `cover_letter_v1.html`.
- Templates contain no logic — only named placeholder tokens for string substitution.
- Token replacement is deterministic. Same JSON input always produces the same HTML.
- Template version used is recorded in the `runs` record.

PDF rendering via headless Chromium:
- Paper size: US Letter.
- Margins: 0.75 inch all sides (configurable per template).
- No Chromium-added headers or footers.
- Output is a single-file PDF with no interactive elements.

### Deliverer

Delivery path convention:

```
~/Documents/JobApps/<Company>/<Role>/<YYYY-MM-DD>/
```

`<Company>` and `<Role>` are slugified (lowercase, spaces → underscores, special
characters removed). If the directory already exists (re-run on same day), append `_v2`,
`_v3`, etc. rather than overwriting.

Files saved per run:
- `resume.pdf`
- `cover_letter.pdf`
- `resume.json`
- `cover_letter.json`
- `lint_report.json`
- `run_summary.md` — atoms used, keywords covered, must-haves status, lint scores,
  prompt versions, model versions, run_id, delivery path.

On completion, `run_outputs` is updated with all paths and `runs.status` is set to
`success`. The CLI prints the delivery directory path.

---

## New Database Tables (Phase 2 Migrations)

All tables added via numbered migration files continuing from Phase 1's sequence.

**application_analysis**
- `application_id` (foreign key → applications, primary key)
- `must_haves` (json array)
- `nice_to_haves` (json array)
- `keywords` (json array)
- `responsibilities` (json array)
- `role_archetype` (enum string: engineering | product | data | design | operations | leadership | other)
- `seniority_level` (enum string)
- `rubric` (json)
- `dealbreakers` (json array)
- `analysis_version` (string)
- `status` (enum: draft | confirmed)
- `created_at`, `updated_at`

**runs**
- `run_id` (uuid, primary key)
- `application_id` (foreign key → applications)
- `started_at`, `ended_at`
- `pipeline_version` (git hash)
- `template_versions` (json)
- `prompt_versions` (json)
- `model_versions` (json)
- `status` (enum: in_progress | success | failed | aborted)
- `failure_reason` (nullable string)
- `hitl_overrides` (json)
- `timing_breakdown` (json)

**run_selection**
- `run_id` (foreign key → runs)
- `atom_id` (foreign key → atoms)
- `rank_score` (float)
- `rank_position` (integer)
- `reason_codes` (json)
- `keywords_covered` (json array)
- Primary key: (run_id, atom_id)

**run_outputs**
- `run_id` (foreign key → runs, primary key)
- `resume_json` (text)
- `cover_letter_json` (text)
- `lint_report_json` (text)
- `resume_pdf_path` (string)
- `cover_letter_pdf_path` (string)
- `delivery_directory` (string)

---

## FastAPI Server — Phase 2 Additions

- `POST /analyze` — triggers JD analysis for an `application_id`. Returns the
  `application_analysis` record on success or a structured error on failure.
- `GET /analysis/{application_id}` — retrieves analysis record for an application.
- `GET /runs` — lists runs. Supports query params: `status`, `application_id`, `limit`.
- `GET /runs/{run_id}` — returns full run detail including outputs and selection.
- `POST /runs/{run_id}/abort` — marks a run as aborted if currently `in_progress`.

All endpoints validated via Pydantic models. All require corresponding Playwright tests.

---

## Automated Testing Requirements

All Phase 1 testing conventions apply without exception. Phase 2 additions:

**Playwright (e2e — new server endpoints):**
- `POST /analyze` with a valid `application_id` (backed by fixture JD text and mock
  `claude -p` response) returns a valid `application_analysis` schema.
- `POST /analyze` with a non-existent `application_id` returns 404.
- `GET /runs/{run_id}` returns correct run record after a completed `--skip-hitl` run.
- All Phase 2 response schemas are validated. No real LLM calls in any test.

**pytest (unit — pipeline):**
- Retriever: given a fixture atom set and confirmed analysis, the ranked output matches
  the expected order deterministically across multiple invocations.
- Coverage checklist: given a fixture selection and must-haves, correctly identifies
  covered and uncovered items.
- Composer schema validation: a fixture LLM response missing `atom_ids` on a bullet
  fails validation and nothing is written to the database.
- Citation audit: a fixture output citing an `atom_id` not in `run_selection` fails.
- Repair loop: given a failing composition, the repair prompt is invoked exactly once.
  If it also fails, the run halts with `status = failed`.
- Linter: given fixture resume JSON with known 60% keyword coverage against a 70%
  threshold, lint result is `pass: false` with the correct failure message.
- Deliverer: files are written to the correct slugified path. Re-running the same
  application on the same date produces a `_v2` directory, not an overwrite.
- `--skip-hitl` mode: full pipeline completes without user input and produces correct
  output files.

**Golden run integration test:**
- A complete golden fixture lives in `/tests/golden/`: JD text, 10+ atom
  records, expected `application_analysis`, expected selection ranking, expected lint
  scores.
- `test_golden_run` runs the full pipeline in `--skip-hitl` mode against this fixture
  and asserts all outputs match golden expectations.
- This test must pass before Phase 2 is considered complete.

---

## Acceptance Criteria — Phase 2

- Given a populated atom database and a captured JD, running `generate_assets
  --application_id <uuid>` produces two PDFs in the correct Finder path within 5 minutes.
- Every bullet in the resume traces to at least one `atom_id` in `run_selection`.
- The `run_summary.md` lists every atom used, keyword covered, must-have status, and
  all prompt versions.
- Re-running the same application produces a versioned new directory without overwriting.
- `list_runs` shows the completed run with status and delivery path.
- `--skip-hitl` mode produces the same PDFs without any terminal interaction.
- The golden run integration test passes.
- All Playwright and pytest tests pass.

---

## Out of Scope for Phase 2

- Embedding-based semantic retrieval.
- Regression harness with golden JD set.
- Prompt version performance comparison.
- Per-ATS Playwright form filling.
- Multi-template support.
- Email or outreach tracking.
- Any automated submission.
