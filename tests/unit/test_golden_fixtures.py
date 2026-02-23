"""Unit tests for golden fixture structure and consistency (Story 10.1).

Validates that all golden fixture subdirectories contain the required files,
conform to expected schemas, use valid atom types, and maintain atom_id
consistency within and across fixtures.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

GOLDEN_BASE = Path(__file__).resolve().parent.parent / "golden"
FIXTURE_NAMES = ["senior_data_engineer", "engineering_manager", "staff_consultant"]

REQUIRED_FILES = [
    "jd.txt",
    "atoms.json",
    "expected_analysis.json",
    "expected_selection.json",
    "thresholds.json",
    "metadata.json",
    "mock_jd_analysis_response.json",
    "mock_resume_response.json",
    "mock_cover_letter_response.json",
]

VALID_ATOM_TYPES = {
    "achievement",
    "project",
    "responsibility",
    "leadership",
    "skill_evidence",
    "process_system_design",
}

METADATA_REQUIRED_KEYS = {
    "fixture_name",
    "role_title",
    "company",
    "role_archetype",
    "seniority_level",
    "date_created",
    "notes",
}

THRESHOLDS_REQUIRED_KEYS = {
    "min_keyword_coverage",
    "min_quantification_rate",
    "max_estimated_pages_resume",
    "required_must_haves_covered",
    "required_atom_types_present",
}

ATOM_REQUIRED_KEYS = {
    "atom_id",
    "atom_type",
    "text_canonical",
    "review_status",
    "role_id",
    "domain_tags",
    "tool_tags",
}


def _load_json(path: Path) -> dict | list:
    return json.loads(path.read_text(encoding="utf-8"))


def _collect_resume_atom_ids(resume: dict) -> set[str]:
    """Extract all atom_ids from a resume JSON dict."""
    ids: set[str] = set()
    summary = resume.get("summary", {})
    if isinstance(summary, dict):
        ids.update(summary.get("atom_ids", []))
    for exp in resume.get("experiences", []):
        for bullet in exp.get("bullets", []):
            ids.update(bullet.get("atom_ids", []))
    skills = resume.get("skills", {})
    if isinstance(skills, dict):
        ids.update(skills.get("atom_ids", []))
    return ids


def _collect_cover_letter_atom_ids(cover_letter: dict) -> set[str]:
    """Extract all atom_ids from a cover letter JSON dict."""
    ids: set[str] = set()
    opening = cover_letter.get("opening", {})
    if isinstance(opening, dict):
        ids.update(opening.get("atom_ids", []))
    for para in cover_letter.get("body_paragraphs", []):
        ids.update(para.get("atom_ids", []))
    closing = cover_letter.get("closing", {})
    if isinstance(closing, dict):
        ids.update(closing.get("atom_ids", []))
    return ids


# ---------------------------------------------------------------------------
# test_fixture_structure_validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fixture_name", FIXTURE_NAMES)
def test_fixture_structure_validation(fixture_name: str):
    """For each fixture, assert all 9 required files exist and schemas are valid."""
    fixture_dir = GOLDEN_BASE / fixture_name
    assert fixture_dir.is_dir(), f"Fixture directory missing: {fixture_dir}"

    # Check all required files exist
    for filename in REQUIRED_FILES:
        filepath = fixture_dir / filename
        assert filepath.exists(), f"Missing file: {filepath}"

    # Validate atoms.json
    atoms = _load_json(fixture_dir / "atoms.json")
    assert isinstance(atoms, list), "atoms.json must be a JSON array"
    min_atoms = 14 if fixture_name == "senior_data_engineer" else 15
    assert len(atoms) >= min_atoms, (
        f"{fixture_name}/atoms.json has {len(atoms)} atoms, expected >= {min_atoms}"
    )

    # Validate each atom has required keys
    for atom in atoms:
        missing = ATOM_REQUIRED_KEYS - set(atom.keys())
        assert not missing, (
            f"{fixture_name} atom {atom.get('atom_id', '?')} missing keys: {missing}"
        )

    # Validate metadata.json
    metadata = _load_json(fixture_dir / "metadata.json")
    missing_meta = METADATA_REQUIRED_KEYS - set(metadata.keys())
    assert not missing_meta, (
        f"{fixture_name}/metadata.json missing keys: {missing_meta}"
    )

    # Validate thresholds.json
    thresholds = _load_json(fixture_dir / "thresholds.json")
    missing_thresh = THRESHOLDS_REQUIRED_KEYS - set(thresholds.keys())
    assert not missing_thresh, (
        f"{fixture_name}/thresholds.json missing keys: {missing_thresh}"
    )


# ---------------------------------------------------------------------------
# test_atom_type_taxonomy
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fixture_name", FIXTURE_NAMES)
def test_atom_type_taxonomy(fixture_name: str):
    """For each fixture, all atom_type values are valid taxonomy members."""
    atoms = _load_json(GOLDEN_BASE / fixture_name / "atoms.json")
    for atom in atoms:
        assert atom["atom_type"] in VALID_ATOM_TYPES, (
            f"{fixture_name} atom {atom['atom_id']} has invalid atom_type: "
            f"{atom['atom_type']!r}. Valid types: {sorted(VALID_ATOM_TYPES)}"
        )


# ---------------------------------------------------------------------------
# test_cross_fixture_atom_id_uniqueness
# ---------------------------------------------------------------------------


def test_cross_fixture_atom_id_uniqueness():
    """All atom_ids across all 3 fixtures must have zero collisions."""
    all_ids: dict[str, str] = {}  # atom_id -> fixture_name
    for fixture_name in FIXTURE_NAMES:
        atoms = _load_json(GOLDEN_BASE / fixture_name / "atoms.json")
        for atom in atoms:
            aid = atom["atom_id"]
            assert aid not in all_ids, (
                f"atom_id collision: {aid!r} appears in both "
                f"{all_ids[aid]!r} and {fixture_name!r}"
            )
            all_ids[aid] = fixture_name


# ---------------------------------------------------------------------------
# test_intra_fixture_atom_id_consistency
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fixture_name", FIXTURE_NAMES)
def test_intra_fixture_atom_id_consistency(fixture_name: str):
    """Within each fixture, atom_ids in selection and mocks reference valid atoms."""
    fixture_dir = GOLDEN_BASE / fixture_name

    atoms = _load_json(fixture_dir / "atoms.json")
    atom_ids = {a["atom_id"] for a in atoms}

    selection = _load_json(fixture_dir / "expected_selection.json")
    ranked_ids = set(selection["ranked_atom_ids"])

    # All ranked atom_ids must exist in atoms.json
    extra_in_ranking = ranked_ids - atom_ids
    assert not extra_in_ranking, (
        f"{fixture_name}: expected_selection.json references atoms not in "
        f"atoms.json: {extra_in_ranking}"
    )

    # All atom_ids from atoms.json must appear in ranking
    missing_from_ranking = atom_ids - ranked_ids
    assert not missing_from_ranking, (
        f"{fixture_name}: atoms.json has atoms not in expected_selection.json: "
        f"{missing_from_ranking}"
    )

    # Mock resume atom_ids must be subset of top-12 selection
    top_12 = set(selection["ranked_atom_ids"][:12])
    resume = _load_json(fixture_dir / "mock_resume_response.json")
    resume_ids = _collect_resume_atom_ids(resume)
    outside_resume = resume_ids - top_12
    assert not outside_resume, (
        f"{fixture_name}: mock_resume_response.json references atoms outside "
        f"top-12 selection: {outside_resume}"
    )

    # Mock cover letter atom_ids must be subset of top-N selection
    top_n = set(selection["ranked_atom_ids"][:8])
    cl = _load_json(fixture_dir / "mock_cover_letter_response.json")
    cl_ids = _collect_cover_letter_atom_ids(cl)
    outside_cl = cl_ids - top_n
    assert not outside_cl, (
        f"{fixture_name}: mock_cover_letter_response.json references atoms "
        f"outside top-8 selection: {outside_cl}"
    )


# ---------------------------------------------------------------------------
# test_golden_shim_fixture_dir_resolution
# ---------------------------------------------------------------------------


def test_golden_shim_fixture_dir_resolution(tmp_path, monkeypatch):
    """Setting GOLDEN_FIXTURE_DIR makes the shim load from that directory."""
    # Create a fake fixture directory with a mock resume response
    fake_dir = tmp_path / "fake_fixture"
    fake_dir.mkdir()
    fake_response = {"header": {"name": "Test"}, "test_marker": True}
    (fake_dir / "mock_resume_response.json").write_text(
        json.dumps(fake_response), encoding="utf-8"
    )

    monkeypatch.setenv("GOLDEN_FIXTURE_DIR", str(fake_dir))

    # Import and test the shim's resolution logic
    import importlib
    import tests.golden.golden_shim as shim_module

    importlib.reload(shim_module)

    resolved = shim_module._resolve_fixture_dir()
    assert resolved == fake_dir.resolve(), (
        f"Expected fixture dir {fake_dir}, got {resolved}"
    )

    loaded = shim_module._load_fixture(resolved, "mock_resume_response.json")
    assert loaded["test_marker"] is True, "Shim did not load from fixture dir"
