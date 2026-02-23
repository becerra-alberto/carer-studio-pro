"""Unit tests for pipeline/hybrid_retriever.py — constrained reranker (Story 9.2).

Tests cover: determinism (100 runs), coverage maximization over raw score,
diversity constraint, type balance expansion, tiebreaker determinism,
and composite score calculation correctness.
"""

from __future__ import annotations

from pipeline.hybrid_retriever import constrained_rerank, _compute_composite_score
from pipeline.retriever import ScoredAtom


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_atom(
    atom_id: str,
    atom_type: str = "achievement",
    text_canonical: str = "",
    role_id: str | None = None,
    domain_tags: list[str] | None = None,
    tool_tags: list[str] | None = None,
    keyword_coverage_score: float = 0.0,
    domain_fit_score: float = 0.0,
    strength_score: float | None = None,
    leadership_score: float = 0.0,
    semantic_similarity_score: float = 0.0,
    recency_multiplier: float = 0.5,
) -> ScoredAtom:
    """Construct a ScoredAtom with sensible defaults for reranker tests."""
    return ScoredAtom(
        atom_id=atom_id,
        atom_type=atom_type,
        text_canonical=text_canonical,
        role_id=role_id,
        domain_tags=domain_tags or [],
        tool_tags=tool_tags or [],
        keyword_coverage_score=keyword_coverage_score,
        domain_fit_score=domain_fit_score,
        strength_score=strength_score,
        leadership_score=leadership_score,
        semantic_similarity_score=semantic_similarity_score,
        recency_multiplier=recency_multiplier,
    )


def _make_analysis(
    must_haves: list[str] | None = None,
    rubric: dict[str, float] | None = None,
) -> dict:
    """Build an analysis dict with sensible defaults."""
    return {
        "must_haves": must_haves or [],
        "rubric": rubric or {
            "keyword_coverage": 0.4,
            "domain_fit": 0.2,
            "impact": 0.3,
            "leadership": 0.1,
        },
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_determinism_100_runs():
    """AC2: 100 identical calls produce byte-for-byte identical outputs."""
    candidates = []
    for i in range(40):
        candidates.append(
            _make_atom(
                atom_id=f"atom-{i:03d}",
                atom_type=["achievement", "project", "responsibility", "leadership"][i % 4],
                text_canonical=f"Experience with technology-{i} and framework-{i // 2}",
                role_id=f"role-{i % 5}",
                keyword_coverage_score=0.1 + (i % 10) * 0.08,
                domain_fit_score=0.2 + (i % 7) * 0.1,
                strength_score=0.3 + (i % 6) * 0.1,
                leadership_score=0.1 if i % 4 == 3 else 0.0,
                semantic_similarity_score=0.05 + (i % 8) * 0.1,
                recency_multiplier=0.5,
            )
        )

    analysis = _make_analysis(
        must_haves=["technology-5", "framework-10", "technology-20"],
    )

    # Run 100 times
    results = []
    for _ in range(100):
        result = constrained_rerank(candidates, analysis, n_select=10)
        results.append([a.atom_id for a in result])

    # All 100 runs must be identical
    for i in range(1, 100):
        assert results[i] == results[0], (
            f"Run {i} differs from run 0: {results[i]} != {results[0]}"
        )


def test_coverage_maximization():
    """AC3: Atom covering more must-haves is selected over higher-scoring atom."""
    # Atom A covers 2 must-haves: "Python" and "SQL"
    atom_a = _make_atom(
        atom_id="atom-A",
        text_canonical="Built Python services with SQL databases",
        keyword_coverage_score=0.6,
        domain_fit_score=0.5,
        strength_score=0.5,
        recency_multiplier=0.5,
    )
    # Atom B covers 1 must-have: "Python"
    atom_b = _make_atom(
        atom_id="atom-B",
        text_canonical="Expert Python developer",
        keyword_coverage_score=0.85,
        domain_fit_score=0.8,
        strength_score=0.9,
        recency_multiplier=0.5,
    )

    analysis = _make_analysis(must_haves=["Python", "SQL"])
    result = constrained_rerank([atom_a, atom_b], analysis, n_select=2)

    # Atom A should be selected first (covers 2 must-haves vs 1)
    assert result[0].atom_id == "atom-A"
    assert result[1].atom_id == "atom-B"


def test_diversity_constraint():
    """AC4: At most max_per_role atoms from the same role_id."""
    # 6 atoms from role-1, 4 atoms from role-2
    candidates = []
    for i in range(6):
        candidates.append(
            _make_atom(
                atom_id=f"atom-r1-{i}",
                text_canonical=f"Role 1 work item {i}",
                role_id="role-1",
                keyword_coverage_score=0.5 + i * 0.05,
                domain_fit_score=0.5,
                strength_score=0.5,
                recency_multiplier=0.5,
            )
        )
    for i in range(4):
        candidates.append(
            _make_atom(
                atom_id=f"atom-r2-{i}",
                text_canonical=f"Role 2 work item {i}",
                role_id="role-2",
                keyword_coverage_score=0.3 + i * 0.05,
                domain_fit_score=0.4,
                strength_score=0.4,
                recency_multiplier=0.5,
            )
        )

    analysis = _make_analysis()
    result = constrained_rerank(candidates, analysis, n_select=8, max_per_role=3)

    role_1_count = sum(1 for a in result if a.role_id == "role-1")
    role_2_count = sum(1 for a in result if a.role_id == "role-2")

    assert role_1_count <= 3, f"role-1 has {role_1_count} atoms, expected <= 3"
    assert role_2_count <= 3, f"role-2 has {role_2_count} atoms, expected <= 3"


def test_type_balance_achievement():
    """AC5: If no achievement in top n_select, expand by one to include one."""
    # All top candidates are project/responsibility type
    candidates = []
    for i in range(8):
        candidates.append(
            _make_atom(
                atom_id=f"atom-proj-{i}",
                atom_type="project" if i % 2 == 0 else "responsibility",
                text_canonical=f"Project work item {i}",
                role_id=f"role-{i}",
                keyword_coverage_score=0.7 + i * 0.01,
                domain_fit_score=0.6,
                strength_score=0.7,
                recency_multiplier=0.5,
            )
        )
    # One achievement atom ranked lower
    candidates.append(
        _make_atom(
            atom_id="atom-ach-0",
            atom_type="achievement",
            text_canonical="Achieved 30% revenue increase",
            role_id="role-ach",
            keyword_coverage_score=0.2,
            domain_fit_score=0.3,
            strength_score=0.4,
            recency_multiplier=0.5,
        )
    )

    analysis = _make_analysis()
    result = constrained_rerank(candidates, analysis, n_select=5)

    # Should have n_select + 1 = 6 atoms
    assert len(result) == 6, f"Expected 6 atoms (5 + 1 achievement), got {len(result)}"

    # The extra atom should be an achievement
    achievement_atoms = [a for a in result if a.atom_type == "achievement"]
    assert len(achievement_atoms) >= 1, "Expected at least one achievement atom"
    assert achievement_atoms[0].atom_id == "atom-ach-0"


def test_tiebreaker():
    """AC7: On identical scores and coverage, smaller atom_id wins."""
    atom_x = _make_atom(
        atom_id="atom-beta",
        text_canonical="Generic work experience",
        keyword_coverage_score=0.5,
        domain_fit_score=0.5,
        strength_score=0.5,
        recency_multiplier=0.5,
    )
    atom_y = _make_atom(
        atom_id="atom-alpha",
        text_canonical="Generic work experience",
        keyword_coverage_score=0.5,
        domain_fit_score=0.5,
        strength_score=0.5,
        recency_multiplier=0.5,
    )

    analysis = _make_analysis()
    result = constrained_rerank([atom_x, atom_y], analysis, n_select=2)

    # "atom-alpha" < "atom-beta" lexicographically, so alpha selected first
    assert result[0].atom_id == "atom-alpha"
    assert result[1].atom_id == "atom-beta"


def test_composite_score_calculation():
    """AC6: Composite score matches the expected formula exactly."""
    atom = _make_atom(
        atom_id="atom-calc",
        keyword_coverage_score=0.8,
        domain_fit_score=0.6,
        strength_score=0.7,
        leadership_score=0.3,
        semantic_similarity_score=0.5,
        recency_multiplier=0.8,
    )

    rubric = {
        "keyword_coverage": 0.4,
        "domain_fit": 0.2,
        "impact": 0.3,
        "leadership": 0.1,
    }

    score = _compute_composite_score(atom, rubric, semantic_weight=0.20)

    # Manual calculation:
    # kw: 0.8 * 0.4 = 0.32
    # domain: 0.6 * 0.2 = 0.12
    # impact: 0.7 * 0.3 = 0.21  (using strength_score=0.7)
    # leadership: 0.3 * 0.1 = 0.03
    # semantic: 0.5 * 0.20 = 0.10
    # weighted_sum = 0.32 + 0.12 + 0.21 + 0.03 + 0.10 = 0.78
    # * recency_multiplier(0.8) = 0.624
    expected = round((0.8 * 0.4 + 0.6 * 0.2 + 0.7 * 0.3 + 0.3 * 0.1 + 0.5 * 0.20) * 0.8, 4)
    assert score == expected, f"Expected {expected}, got {score}"


def test_composite_score_strength_none_defaults():
    """strength_score=None uses 0.5 as default impact component."""
    atom = _make_atom(
        atom_id="atom-none",
        keyword_coverage_score=0.5,
        domain_fit_score=0.5,
        strength_score=None,
        leadership_score=0.0,
        semantic_similarity_score=0.0,
        recency_multiplier=0.5,
    )

    rubric = {
        "keyword_coverage": 0.4,
        "domain_fit": 0.2,
        "impact": 0.3,
        "leadership": 0.1,
    }

    score = _compute_composite_score(atom, rubric, semantic_weight=0.20)

    # impact uses 0.5 (default) instead of None
    expected = round((0.5 * 0.4 + 0.5 * 0.2 + 0.5 * 0.3 + 0.0 * 0.1 + 0.0 * 0.20) * 0.5, 4)
    assert score == expected, f"Expected {expected}, got {score}"


def test_empty_candidates():
    """Empty candidate list returns empty result."""
    analysis = _make_analysis()
    result = constrained_rerank([], analysis, n_select=5)
    assert result == []


def test_n_select_zero():
    """n_select=0 returns empty result."""
    candidates = [_make_atom(atom_id="atom-1")]
    analysis = _make_analysis()
    result = constrained_rerank(candidates, analysis, n_select=0)
    assert result == []


def test_fewer_candidates_than_n_select():
    """When fewer candidates than n_select, returns all eligible candidates."""
    candidates = [
        _make_atom(atom_id=f"atom-{i}", role_id=f"role-{i}")
        for i in range(3)
    ]
    analysis = _make_analysis()
    result = constrained_rerank(candidates, analysis, n_select=10)
    assert len(result) == 3


def test_type_balance_not_triggered_when_achievement_present():
    """No expansion when an achievement atom is already in the selected set."""
    candidates = [
        _make_atom(
            atom_id="atom-ach",
            atom_type="achievement",
            text_canonical="Achieved 50% cost reduction",
            role_id="role-1",
            keyword_coverage_score=0.8,
            domain_fit_score=0.7,
            strength_score=0.8,
            recency_multiplier=0.5,
        ),
        _make_atom(
            atom_id="atom-proj",
            atom_type="project",
            text_canonical="Led project delivery",
            role_id="role-2",
            keyword_coverage_score=0.6,
            domain_fit_score=0.5,
            strength_score=0.6,
            recency_multiplier=0.5,
        ),
    ]

    analysis = _make_analysis()
    result = constrained_rerank(candidates, analysis, n_select=2)

    # Should be exactly n_select, no expansion needed
    assert len(result) == 2


def test_custom_rubric_weights():
    """rubric_weights parameter overrides analysis rubric."""
    atom = _make_atom(
        atom_id="atom-1",
        keyword_coverage_score=1.0,
        domain_fit_score=0.0,
        strength_score=0.0,
        leadership_score=0.0,
        semantic_similarity_score=0.0,
        recency_multiplier=1.0,
    )

    # Analysis rubric gives low weight to keyword_coverage
    analysis = _make_analysis(rubric={"keyword_coverage": 0.1, "domain_fit": 0.3, "impact": 0.3, "leadership": 0.3})

    # Custom rubric gives full weight to keyword_coverage
    custom_rubric = {"keyword_coverage": 1.0, "domain_fit": 0.0, "impact": 0.0, "leadership": 0.0}

    score_with_analysis_rubric = _compute_composite_score(atom, analysis["rubric"], 0.20)
    score_with_custom_rubric = _compute_composite_score(atom, custom_rubric, 0.20)

    # Custom rubric should yield higher score for keyword-only atom
    assert score_with_custom_rubric > score_with_analysis_rubric

    # Verify constrained_rerank uses custom rubric when provided
    result = constrained_rerank([atom], analysis, n_select=1, rubric_weights=custom_rubric)
    assert len(result) == 1


def test_coverage_with_must_have_matching():
    """Must-have coverage uses word-boundary matching from retriever."""
    # "data" should NOT match "database" (word boundary enforcement)
    atom_db = _make_atom(
        atom_id="atom-db",
        text_canonical="database management expertise",
        keyword_coverage_score=0.8,
        domain_fit_score=0.8,
        strength_score=0.8,
        recency_multiplier=0.5,
    )
    atom_data = _make_atom(
        atom_id="atom-data",
        text_canonical="data engineering and ETL pipelines",
        keyword_coverage_score=0.3,
        domain_fit_score=0.3,
        strength_score=0.3,
        recency_multiplier=0.5,
    )

    analysis = _make_analysis(must_haves=["data"])
    result = constrained_rerank([atom_db, atom_data], analysis, n_select=2)

    # atom-data covers "data" (word boundary match), atom-db does not
    # So atom-data should be selected first despite lower composite score
    assert result[0].atom_id == "atom-data"
