"""Tests for the career writing principles reference document (Story 2.3).

Verifies:
- File exists with valid YAML frontmatter
- All 6 required sections are present
- Bullet review checklist contains exactly 5 quality dimensions
- Transformation rules contain at least 3 patterns with before/after examples
- Anti-pattern catalog contains at least 5 named anti-patterns
- Before/after examples library has at least 12 total examples (3 per role type)
- Scoring rubric defines score levels 1-5 for all 5 dimensions
- load_prompt() + interpolate() correctly substitutes {{career_writing_principles}}
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path

import pytest

from pipeline.llm import interpolate, load_prompt

PROMPTS_DIR = Path(__file__).resolve().parent.parent.parent / "prompts"
PRINCIPLES_FILE = PROMPTS_DIR / "career_writing_principles_v1.md"


# ---- Helpers ----

def _read_raw() -> str:
    return PRINCIPLES_FILE.read_text(encoding="utf-8")


def _parse_frontmatter(raw: str) -> dict[str, str]:
    """Extract key: value pairs from YAML frontmatter block."""
    match = re.match(r"\A---\n(.*?)\n---\n", raw, re.DOTALL)
    assert match, "No YAML frontmatter found"
    fm: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            fm[key.strip()] = value.strip()
    return fm


def _body(raw: str) -> str:
    """Return text after stripping YAML frontmatter."""
    match = re.match(r"\A---\n.*?\n---\n", raw, re.DOTALL)
    if match:
        return raw[match.end():]
    return raw


# ---- AC1: File exists with correct structure ----

class TestFileStructure:
    def test_file_exists(self):
        assert PRINCIPLES_FILE.is_file(), f"Missing: {PRINCIPLES_FILE}"

    def test_frontmatter_has_required_fields(self):
        fm = _parse_frontmatter(_read_raw())
        assert fm.get("purpose"), "frontmatter 'purpose' is missing or empty"
        assert fm.get("version") == "1", f"expected version: 1, got: {fm.get('version')}"
        assert fm.get("date"), "frontmatter 'date' is missing"
        assert fm.get("type") == "reference", f"expected type: reference, got: {fm.get('type')}"

    def test_body_contains_all_six_sections(self):
        body = _body(_read_raw())
        required_headings = [
            "## 1. Bullet Review Checklist",
            "## 2. Transformation Rules",
            "## 3. Strong Verb Inventory",
            "## 4. Anti-Pattern Catalog",
            "## 5. Before/After Examples Library",
            "## 6. Scoring Rubric Definitions",
        ]
        for heading in required_headings:
            assert heading in body, f"Missing section: {heading!r}"


# ---- AC2: Bullet Review Checklist ----

class TestBulletReviewChecklist:
    def test_five_quality_dimensions_present(self):
        body = _body(_read_raw())
        # Locate the checklist section
        section_match = re.search(
            r"## 1\. Bullet Review Checklist(.*?)## 2\.", body, re.DOTALL
        )
        assert section_match, "Could not isolate checklist section"
        section = section_match.group(1)

        expected_dimensions = [
            "business_relevance",
            "technical_substance",
            "seniority_signal",
            "evidence",
            "clarity",
        ]
        for dim in expected_dimensions:
            assert dim in section, f"Checklist missing dimension: {dim!r}"

    def test_checklist_has_pass_fail_criteria(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## 1\. Bullet Review Checklist(.*?)## 2\.", body, re.DOTALL
        )
        section = section_match.group(1)
        assert "Pass" in section, "Checklist must contain Pass criteria"
        assert "Fail" in section, "Checklist must contain Fail criteria"


# ---- AC3: Transformation Rules ----

class TestTransformationRules:
    def test_three_transformation_patterns_present(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## 2\. Transformation Rules(.*?)## 3\.", body, re.DOTALL
        )
        assert section_match, "Could not isolate transformation rules section"
        section = section_match.group(1)

        expected_patterns = [
            "task_to_outcome",
            "technical_to_commercial",
            "implicit_to_explicit_seniority",
        ]
        for pattern in expected_patterns:
            assert pattern in section, f"Missing transformation pattern: {pattern!r}"

    def test_each_pattern_has_before_after(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## 2\. Transformation Rules(.*?)## 3\.", body, re.DOTALL
        )
        section = section_match.group(1)
        # Each pattern section should contain table rows with Before/After
        before_count = section.count("Before")
        after_count = section.count("After")
        assert before_count >= 3, f"Expected at least 3 'Before' entries, got {before_count}"
        assert after_count >= 3, f"Expected at least 3 'After' entries, got {after_count}"


# ---- AC4: Anti-Pattern Catalog ----

class TestAntiPatternCatalog:
    def test_five_anti_patterns_present(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## 4\. Anti-Pattern Catalog(.*?)## 5\.", body, re.DOTALL
        )
        assert section_match, "Could not isolate anti-pattern catalog section"
        section = section_match.group(1)

        expected_patterns = [
            "passive_voice",
            "duty_without_outcome",
            "vague_quantifiers",
            "buzzword_stuffing",
            "missing_actor",
        ]
        for pattern in expected_patterns:
            assert pattern in section, f"Missing anti-pattern: {pattern!r}"

    def test_each_anti_pattern_has_detection_and_fix(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## 4\. Anti-Pattern Catalog(.*?)## 5\.", body, re.DOTALL
        )
        section = section_match.group(1)
        assert "Detection" in section, "Anti-pattern entries must include 'Detection'"
        assert "Fix" in section, "Anti-pattern entries must include 'Fix'"


# ---- AC5: Before/After Examples Library ----

class TestExamplesLibrary:
    def test_all_four_role_types_present(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## 5\. Before/After Examples Library(.*?)## 6\.", body, re.DOTALL
        )
        assert section_match, "Could not isolate examples library section"
        section = section_match.group(1)

        role_types = [
            "Platform Engineering",
            "Product Engineering",
            "Data Engineering",
            "Engineering Leadership",
        ]
        for role in role_types:
            assert role in section, f"Missing role type: {role!r}"

    def test_at_least_twelve_examples_total(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## 5\. Before/After Examples Library(.*?)## 6\.", body, re.DOTALL
        )
        section = section_match.group(1)
        # Count "Raw:" entries as each example has exactly one Raw field
        raw_count = len(re.findall(r"\*\*Raw:\*\*", section))
        assert raw_count >= 12, f"Expected at least 12 examples, found {raw_count}"

    def test_three_examples_per_role_type(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## 5\. Before/After Examples Library(.*?)## 6\.", body, re.DOTALL
        )
        section = section_match.group(1)

        role_sections = {
            "Platform Engineering": re.search(
                r"### Platform Engineering(.*?)### Product Engineering", section, re.DOTALL
            ),
            "Product Engineering": re.search(
                r"### Product Engineering(.*?)### Data Engineering", section, re.DOTALL
            ),
            "Data Engineering": re.search(
                r"### Data Engineering(.*?)### Engineering Leadership", section, re.DOTALL
            ),
            "Engineering Leadership": re.search(
                r"### Engineering Leadership(.*?)$", section, re.DOTALL
            ),
        }
        for role, match in role_sections.items():
            assert match, f"Could not isolate section for: {role}"
            raw_count = len(re.findall(r"\*\*Raw:\*\*", match.group(1)))
            assert raw_count >= 3, f"{role}: expected at least 3 examples, found {raw_count}"

    def test_examples_have_required_fields(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## 5\. Before/After Examples Library(.*?)## 6\.", body, re.DOTALL
        )
        section = section_match.group(1)
        for field in ("Raw", "Gaps", "Transform", "Enriched"):
            count = len(re.findall(rf"\*\*{field}:\*\*", section))
            assert count >= 12, f"Expected at least 12 '{field}:' entries, found {count}"


# ---- AC6: Interpolation variable works ----

class TestInterpolationVariable:
    def test_load_prompt_strips_frontmatter(self):
        template, path, file_hash = load_prompt("career_writing_principles_v1.md")
        assert "---" not in template[:10], "load_prompt should strip YAML frontmatter"
        assert "purpose:" not in template, "frontmatter key should not appear in template"
        assert len(file_hash) == 64, "hash should be a 64-char hex SHA-256"

    def test_interpolation_substitutes_variable(self, tmp_path):
        """Simulate a caller loading the principles and passing as variable to interpolate()."""
        # Load the principles body (frontmatter stripped)
        principles_body, _, _ = load_prompt("career_writing_principles_v1.md")

        # Create a mock caller prompt that references {{career_writing_principles}}
        mock_prompt = "SYSTEM CONTEXT:\n{{career_writing_principles}}\n\nINSTRUCTION: Enrich the following atom."

        result = interpolate(mock_prompt, {"career_writing_principles": principles_body})

        assert "{{career_writing_principles}}" not in result, \
            "Placeholder must be replaced after interpolation"
        assert "Bullet Review Checklist" in result, \
            "Principles content must appear in interpolated output"
        assert "Scoring Rubric" in result, \
            "Scoring rubric section must appear in interpolated output"

    def test_interpolation_leaves_unreferenced_vars_unchanged(self):
        """Other variables in the template are not affected."""
        principles_body, _, _ = load_prompt("career_writing_principles_v1.md")
        template = "{{career_writing_principles}}\n\nAtom: {{atom_text}}"
        result = interpolate(template, {"career_writing_principles": principles_body})
        assert "{{atom_text}}" in result, \
            "Unreferenced {{atom_text}} should remain in output"


# ---- AC7: Scoring Rubric Definitions ----

class TestScoringRubric:
    def test_all_five_dimensions_present(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## 6\. Scoring Rubric Definitions(.*?)$", body, re.DOTALL
        )
        assert section_match, "Could not isolate scoring rubric section"
        section = section_match.group(1)

        expected_dimensions = [
            "technical_depth",
            "commercial_relevance",
            "seniority_signal",
            "evidence_quality",
            "clarity",
        ]
        for dim in expected_dimensions:
            assert dim in section, f"Scoring rubric missing dimension: {dim!r}"

    def test_score_levels_1_through_5_defined(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## 6\. Scoring Rubric Definitions(.*?)$", body, re.DOTALL
        )
        section = section_match.group(1)
        for level in range(1, 6):
            # Each level appears as a table row starting with | N |
            assert f"| {level} |" in section, f"Score level {level} not defined in rubric tables"

    def test_five_rubric_tables_present(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## 6\. Scoring Rubric Definitions(.*?)$", body, re.DOTALL
        )
        section = section_match.group(1)
        # Each dimension has a table with a header row "| Score | Definition |"
        table_count = section.count("| Score | Definition |")
        assert table_count >= 5, f"Expected 5 rubric tables (one per dimension), found {table_count}"
