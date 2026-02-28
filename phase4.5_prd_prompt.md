# Phase 4.5 PRD: Intelligence-Guided Career Writing System

## What This Phase Is About

By the end of Phase 4, the pipeline is fast, tracked, and auditable. It captures job
descriptions, analyses them, retrieves relevant atoms, composes a resume and cover letter,
lints the output, renders PDFs, and delivers them to Finder. The machinery works.

What it does not do is write well.

The resume composer prompt is essentially empty — a schema header and "return JSON." The
cover letter prompt has structural constraints but no writing guidance. The linter checks
keywords and word counts but cannot tell the difference between a weak task-log bullet and
a compelling senior-level achievement statement. The atoms themselves are raw evidence
extracts — faithful to the source but unrefined, unframed, and unsuitable as final
candidate-facing resume bullets.

Phase 4.5 fixes this. It introduces an intelligence layer between raw atom extraction and
final composition: a multi-stage system that scores, enriches, and translates career
evidence into technically credible, commercially relevant, seniority-signaling output —
while preserving factual accuracy and traceability to source evidence.

This phase also introduces a modular intelligence architecture that decouples pipeline
logic from any single LLM provider. Different pipeline stages can use different models,
different APIs, or even browser-automated web UIs — all behind a common provider interface.
This is essential because the best model for scoring may not be the best model for
enrichment, and cost/latency tradeoffs differ across stages.

The measure of success for this phase is not structural correctness (Phase 2 achieved
that) or speed (Phase 4 achieved that). It is whether the generated resume bullets and
cover letter read like they were written by a strong technical career coach who deeply
understands the target role — not like they were assembled by a template engine.

---

## Concurrent Development: GUI

A webapp designed and initially exported from Google AI Studio is being developed in
parallel with this phase. The GUI will consume the same SQLite database and FastAPI
endpoints as the CLI. This PRD ensures all Phase 4.5 data (enrichment results, quality
scores, adversarial review verdicts) is exposed via API endpoints that the GUI can read
and display.

The GUI is not part of this PRD's scope. But the API surface designed here must be
GUI-ready: all data that a reviewer would want to see (raw atom, enriched atom, score
breakdown, support flags, adversarial verdict) must be available via a single endpoint
per atom.

---

## The Problem This Phase Solves

### Problem 1: Raw atoms are evidence, not presentation

The atomizer extracts source-grounded claims: "Built reporting dashboard for sales team."
This is accurate. It is also flat, unimpressive, and indistinguishable from a junior
engineer's task log. A career coach would transform this into: "Built a unified sales
performance dashboard used in weekly leadership reviews, reducing manual reporting effort
and improving pipeline visibility for GTM decision-making." The fact that the enriched
version is stronger is not because it fabricated anything — it reframed the same evidence
through a commercial and seniority lens.

The current pipeline has no stage that performs this transformation. Atoms go from the
review queue directly to the composer, which has no instructions about writing quality.

### Problem 2: The composer prompt is nearly empty

`resume_composer_v1.md` contains a schema definition and a single instruction: "Return a
single JSON object matching the schema. No markdown fencing, no commentary." There are no
writing guidelines, no outcome-oriented phrasing rules, no seniority signal instructions,
no commercial framing guidance. The LLM is given maximum freedom and zero direction, which
produces generic, inconsistent output.

`cover_letter_composer_v1.md` is somewhat better — it has word limits and a few-shot
example — but still lacks the career coaching lens that transforms a competent cover
letter into a compelling one.

### Problem 3: The linter checks structure, not quality

The current linter (`pipeline/linter.py`) checks keyword coverage, quantification rate,
repetition, page length, bullet length, section completeness, and readability grade.
These are ATS survival metrics. They answer "will this pass an applicant tracking
system?" but not "would a hiring manager be impressed by this?"

A bullet like "Worked on backend systems using Python and PostgreSQL" passes every
structural lint check. It also communicates nothing about seniority, scope, impact, or
commercial value. The linter cannot catch this because it has no concept of bullet
quality beyond keyword presence.

### Problem 4: No separation between evidence, enrichment, and presentation

The pipeline currently collapses three distinct concerns into one:
1. What are the facts? (extraction — well handled by the atomizer)
2. How should those facts be framed? (enrichment — not handled at all)
3. How should they be presented for this specific role? (targeting — not handled)

When these are collapsed, the system either stays truthful but weak, or becomes polished
but unreliable. Separating them is the fundamental architectural insight of this phase.

### Problem 5: Single-provider lock-in

All LLM calls currently go through `claude -p` via `pipeline/llm.py`. There is no
ability to use a different model for different tasks, test a cheaper model for scoring
vs. a more capable model for enrichment, or route through a third-party API or web UI.

Different pipeline stages have different intelligence requirements:
- **Scoring** needs calibrated judgment but not creativity → cheaper, faster model
- **Enrichment** needs strong writing ability → most capable model
- **Adversarial review** needs critical analysis → benefits from a different model than
  the one that did the enrichment (diversity of perspective reduces blind spots)
- **Composition** needs role-aware writing → benefits from the same model family as
  enrichment for consistency

A modular provider layer lets each stage use the right tool for the job.

---

## Architectural Principle: Three-Layer Atom Separation

This phase introduces a strict three-layer data model for career claims. This is the
single most important design decision and is non-negotiable.

**Layer 1 — Raw atom** (immutable evidence, source-grounded)
- Created by the atomizer (Phase 1). Never modified after HITL acceptance.
- Stored in the `atoms` table with `review_status = 'accepted'`.
- Contains: `text_canonical`, `atom_type`, `evidence_refs`, `strength_score`.
- Represents: "What the source document actually says."

**Layer 2 — Enriched atom** (editable candidate framing, traceable)
- Created by the enrichment engine (this phase). Can be regenerated.
- Stored in a new `enriched_atoms` table, linked to the raw atom.
- Contains: enriched text, commercial framing, seniority framing, metric placeholders,
  multi-dimensional quality scores, support flags.
- Represents: "How a career coach would present this evidence."

**Layer 3 — Final bullet / narrative** (target-specific presentation)
- Created during composition. Ephemeral — regenerated per run.
- Stored in `run_outputs` as part of `resume_json` / `cover_letter_json`.
- Contains: the actual text that appears on the PDF.
- Represents: "How this evidence should appear for this specific role."

Enrichment NEVER overwrites raw atoms. Raw atoms are the audit trail. If enrichment
produces something questionable, the reviewer can always see what the source actually
said. This is what makes the system safe to iterate on.

---

## Architectural Principle: Modular Intelligence Layer

### The Problem

`pipeline/llm.py` currently wraps all LLM calls as `claude -p` subprocess invocations.
This is tightly coupled to one provider, one model, and one invocation pattern. Phase 4.5
introduces pipeline stages with different intelligence requirements, cost sensitivities,
and quality bars. A single-provider approach cannot serve all of them well.

### The Design: IntelligenceProvider Protocol

All LLM calls in Phase 4.5 (and retroactively, all future pipeline modules) go through
an `IntelligenceProvider` protocol. Each provider implements a common interface:

```python
from typing import Protocol

class IntelligenceProvider(Protocol):
    """Common interface for all LLM backends."""

    provider_name: str

    def invoke(
        self,
        prompt: str,
        *,
        output_schema: dict | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.0,
    ) -> str:
        """Send a prompt, return raw text response."""
        ...

    def health_check(self) -> bool:
        """Return True if the provider is available and responsive."""
        ...
```

### Three Concrete Adapters

**Adapter 1: `ClaudeSubprocessProvider`** (wraps existing `pipeline/llm.py`)
- Invokes `claude -p "<prompt>"` as a subprocess.
- Model selection via `--model` flag: `haiku`, `sonnet`, `opus`.
- Default for Phase 4.5: `haiku` (fast, cheap, sufficient for scoring and review).
- This is the existing invocation pattern — the adapter wraps it, not replaces it.
- Pros: Already works, no API keys needed, uses Claude Code's own authentication.
- Cons: Cold-start latency per call, limited to Anthropic models.

**Adapter 2: `HTTPAPIProvider`** (new — direct API calls via `httpx`)
- Sends prompts via synchronous `httpx.Client` to HTTP API endpoints.
- Configurable `base_url`, `api_key`, `model_id`, `headers`.
- First-class supported providers:
  - **OpenAI** (GPT-4o, GPT-4o-mini) — OpenAI Chat Completions format
  - **Anthropic** (Claude via Messages API) — Anthropic Messages format (different from
    OpenAI; the adapter handles the translation)
  - **GLM** (Zhipu AI, glm-4 etc.) — confirm OpenAI-compatible or needs custom format
- Any additional provider with an OpenAI-compatible chat completions endpoint works
  without code changes (just configure base_url + api_key + model_id).
- Authentication via environment variables: `CAREER_{PROVIDER}_API_KEY`,
  `CAREER_{PROVIDER}_BASE_URL`.
- Dependency: `httpx` (moved from dev to main dependencies in `pyproject.toml`).
- Pros: Fast (no subprocess overhead), supports multiple providers.
- Cons: Requires API keys, may have cost implications.

**API key setup (pre-implementation step):**
Before Beat 1 begins, the user must obtain and configure at least one HTTP API key.
Keys are stored in environment variables (never in code or committed files):
```bash
# Add to ~/.zshrc
export CAREER_OPENAI_API_KEY="sk-..."
export CAREER_OPENAI_BASE_URL="https://api.openai.com/v1"
export CAREER_ANTHROPIC_API_KEY="sk-ant-..."
export CAREER_ANTHROPIC_BASE_URL="https://api.anthropic.com"
export CAREER_GLM_API_KEY="..."
export CAREER_GLM_BASE_URL="https://open.bigmodel.cn/api/paas/v4"
```
Tests never read these — they use mock providers. Real API calls only during manual
prompt iteration and provider comparison benchmarks.

**Adapter 3: `BrowserAutomationProvider`** (new — web UI automation)
- Replicates the Cover Letter Studio pattern: inject prompt into a web UI (ChatGPT,
  Claude.ai, etc.) via Chrome extension DOM manipulation, wait for response, extract
  via MutationObserver + deterministic content detection.
- Architecture:
  1. Pipeline writes prompt to a staging file or sends via local HTTP to a bridge server.
  2. A Chrome extension content script (injected into the LLM web UI page) reads the
     prompt from the bridge, injects it into the chat textarea (handling ProseMirror
     contenteditable elements), and clicks submit.
  3. A MutationObserver watches for the assistant response. Once the response stabilises
     (no new mutations for 1–2 seconds), it extracts the text using provider-specific
     selectors and regex patterns.
  4. The extracted response is written back to the bridge (file or local HTTP).
  5. The pipeline reads the response and continues.
- Provider-specific selector sets for each web UI (ChatGPT, Claude.ai, etc.) are
  isolated in separate config files, following the Cover Letter Studio pattern of
  cascading selector fallbacks for DOM resilience.
- Pros: No API key needed (uses existing web UI session), free-tier access to models.
- Cons: Slowest option (browser round-trip), fragile (DOM changes break selectors),
  requires a running browser session, not suitable for CI or headless operation.

### Provider Configuration

Each pipeline stage is configured with a provider independently. Configuration lives in
`pipeline/config.py` (extending the existing `Settings` class) and can be overridden via
environment variables or CLI flags:

```python
# Default configuration (config.py)
INTELLIGENCE_PROVIDERS = {
    "scoring": {
        "provider": "claude_subprocess",
        "model": "haiku",
    },
    "enrichment": {
        "provider": "claude_subprocess",
        "model": "haiku",
    },
    "adversarial_review": {
        "provider": "claude_subprocess",
        "model": "haiku",
    },
    "composition": {
        "provider": "claude_subprocess",
        "model": "haiku",
    },
    "quality_gate": {
        "provider": "claude_subprocess",
        "model": "haiku",
    },
}

# Override via environment:
# CAREER_SCORING_PROVIDER=http_api
# CAREER_SCORING_MODEL=gpt-4o-mini
# CAREER_OPENAI_API_KEY=sk-...         (provider-level key, not stage-level)
# CAREER_OPENAI_BASE_URL=https://api.openai.com/v1

# Override via CLI:
# enrich-atoms --provider http_api --model glm-4
# generate-assets --composition-provider browser_automation
```

### Provider Registry

A `ProviderRegistry` singleton loads configured providers at startup and returns the
correct provider for each pipeline stage. Provider health is checked before use; if a
provider is unavailable, the registry logs a warning and falls back to the default
(`claude_subprocess` with haiku).

```python
class ProviderRegistry:
    def get_provider(self, stage: str) -> IntelligenceProvider:
        """Return the configured provider for a pipeline stage."""
        ...
    def list_providers(self) -> dict[str, str]:
        """Return {stage: provider_name} mapping for display."""
        ...
```

### Logging and Auditability

Every LLM invocation — regardless of provider — logs:
- Provider name and model used
- Prompt file path and version
- Raw response (to temp file, as currently done by `pipeline/llm.py`)
- Latency
- Token count (if available from provider)
- Stage name (scoring, enrichment, composition, etc.)

This audit trail is essential for debugging quality differences across providers and
for the regression harness to detect provider-driven regressions.

---

## Module P: Atom Scoring & Enrichment Engine

### The Core Idea

Before atoms can be composed into a resume, they need two things the current pipeline
does not provide: a quality assessment that goes beyond a single `strength_score`, and a
rewritten version that presents the evidence persuasively without fabricating anything.

Module P adds both. It runs as a batch pre-computation step — not inline during
generation. Enriched atoms are cached and reused across multiple applications. This means
the expensive LLM work happens once per atom (or once per atom + role type), and
composition becomes a fast assembly step.

### User Stories

**As a user, I want my atoms scored on multiple dimensions**, so I can see which atoms
are strong overall and which have specific weaknesses (e.g., "technically deep but no
commercial framing" or "great scope but missing metrics").

Scoring dimensions:
- **Technical depth** (0–5): Does the atom demonstrate real technical substance?
- **Commercial relevance** (0–5): Does the atom connect to business value?
- **Seniority signal** (0–5): Does the atom show ownership, scope, tradeoffs, influence?
- **Evidence quality** (0–5): Is the claim specific, measurable, and well-supported?
- **Clarity** (0–5): Is the phrasing clear, concise, and professional?

Each raw atom receives a score vector. The overall quality score is the weighted mean
(weights configurable). Gap labels are attached: "missing metric", "task-oriented",
"vague outcome", "weak commercial framing", "no seniority signal", etc.

**As a user, I want each atom enriched by a career-coach lens**, transforming raw
evidence into a stronger candidate statement without fabricating facts.

Enrichment transformations (applied consistently, not as a vague persona prompt):
- Task phrasing → outcome-oriented phrasing
- Technical work → commercial/business relevance translation
- Implicit seniority → explicit ownership/scope/influence signals
- Weak verbs → stronger action verbs
- Missing metrics → metric placeholder prompts ("Can we quantify time saved?")
- Generic delivery → specific, credible impact framing

**As a user, I want enrichment to be inspectable and auditable.** Every enriched atom
preserves:
- The original raw atom text (always accessible, never overwritten)
- What was directly source-supported vs. what was inferred framing
- What specific transformations were applied (verb strengthening, commercial framing, etc.)
- Whether any metrics are real (from source) or placeholder (suggested)
- Which provider and model produced the enrichment

**As a user, I want enrichment to run as a batch step**, so it does not add latency to
generation. After reviewing and accepting atoms, I run `enrich-atoms` once. The enriched
versions are cached and available for all future composition runs. Re-enrichment is
needed only when atoms are edited, new atoms are added, or I want to try a different
enrichment prompt version or provider.

**As a user, I want an adversarial review pass** that critiques enriched atoms before
they are used. A second LLM call (ideally from a different provider than the enricher,
for diversity of judgment) reviews the enriched output and flags:
- Unsupported claims (enrichment added something not in the raw evidence)
- Exaggerated scope or impact
- Invented metrics or numbers
- Claims that cannot be defended in an interview

Flagged atoms enter a secondary review queue. The user decides whether to accept the
enrichment, revert to raw, or manually edit.

**As a user, I want to try different providers for enrichment** and compare results
side by side. Running `enrich-atoms --provider http_api --model gpt-4o` produces a
second enrichment row for the same atom (keyed by `enrichment_version` which includes
provider + model). The user can compare and pick the best enrichment per atom.

### What Changes Architecturally

A new `enriched_atoms` table stores the enrichment output alongside the raw atom. The
enrichment engine is a new module (`pipeline/enricher.py`) that processes accepted atoms
in batch through the configured `IntelligenceProvider`.

The adversarial reviewer uses a separate prompt and (by default) a separate provider
configuration. It receives the raw atom + enriched atom and returns a pass/flag verdict.

The retriever is updated to prefer enriched atoms when available. If an atom has no
enrichment (e.g., just added, not yet enriched), the raw atom text is used as fallback.

The existing `text_variants` column on `atoms` is populated with a JSON object containing
enrichment IDs keyed by version/provider, replacing its current empty `'{}'` default.

### New CLI Commands

```
enrich-atoms                          # Batch-enrich all unenriched accepted atoms
enrich-atoms --force                  # Re-enrich all (e.g., after prompt version change)
enrich-atoms --atom_id <uuid>         # Enrich a single atom
enrich-atoms --dry-run                # Show what would be enriched without writing
enrich-atoms --provider <name>        # Override provider for this run
enrich-atoms --model <model_id>       # Override model for this run
enrich-atoms --review                 # Review adversarially-flagged enrichments
score-atoms                           # Score all accepted atoms
score-atoms --atom_id <uuid>          # Score single atom
score-atoms --provider <name>         # Override provider for scoring
```

### New Prompt Files

- `prompts/enricher_v1.md` — Career-coach enrichment prompt with:
  - Explicit transformation rules (task → outcome, technical → commercial, etc.)
  - Before/after examples per atom type and seniority level
  - Guardrails (no invented metrics, no unsupported claims, placeholders over fabrication)
  - Output schema: enriched text + transformation annotations + support flags

- `prompts/enrichment_reviewer_v1.md` — Adversarial review prompt with:
  - Raw atom + enriched atom as input
  - Pass/flag verdict with specific reason codes
  - Flag categories: unsupported_claim, exaggerated_scope, invented_metric,
    indefensible_in_interview, lost_factual_content

- `prompts/atom_scorer_v1.md` — Multi-dimensional scoring prompt with:
  - Five scoring dimensions (0–5 each) with calibration examples
  - Gap label assignment rules
  - Output schema: score vector + gap labels + brief rationale per dimension

### New Database Tables

**enriched_atoms**
- `enrichment_id` (uuid, primary key)
- `atom_id` (foreign key → atoms)
- `enriched_text` (text — the rewritten atom statement)
- `enrichment_version` (string — prompt version + provider + model hash)
- `provider_name` (string — which provider produced this)
- `model_id` (string — which model was used)
- `score_technical_depth` (float 0–5)
- `score_commercial_relevance` (float 0–5)
- `score_seniority_signal` (float 0–5)
- `score_evidence_quality` (float 0–5)
- `score_clarity` (float 0–5)
- `score_overall` (float 0–5, weighted mean)
- `gap_labels` (json array — e.g., ["missing_metric", "task_oriented"])
- `transformations_applied` (json array — e.g., ["verb_strengthening", "commercial_framing"])
- `support_flags` (json — what is source-supported vs inferred)
- `metric_placeholders` (json array — suggested metrics to quantify)
- `review_verdict` (enum: pending_review | passed | flagged | accepted | reverted)
- `review_reasons` (json — adversarial reviewer's flag reasons, if any)
- `reviewer_provider` (string — which provider did the adversarial review)
- `created_at`, `updated_at`

Unique constraint: `(atom_id, enrichment_version)` — one enrichment per atom per
version/provider combination. Re-enrichment creates a new row, not an update.

**atom_scores** — separated from enriched_atoms for independent scoring:
- `score_id` (uuid, primary key)
- `atom_id` (foreign key → atoms)
- `scorer_version` (string — prompt version + provider + model hash)
- `provider_name` (string)
- `model_id` (string)
- `technical_depth` (float 0–5)
- `commercial_relevance` (float 0–5)
- `seniority_signal` (float 0–5)
- `evidence_quality` (float 0–5)
- `clarity` (float 0–5)
- `overall` (float 0–5)
- `gap_labels` (json array)
- `rationale` (json — per-dimension brief reasoning)
- `created_at`

Unique constraint: `(atom_id, scorer_version)`.

---

## Module Q: Intelligent Composition

### The Core Idea

The current composer receives raw atoms and a schema, then does its best with no
guidance. Module Q replaces this with a composition system that consumes enriched atoms,
applies role-specific targeting, and follows explicit writing principles.

This is not a new pipeline stage — it is an upgrade to the existing Module E (Composer)
from Phase 2. The same CLI commands work. The same schema is produced. The difference is
that the composer now receives richer input (enriched atoms with quality scores) and
follows detailed writing instructions.

### User Stories

**As a user, I want resume bullets to be outcome-led, not task-led.** The composer should
use enriched atom text (which has already been reframed by the career coach lens) and
assemble it into concise, seniority-signaling bullets. Bullet construction should follow
the formula: Action + What changed + Why it mattered + Evidence.

**As a user, I want the same evidence framed differently for different roles.** A
platform engineering role should emphasise reliability, scalability, and architecture. A
product engineering role should emphasise customer outcomes and velocity. A leadership
role should emphasise alignment, tradeoffs, and team leverage. The composer prompt should
adapt emphasis based on the `role_archetype` and `seniority_level` from the JD analysis.

**As a user, I want the cover letter to be a coherent narrative**, not a prose paraphrase
of resume bullets. The cover letter should connect motivation, domain alignment, strongest
value themes, and differentiators into a flowing argument for candidacy. It consumes the
same enriched evidence but presents it in narrative form.

**As a user, I want composition to produce alternates** where strong options exist.
For high-scoring atoms that can be framed multiple ways, the composer should output
2–3 bullet variants. The user selects the best at the existing HITL Gate C, or the
system picks the highest-scoring variant in `--skip-hitl` mode.

### What Changes Architecturally

The composer (`pipeline/composer.py`) is updated to:
1. Load enriched atoms (with fallback to raw atoms if enrichment is unavailable)
2. Pass enriched text + quality scores + gap labels to the composition prompt
3. Apply role-targeting instructions based on `role_archetype` and `seniority_level`
4. Use the `IntelligenceProvider` for the `composition` stage (configurable)

Two new prompt files replace the current thin prompts:
- `prompts/resume_composer_v2.md` — comprehensive resume writing instructions
- `prompts/cover_letter_composer_v2.md` — narrative composition instructions

The v1 prompts are never modified or deleted (prompt registry rules).

### New Prompt Files

- `prompts/resume_composer_v2.md` — includes:
  - Career coaching writing principles (outcome-led, seniority-signaling, commercially framed)
  - Role-type-specific emphasis rules (platform vs. product vs. data vs. leadership)
  - Bullet construction formula with examples per seniority level
  - Before/after examples showing raw atom → enriched atom → final bullet transformation
  - Anti-patterns to avoid (task logs, tool dumps, vague verbs, generic claims)
  - Quality self-check instructions before returning output
  - Same output schema as v1 (backward compatible)

- `prompts/cover_letter_composer_v2.md` — includes:
  - Narrative structure guidance (motivation → fit → evidence → differentiator → close)
  - Theme selection rules (pick 2–3 strongest evidence themes, not all atoms)
  - Tone and register guidance by seniority level
  - Same output schema as v1 (backward compatible)

- `prompts/career_writing_principles_v1.md` — shared reference document included in
  both composer prompts via interpolation. Contains:
  - The bullet review checklist (business relevance, technical substance, seniority signal, evidence, clarity)
  - Transformation rules (task → outcome, technical → commercial, etc.)
  - Strong verb inventory
  - Anti-pattern catalog
  - Before/after examples library by role type
  - Scoring rubric definitions

This shared document ensures consistency across prompts and is the canonical reference
for what "good writing" means in this system.

---

## Module R: Deep Quality Gate

### The Core Idea

The current linter checks ATS survival metrics. Module R extends it to check writing
quality — the difference between "this will pass the ATS" and "this would impress a
hiring manager."

Module R does not replace Module F's structural linting. It adds a semantic quality
layer on top. Both run in sequence: structural lint first (fast, deterministic), then
quality lint (LLM-assisted, slower).

The quality gate benefits from using a different provider or model than the composer —
a model that did not write the content is often a better critic of it.

### User Stories

**As a user, I want the quality gate to catch weak bullets** that pass structural
checks. Specifically:
- Task-only bullets with no outcome ("Worked on backend systems")
- Vague verbs or generic language ("Helped improve performance")
- No commercial relevance where one is reasonably expected
- No seniority signal for senior-targeted roles
- Excessive tool/stack listing with no value framing
- Unsupported claims that cannot trace to source evidence
- Low specificity
- Repetitive bullet structures (all bullets start with "Led..." or "Built...")
- Poor target-role alignment

**As a user, I want per-bullet quality scores** using the same rubric as atom scoring:
technical depth, commercial relevance, seniority signal, evidence quality, clarity. Each
bullet receives a score vector. Bullets below the quality threshold are flagged with
revision instructions.

**As a user, I want the quality gate to be a real gate**, not just advisory. If more
than 30% of bullets score below the quality threshold (configurable), the composition
fails the quality gate and enters a revision loop — same pattern as the existing
structural lint repair loop but targeting writing quality, not schema conformance.

**As a user, I want the quality gate results surfaced at HITL Gate C** alongside the
existing lint scores. The display shows:
- Structural lint: PASS/FAIL (existing)
- Quality lint: PASS/FAIL (new)
- Per-bullet quality scores (new)
- Specific quality issues flagged with revision instructions (new)
- Overall quality score (new)
- Provider used for quality evaluation (new)

### What Changes Architecturally

A new module (`pipeline/quality_gate.py`) runs after the structural linter and before
HITL Gate C. It uses the `IntelligenceProvider` for the `quality_gate` stage.

The quality evaluator returns per-bullet scores and verdicts. If the quality gate fails,
a quality-focused repair prompt rewrites the flagged bullets — same single-pass repair
pattern as Module F.

The structural lint result and quality lint result are merged into a unified lint report
stored in `run_outputs.lint_report_json`. The existing lint report schema is extended
with quality fields.

### New Prompt Files

- `prompts/quality_evaluator_v1.md` — receives composed output + JD analysis + enriched
  atoms, returns per-bullet quality scores + verdicts + revision instructions
- `prompts/quality_repair_v1.md` — receives flagged bullets + revision instructions,
  returns improved versions

### Lint Report Schema Extension

The existing lint report schema gains:
```json
{
  "quality_pass": true | false,
  "quality_provider": "string (provider + model used)",
  "quality_scores": {
    "overall": 0.0,
    "bullet_scores": [
      {
        "location": "experience[0].bullets[0]",
        "technical_depth": 0.0,
        "commercial_relevance": 0.0,
        "seniority_signal": 0.0,
        "evidence_quality": 0.0,
        "clarity": 0.0,
        "overall": 0.0,
        "issues": ["string"],
        "revision_instruction": "string (if below threshold)"
      }
    ]
  },
  "quality_failures": ["string"],
  "quality_warnings": ["string"]
}
```

---

## Module S: Intelligence Provider Framework

### The Core Idea

This module provides the infrastructure that Modules P, Q, and R use to invoke LLMs.
It is built first and tested independently before any intelligence pipeline stage.

### Components

**`pipeline/intelligence/protocol.py`** — the `IntelligenceProvider` Protocol class.

**`pipeline/intelligence/claude_subprocess.py`** — adapter wrapping `pipeline/llm.py`.
Supports model selection via `--model haiku|sonnet|opus` flag on `claude -p`.

**`pipeline/intelligence/http_api.py`** — adapter for OpenAI-compatible HTTP APIs.
Configurable `base_url`, `api_key`, `model_id`. Supports streaming (for progress
indicators in the GUI) and non-streaming modes. Handles rate limiting with exponential
backoff. Validates responses against expected output schema.

**`pipeline/intelligence/browser_automation.py`** — adapter for web UI automation.
Uses a local bridge server pattern:
1. Pipeline writes prompt + request ID to a staging directory (or local HTTP endpoint).
2. A companion Chrome extension (separate from the JD capture extension) reads pending
   prompts, injects them into the configured LLM web UI, and writes responses back.
3. Pipeline polls for the response with a configurable timeout.

The browser automation adapter requires:
- A running browser session (managed via `mcp-run`)
- The companion extension loaded with provider-specific selector configs
- Provider selector configs stored in `/extension/intelligence-selectors/`:
  - `chatgpt.json` — selectors for chatgpt.com (textarea, send button, assistant response)
  - `claude.json` — selectors for claude.ai
  - `glm.json` — selectors for chatglm.cn or similar

Each selector config follows the Cover Letter Studio pattern: cascading fallback
selectors for DOM resilience, ProseMirror contenteditable handling, MutationObserver
configuration for response detection.

**`pipeline/intelligence/registry.py`** — the `ProviderRegistry` that loads config,
instantiates providers, and routes stage requests.

**`pipeline/intelligence/config.py`** — stage-to-provider mapping, loaded from
environment variables with defaults in `pipeline/config.py:Settings`.

### New CLI Commands

```
intelligence-status                   # Show configured provider per stage + health check
intelligence-test --stage <name>      # Send a test prompt through the configured provider
```

---

## New CLI Commands (Complete Summary)

```bash
# Module S — Intelligence Framework
intelligence-status                   # Provider configuration and health
intelligence-test --stage <name>      # Test prompt through configured provider

# Module P — Scoring & Enrichment
enrich-atoms                          # Batch-enrich all unenriched accepted atoms
enrich-atoms --force                  # Re-enrich all
enrich-atoms --atom_id <uuid>         # Enrich single atom
enrich-atoms --dry-run                # Preview without writing
enrich-atoms --provider <name>        # Override provider
enrich-atoms --model <model_id>       # Override model
enrich-atoms --review                 # Review flagged enrichments
score-atoms                           # Score all accepted atoms
score-atoms --atom_id <uuid>          # Score single atom

# Module Q — no new commands (upgrades existing generate-assets)
# Module R — no new commands (extends existing lint within generate-assets)
```

---

## FastAPI Server — Phase 4.5 Additions

All endpoints GUI-ready (return complete data for frontend rendering):

- `GET /atoms/{atom_id}/enrichment` — enriched atom + scores + review status + raw atom
- `GET /atoms/{atom_id}/scores` — multi-dimensional score vector
- `GET /atoms/enrichment/status` — summary: N enriched, N pending, N flagged, by provider
- `POST /atoms/enrich` — trigger batch enrichment (async, returns task_id)
- `POST /atoms/score` — trigger batch scoring (async, returns task_id)
- `GET /intelligence/status` — provider configuration per stage + health
- `GET /intelligence/providers` — list available providers with capabilities

---

## Automated Testing Requirements

All Phase 1–4 testing conventions apply.

**pytest (unit):**
- Provider protocol: each adapter (`ClaudeSubprocessProvider`, `HTTPAPIProvider`,
  `BrowserAutomationProvider`) implements the `IntelligenceProvider` protocol correctly.
- Provider registry: correct provider returned per stage, fallback to default on failure.
- Enricher: given a raw atom, enriched output preserves source facts while improving
  framing. Test via fixture input/output pairs.
- Enricher guardrails: atom with no metrics → enriched output has no invented numbers,
  has metric placeholders instead.
- Scorer: fixture atoms of varying quality → scores are ordered correctly.
- Quality gate: fixture resume with weak bullets → evaluator flags correct issues.
- Quality repair: flagged bullets + instructions → repaired output scores higher.
- Adversarial reviewer: enrichment with unsupported claim → flagged correctly.
- All tests use the test shim pattern (mock provider returning fixture responses).

**Playwright (e2e):**
- `GET /atoms/{atom_id}/enrichment` returns valid enrichment record.
- `GET /atoms/enrichment/status` returns correct counts.
- `GET /intelligence/status` returns provider config.
- Quality lint fields appear in lint report responses.

**Regression harness extension:**
- Golden set fixtures updated with enriched atoms.
- Regression runner compares quality scores across prompt versions AND providers.
- Quality score regression (drop > 0.5 points on any dimension) triggers a warning.
- Provider-comparison mode: run the same enrichment through two providers and surface
  differences in scoring and enrichment quality.

---

## Acceptance Criteria — Phase 4.5

- Given accepted atoms, `enrich-atoms` produces enriched versions scoring ≥ 3.5/5
  overall quality (mean across atoms). Manual review confirms factual fidelity.
- Adversarial reviewer correctly flags unsupported claims in ≥ 80% of test cases.
- `generate-assets` with v2 prompts produces bullets scoring ≥ 4.0/5 quality (mean),
  vs. v1 baseline of ~2.5/5.
- Quality gate catches ≥ 80% of deliberately weak bullets in fixture tests.
- No raw atom is ever modified by enrichment. All enrichments stored separately.
- At least two providers are functional and tested (claude_subprocess + one of http_api
  or browser_automation).
- Provider can be switched per stage via environment variable without code changes.
- All enrichment and quality data accessible via API endpoints (GUI-ready).
- Regression harness tracks quality scores alongside structural metrics.
- All existing Phase 1–4 tests continue to pass. V1 prompts remain available.
- Full pipeline (`generate-assets`) completes within 5 minutes including quality gate.

---

## Latency Budget

| Step | Approach | Expected time |
|------|----------|---------------|
| Atom scoring | Batch pre-computation | N/A during generation |
| Atom enrichment | Batch pre-computation | N/A during generation |
| Enriched atom retrieval | DB query | <1s |
| Composition (v2 prompts) | Two LLM calls (parallel) | ~30–60s |
| Quality gate | One LLM call | ~15–30s |
| Quality repair (if needed) | One LLM call | ~15–30s |
| Structural lint + render | Deterministic | ~5s |
| **Total generation** | | **~60–120s** |

Batch enrichment (one-time, outside generation):
- ~50 atoms × 3 calls (score + enrich + review) = ~150 calls
- `claude -p` haiku: ~3s/call → ~8 minutes
- HTTP API (GPT-4o-mini): ~1s/call → ~3 minutes
- Browser automation: ~15s/call → ~40 minutes (not recommended for batch)
- Cached after first run. Incremental for new/edited atoms only.

---

## Implementation Sequence

### Beat 0: Intelligence Provider Framework (Module S)
Focus: Build the adapter layer first. Everything else depends on it.

1. Create `pipeline/intelligence/` package with protocol, registry, config
2. Implement `ClaudeSubprocessProvider` (wrapping existing `llm.py`)
3. Implement `HTTPAPIProvider` with OpenAI-compatible client
4. Stub `BrowserAutomationProvider` (bridge server + extension scaffold)
5. Wire `intelligence-status` and `intelligence-test` CLI commands
6. Unit tests for protocol conformance, registry routing, fallback behavior

### Beat 1: Intelligence Development (Module P)
Focus: Get the prompts right. Prompt engineering, evaluation, iteration.

7. Write `prompts/atom_scorer_v1.md` with calibration examples
8. Write `prompts/enricher_v1.md` with transformation rules and examples
9. Write `prompts/enrichment_reviewer_v1.md` with flag categories
10. Write `prompts/career_writing_principles_v1.md` (shared reference)
11. Create `enriched_atoms` and `atom_scores` tables via migration
12. Implement `pipeline/enricher.py` and `pipeline/atom_scorer.py`
13. Wire CLI commands: `enrich-atoms`, `score-atoms`
14. Test with real atoms — iterate prompts until quality ≥ 3.5/5
15. Run adversarial review — iterate until false positive rate < 20%

### Beat 2: Pipeline Integration (Modules Q + R)
Focus: Wire proven intelligence into the generation pipeline.

16. Write `prompts/resume_composer_v2.md` and `prompts/cover_letter_composer_v2.md`
17. Write `prompts/quality_evaluator_v1.md` and `prompts/quality_repair_v1.md`
18. Update `pipeline/composer.py` to load enriched atoms with raw fallback
19. Implement `pipeline/quality_gate.py`
20. Wire quality gate into `pipeline/generate.py` after structural lint
21. Extend lint report schema with quality fields
22. Update HITL Gate C display to show quality scores
23. Add API endpoints for GUI consumption
24. Extend regression harness with quality metrics
25. Full pipeline test with v2 prompts — verify quality improvement

### Beat 3: Browser Automation Provider (optional, after API providers are solid)
Focus: Implement the web UI automation path for free-tier model access.

26. Build local bridge server for prompt/response staging
27. Build companion Chrome extension with provider-specific selectors
28. Implement `BrowserAutomationProvider` polling and extraction
29. Test against ChatGPT web UI, then Claude.ai
30. Document selector maintenance process for DOM changes

---

## Design Decision: Structured Atoms vs. RAG / Vector Database

### Context

Phase 3 (Module G) already added an embedding index and hybrid retrieval
(`pipeline/hybrid_retriever.py`). The current retriever combines keyword matching
(Phase 2) with semantic similarity via local embeddings (Phase 3). The question is
whether Phase 4.5's enrichment layer should shift storage from structured SQLite rows
to a RAG pattern over a vector database (Chroma, Qdrant, Pinecone, etc.).

### Decision: Keep Structured Atoms, Extend Embeddings

The primary store for atoms and enrichments remains relational (SQLite). Vector
embeddings are used as a retrieval signal, not as the storage layer.

### Rationale

**What a pure vector DB approach would lose:**

- **Determinism**: Same inputs must produce same outputs (hard project constraint from
  Phase 1). Vector similarity search with floating-point embeddings introduces
  non-determinism unless explicitly pinned — fragile at scale.
- **Auditability**: The traceability chain (raw atom → source segment → artifact →
  character offsets → verbatim quote) is relational. A vector DB stores embeddings and
  metadata, but the multi-table joins that enforce "no hallucination" guarantees need
  relational integrity.
- **HITL review**: Accept/reject/edit workflows require addressable, mutable records
  with structured fields (review_status, text_canonical, support_flags). Vector DBs
  are optimised for similarity search, not row-level CRUD with complex state machines.
- **Quality scoring**: Per-atom and per-bullet quality scores are structured data
  (five dimensions, gap labels, revision instructions). These are consumed by the
  linter, quality gate, regression harness, and GUI — all of which expect relational
  queries, not vector lookups.
- **Three-layer separation**: Raw atom, enriched atom, and final bullet must be distinct
  addressable records with foreign key relationships. This is the core architectural
  principle of Phase 4.5 and requires relational storage.

**What embeddings add (and already exist):**

- Semantic retrieval: "find atoms relevant to this JD requirement" without exact keyword
  overlap. Already implemented in `pipeline/hybrid_retriever.py`.
- Multi-variant ranking: enriched atoms get embeddings too, so the retriever can rank
  enrichment variants by semantic similarity to the target JD.
- Stale detection: when an atom's `text_canonical` changes, its embedding is flagged
  stale and rebuilt. Extend this to enriched atoms.

**What Phase 4.5 adds to the embedding layer:**

- The `build-embeddings` command (Module G) is extended to generate embeddings for
  enriched atoms in addition to raw atoms. The retriever prefers enriched-atom
  embeddings when available.
- The hybrid retriever's scoring function gains a quality score term: atoms with higher
  enrichment quality scores are boosted in retrieval ranking, combining semantic
  relevance with writing quality.
- No new vector DB infrastructure is needed. The existing local embedding index
  (Module G) is reused.

**When a vector DB would make sense (future consideration):**

- If atom count grows to 1,000+ and retrieval latency becomes a bottleneck
- If the system supports multiple users with separate atom databases
- If semantic search across enrichment variants becomes the primary access pattern
  (rather than relational queries for review, scoring, and audit)

None of these conditions apply in Phase 4.5. The current SQLite + local embedding
hybrid is sufficient and preserves all required guarantees.

---

## Out of Scope for Phase 4.5

- Playwright form-filling or ATS submission (Phase 5).
- The GUI itself (built concurrently, consumes Phase 4.5 API endpoints).
- Multi-language support (English only; Dutch JD handling deferred).
- Real-time enrichment during composition (batch pre-computation only).
- Template redesign (same HTML/CSS templates from Phase 2).
- Automated prompt optimisation (manual prompt iteration in this phase).
- Model fine-tuning or training.
- Embedding-based model evaluation or selection.
