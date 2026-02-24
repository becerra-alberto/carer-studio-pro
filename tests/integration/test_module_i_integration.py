"""Integration tests for Module I: cross-story interaction verification.

Tests exercise combined behavior across Stories 14.1--14.5:
  - Cache + async: async analysis caches result, subsequent sync call hits cache.
  - Warm index + parallel: warm index reused across parallel composition runs.
  - HITL UX + parallel: Enter-to-confirm at Gate B triggers parallel composition.
  - Full pipeline with all optimizations: caching, warm index, parallel composition,
    streamlined HITL — verifying timing breakdown keys and output correctness.

All integration tests require multiple Module I features to be implemented.
They are marked @pytest.mark.skip until Stories 14.1--14.5 are complete.
"""

from __future__ import annotations

import pytest


@pytest.mark.skip(
    reason="Requires Stories 14.1 + 14.3: parallel composition identical to sequential"
)
def test_parallel_vs_sequential_identical(module_i_seeded_db, tmp_path):
    """AC1: run_generation_pipeline with parallel composition produces identical
    output to sequential fallback (via mocked ThreadPoolExecutor failure).

    Run pipeline twice: once with parallel (default), once with forced sequential
    fallback. Compare resume_dict and cl_dict byte-for-byte.
    """


@pytest.mark.skip(reason="Requires Story 14.3: content-hash cache round trip")
def test_cache_round_trip(temp_db):
    """AC2: Call invoke() with mocked LLM, verify cache write.
    Call again with same inputs, verify cache hit (no LLM call). Compare outputs.
    """


@pytest.mark.skip(
    reason="Requires Stories 14.2 + 14.3: async worker caches analysis result"
)
def test_async_worker_caches_result(temp_db):
    """Run the async analysis worker. Verify the analysis result is cached.
    Call invoke() again with the same inputs and verify cache hit.
    """


@pytest.mark.skip(
    reason="Requires Story 14.4: warm index across multiple retrievals"
)
def test_warm_index_across_retrievals(module_i_seeded_db, mock_sentence_transformer):
    """AC4: Call expand_candidates() twice — model loaded once. Modify embeddings.
    Call again — model reloaded (staleness detected).
    """


@pytest.mark.skip(
    reason="Requires Stories 14.1--14.5: full pipeline with all Module I optimizations"
)
def test_full_pipeline_with_all_optimizations(module_i_seeded_db, tmp_path):
    """AC6: Seed complete DB. Run run_generation_pipeline(skip_hitl=True) with mocked
    LLM. Verify success, all timing keys present (including composition_parallel_ms),
    delivery dir populated with resume.pdf and cover_letter.pdf.

    Expected timing keys: retrieval_ms, composition_parallel_ms,
    composition_resume_ms, composition_cover_letter_ms, lint_ms, render_ms,
    delivery_ms, total_ms.
    """
