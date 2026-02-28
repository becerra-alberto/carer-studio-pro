# Phase 4.5 — Deferred Scope

Items excluded from the initial Phase 4.5 Ralph run. These are valid PRD requirements
to be implemented in a follow-up pass.

## Deferred: HTTPAPIProvider (Module S, Adapter 2)

**PRD section:** Module S — Architectural Principle: Modular Intelligence Layer — Adapter 2

**What:** Direct HTTP API adapter using `httpx` to call OpenAI, Anthropic, GLM, and any
OpenAI-compatible endpoint. Configurable `base_url`, `api_key`, `model_id`, `headers`.
Handles rate limiting with exponential backoff.

**Why deferred:** Requires API key setup and cost decisions. `ClaudeSubprocessProvider`
(Adapter 1) covers all Phase 4.5 functionality. HTTP API can be added later without
architectural changes — the `IntelligenceProvider` protocol and `ProviderRegistry` are
designed for this.

**To resume:**
- Set env vars: `CAREER_OPENAI_API_KEY`, `CAREER_ANTHROPIC_API_KEY`, etc.
- Implement `pipeline/intelligence/http_api.py`
- Add provider config entries in `pipeline/intelligence/config.py`
- Register in `ProviderRegistry`
- `httpx` is already a main dependency (moved during prep)

## Deferred: BrowserAutomationProvider (Module S, Adapter 3 / Beat 3)

**PRD section:** Module S — Adapter 3; Implementation Sequence — Beat 3

**What:** Web UI automation adapter. Injects prompts into ChatGPT/Claude.ai/etc. via a
companion Chrome extension, extracts responses via MutationObserver. Includes a local
bridge server, provider-specific selector configs, and ProseMirror contenteditable
handling.

**Why deferred:** Slowest path (~15s/call), fragile (DOM changes break selectors),
requires building a companion extension + bridge server + per-site selector configs.
The PRD itself marks Beat 3 as "optional, after API providers are solid."

**To resume:**
- Build local bridge server for prompt/response staging
- Build companion Chrome extension with provider-specific selectors
- Implement `pipeline/intelligence/browser_automation.py`
- Create selector configs in `/extension/intelligence-selectors/`
- Test against ChatGPT web UI, then Claude.ai
- Document selector maintenance process

## Deferred: Provider comparison benchmarks

**PRD section:** Module P user stories — "try different providers for enrichment"

**What:** Running `enrich-atoms --provider http_api --model gpt-4o` to produce a second
enrichment row for the same atom (keyed by `enrichment_version`), then comparing results
side by side.

**Why deferred:** Depends on HTTPAPIProvider being functional. The data model and unique
constraint `(atom_id, enrichment_version)` should still be implemented — only the
cross-provider comparison workflow is deferred.

**To resume:** Requires HTTPAPIProvider first. Then add comparison CLI/API.
