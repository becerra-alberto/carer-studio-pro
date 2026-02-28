---
id: "9.2"
epic: 9
title: "Composer Provider Framework"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: medium
depends_on: []
---

# Story 9.2 — Composer Provider Framework

## User Story
As a pipeline developer, I want the composer to route LLM calls through the intelligence provider framework so that the composition model can be configured via `CAREER_COMPOSITION_PROVIDER` and `CAREER_COMPOSITION_MODEL` environment variables, matching every other pipeline stage.

## Technical Context

The composer (`pipeline/composer.py`) is the only pipeline stage that still uses the legacy `llm.invoke()` path. Every other stage (scoring, enrichment, adversarial review, quality gate) routes through the provider registry. This story replaces the direct `invoke()` calls with provider framework routing.

### Current Pattern (to be replaced)

```python
from .llm import invoke, load_prompt

raw_result = invoke(
    prompt_file,
    invoke_vars,
    claude_cli=claude_cli,
    json_schema=ResumeJSON.model_json_schema(),
)
```

### New Pattern

```python
from .intelligence.registry import get_registry
from .intelligence.protocol import IntelligenceStage
from .llm import interpolate, load_prompt

provider = get_registry().get_provider(IntelligenceStage.COMPOSITION)
template_text, _, prompt_hash = load_prompt(prompt_file)
prompt = interpolate(template_text, invoke_vars)
raw_response = provider.invoke(prompt, output_schema=ResumeJSON.model_json_schema())
raw_result = json.loads(raw_response)  # provider returns raw string; caller parses
```

### Changes to `compose_resume()` and `compose_cover_letter()`

1. **Remove `claude_cli` parameter** from both function signatures. The `claude_cli` parameter was a testing backdoor for controlling the `claude -p` binary path. With the provider framework, test isolation is achieved by setting `CAREER_TEST_MODE=1` (routes to `MockIntelligenceProvider`) or by injecting a mock provider into the registry.

2. **Add optional `provider` parameter** to both functions for direct injection in tests:
   ```python
   def compose_resume(
       analysis: dict[str, Any],
       atoms: list[dict[str, Any]],
       *,
       conn: sqlite3.Connection | None = None,
       distinct_role_count: int = 1,
       provider: IntelligenceProvider | None = None,
   ) -> ResumeJSON:
   ```
   When `provider` is None, resolve from registry via `get_registry().get_provider(IntelligenceStage.COMPOSITION)`.

3. **JSON parsing:** The provider returns a raw string. The composer must parse it to a dict (handling markdown code fences) before passing to Pydantic validation. This replaces the `invoke()` function's built-in JSON parsing.

### Changes to `repair_composition()`

Same pattern: replace `invoke()` call with provider routing. The repair prompt is also a composition-stage call, so it uses the same provider.

### Dead Code Removal

Remove `_load_enrichments()` (lines 355-388) and `_build_enriched_atoms_json()` (lines 391-413) from `pipeline/composer.py`. These functions are defined but never called — `_build_enriched_atoms_payload()` (lines 285-352) is the function actually used by `compose_resume()` and `compose_cover_letter()`. The dead helpers were an earlier implementation that was superseded.

### Callers to Update

`pipeline/generate.py` passes `claude_cli=claude_cli` to `compose_resume()` and `compose_cover_letter()`. These call sites must be updated to remove the `claude_cli` kwarg. The `claude_cli` parameter on `run_generation_pipeline()` itself can be deprecated (it is no longer forwarded to any callee after this change and the quality gate's prior migration to provider framework).

## Acceptance Criteria

### AC1: Composer uses provider framework
- **Given** `CAREER_COMPOSITION_PROVIDER=claude_subprocess` and `CAREER_COMPOSITION_MODEL=sonnet`
- **When** `compose_resume()` is called
- **Then** the LLM invocation goes through `get_registry().get_provider(IntelligenceStage.COMPOSITION)` with model `"sonnet"`

### AC2: compose_resume signature updated
- **Given** the updated `compose_resume()` function
- **When** inspecting its signature
- **Then** `claude_cli` parameter is absent and an optional `provider: IntelligenceProvider | None = None` parameter is present

### AC3: compose_cover_letter signature updated
- **Given** the updated `compose_cover_letter()` function
- **When** inspecting its signature
- **Then** `claude_cli` parameter is absent and an optional `provider: IntelligenceProvider | None = None` parameter is present

### AC4: repair_composition uses provider framework
- **Given** a composition validation failure triggers repair
- **When** `repair_composition()` is called
- **Then** the repair LLM invocation routes through the composition provider, not `llm.invoke()`

### AC5: Dead helpers removed
- **Given** the updated `pipeline/composer.py`
- **When** searching for `_load_enrichments` or `_build_enriched_atoms_json`
- **Then** neither function exists in the file

### AC6: CAREER_COMPOSITION_MODEL controls model
- **Given** `CAREER_COMPOSITION_MODEL=opus` is set
- **When** `compose_resume()` is called
- **Then** the provider's model is `"opus"` (verified via mock provider's recorded invocations)

### AC7: generate.py caller updated
- **Given** the updated `pipeline/generate.py`
- **When** searching for `claude_cli=claude_cli` in composition calls
- **Then** no such references exist in the composition stage code

## Test Definition

### Unit Tests
- `test_compose_resume_uses_provider` — Mock the provider registry, call `compose_resume()`, verify `provider.invoke()` was called (not `llm.invoke()`)
- `test_compose_cover_letter_uses_provider` — Same as above for cover letter path
- `test_compose_resume_provider_injection` — Pass `provider=mock_provider` directly, verify it is used instead of registry lookup
- `test_repair_composition_uses_provider` — Trigger repair path, verify repair LLM call goes through provider framework
- `test_composition_model_env_var` — Set `CAREER_COMPOSITION_MODEL=sonnet`, verify provider resolved with that model
- `test_dead_helpers_removed` — Assert `_load_enrichments` and `_build_enriched_atoms_json` are not in `dir(composer)` or not callable
- `test_compose_resume_no_claude_cli_param` — Verify `claude_cli` is not in `compose_resume.__code__.co_varnames`
- `test_json_parsing_handles_code_fences` — Provider returns JSON wrapped in markdown code fences, verify composer extracts and parses correctly

### Integration/E2E Tests
- Covered by Story 9.5 (auto-orchestration E2E tests)

## Files to Create/Modify
- `pipeline/composer.py` — Replace `invoke()` calls with provider routing; remove `claude_cli` parameter; remove dead helpers `_load_enrichments()` and `_build_enriched_atoms_json()`; add optional `provider` parameter (modify)
- `pipeline/generate.py` — Remove `claude_cli` kwarg from `compose_resume()` and `compose_cover_letter()` calls in composition stage (modify)
- `tests/unit/test_composer_provider.py` — Unit tests for provider framework routing, model env var, dead code removal, signature changes (create)
