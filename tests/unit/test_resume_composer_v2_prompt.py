"""Unit tests for the resume_composer_v2 prompt file (Story 3.1).

Verifies:
- File exists with valid YAML frontmatter
- All six input variables are declared in frontmatter
- All six {{variable}} placeholders are present in the body
- Output schema field is ResumeJSON
- Role-archetype sections exist for all five archetypes
- Bullet construction formula section is present with 3+ examples
- Anti-pattern section lists at least 4 anti-patterns
- Enriched atom handling instructions are present
- Quality self-check section is present
- V1 prompt file is unchanged (SHA-256 comparison)
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

PROMPTS_DIR = Path(__file__).resolve().parent.parent.parent / "prompts"
V2_FILE = PROMPTS_DIR / "resume_composer_v2.md"
V1_FILE = PROMPTS_DIR / "resume_composer_v1.md"

# Known SHA-256 of v1 prompt — must not change
V1_SHA256 = "ad5b8bd0405886c3fb377392c38b429ad059e64a6b642c8b21e695ed24cfd0f7"


# ---- Helpers ----

def _read_raw() -> str:
    return V2_FILE.read_text(encoding="utf-8")


def _parse_frontmatter(raw: str) -> dict:
    """Extract YAML frontmatter block as a simple key/value dict (top-level keys only)."""
    match = re.match(r"\A---\n(.*?)\n---\n", raw, re.DOTALL)
    assert match, "No YAML frontmatter found"
    fm: dict = {}
    for line in match.group(1).splitlines():
        if ":" in line and not line.startswith(" ") and not line.startswith("-"):
            key, _, value = line.partition(":")
            fm[key.strip()] = value.strip()
    return fm


def _frontmatter_raw(raw: str) -> str:
    """Return the raw frontmatter block content (between --- delimiters)."""
    match = re.match(r"\A---\n(.*?)\n---\n", raw, re.DOTALL)
    assert match, "No YAML frontmatter found"
    return match.group(1)


def _body(raw: str) -> str:
    """Return text after stripping YAML frontmatter."""
    match = re.match(r"\A---\n.*?\n---\n", raw, re.DOTALL)
    if match:
        return raw[match.end():]
    return raw


# ---- AC1: File exists with correct structure ----

class TestFileStructure:
    def test_file_exists(self):
        assert V2_FILE.is_file(), f"Missing: {V2_FILE}"

    def test_frontmatter_purpose_is_resume_composer(self):
        fm = _parse_frontmatter(_read_raw())
        assert fm.get("purpose") == "resume_composer", \
            f"expected purpose: resume_composer, got: {fm.get('purpose')!r}"

    def test_frontmatter_version_is_2(self):
        fm = _parse_frontmatter(_read_raw())
        assert fm.get("version") == "2", \
            f"expected version: 2, got: {fm.get('version')!r}"

    def test_frontmatter_output_schema_is_ResumeJSON(self):
        fm = _parse_frontmatter(_read_raw())
        assert fm.get("output_schema") == "ResumeJSON", \
            f"expected output_schema: ResumeJSON, got: {fm.get('output_schema')!r}"

    def test_frontmatter_date_present(self):
        fm = _parse_frontmatter(_read_raw())
        assert fm.get("date"), "frontmatter 'date' is missing or empty"

    def test_frontmatter_all_six_input_variables_declared(self):
        raw_fm = _frontmatter_raw(_read_raw())
        expected_vars = [
            "enriched_atoms_json",
            "analysis_json",
            "role_archetype",
            "seniority_level",
            "career_writing_principles",
            "distinct_role_count",
        ]
        for var in expected_vars:
            assert var in raw_fm, \
                f"input_variables list is missing: {var!r}"


# ---- AC2: Career writing principles interpolation ----

class TestCareerWritingPrinciples:
    def test_placeholder_present_in_body(self):
        body = _body(_read_raw())
        assert "{{career_writing_principles}}" in body, \
            "{{career_writing_principles}} placeholder not found in prompt body"

    def test_principles_in_delineated_section(self):
        body = _body(_read_raw())
        # The placeholder must appear within a clearly labeled section
        section_match = re.search(
            r"## Career Writing Principles(.*?)---",
            body,
            re.DOTALL,
        )
        assert section_match, "Career Writing Principles section not found"
        section = section_match.group(1)
        assert "{{career_writing_principles}}" in section, \
            "Placeholder must be inside the Career Writing Principles section"


# ---- AC3: Role-archetype conditional sections ----

class TestRoleArchetypeSections:
    REQUIRED_ARCHETYPES = [
        "platform_engineering",
        "product_engineering",
        "data_engineering",
        "devops_sre",
        "management_leadership",
    ]

    def test_all_five_archetypes_present(self):
        body = _body(_read_raw())
        for archetype in self.REQUIRED_ARCHETYPES:
            assert archetype in body, \
                f"Role archetype section missing: {archetype!r}"

    def test_each_archetype_has_emphasize_guidance(self):
        body = _body(_read_raw())
        # Locate the Role-Archetype Emphasis section
        section_match = re.search(
            r"## Role-Archetype Emphasis(.*?)## Bullet Construction Formula",
            body,
            re.DOTALL,
        )
        assert section_match, "Role-Archetype Emphasis section not found"
        section = section_match.group(1)
        # Each archetype block should contain "Emphasize"
        emphasize_count = section.count("**Emphasize:**")
        assert emphasize_count >= 5, \
            f"Expected at least 5 'Emphasize' blocks (one per archetype), found {emphasize_count}"

    def test_each_archetype_has_deemphasize_guidance(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## Role-Archetype Emphasis(.*?)## Bullet Construction Formula",
            body,
            re.DOTALL,
        )
        assert section_match, "Role-Archetype Emphasis section not found"
        section = section_match.group(1)
        deemphasize_count = section.count("**De-emphasize:**")
        assert deemphasize_count >= 5, \
            f"Expected at least 5 'De-emphasize' blocks, found {deemphasize_count}"

    def test_role_archetype_placeholder_present(self):
        body = _body(_read_raw())
        assert "{{role_archetype}}" in body, \
            "{{role_archetype}} placeholder not found in prompt body"


# ---- AC4: Bullet construction formula and examples ----

class TestBulletConstructionFormula:
    def test_formula_section_present(self):
        body = _body(_read_raw())
        assert "## Bullet Construction Formula" in body, \
            "Bullet Construction Formula section not found"

    def test_formula_components_present(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## Bullet Construction Formula(.*?)## Anti-Patterns",
            body,
            re.DOTALL,
        )
        assert section_match, "Could not isolate Bullet Construction Formula section"
        section = section_match.group(1)
        for component in ("Action", "What changed", "Why it mattered", "Evidence"):
            assert component in section, \
                f"Formula component missing: {component!r}"

    def test_at_least_three_before_after_examples(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## Bullet Construction Formula(.*?)## Anti-Patterns",
            body,
            re.DOTALL,
        )
        assert section_match, "Could not isolate Bullet Construction Formula section"
        section = section_match.group(1)
        # Each example contains "Raw atom:" and "Final bullet:"
        raw_count = section.count("Raw atom:")
        assert raw_count >= 3, \
            f"Expected at least 3 before/after examples, found {raw_count}"

    def test_examples_have_raw_enriched_final_fields(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## Bullet Construction Formula(.*?)## Anti-Patterns",
            body,
            re.DOTALL,
        )
        section = section_match.group(1)
        for field in ("Raw atom:", "Enriched atom:", "Final bullet:"):
            count = section.count(field)
            assert count >= 3, \
                f"Expected at least 3 '{field}' entries, found {count}"


# ---- AC5: Anti-pattern list ----

class TestAntiPatterns:
    def test_anti_patterns_section_present(self):
        body = _body(_read_raw())
        assert "## Anti-Patterns" in body, "Anti-Patterns section not found"

    def test_at_least_four_anti_patterns(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## Anti-Patterns.*?(.*?)## Quality Self-Check",
            body,
            re.DOTALL,
        )
        assert section_match, "Could not isolate Anti-Patterns section"
        section = section_match.group(1)
        # Each anti-pattern is a numbered ### heading
        pattern_headings = re.findall(r"### \d+\.", section)
        assert len(pattern_headings) >= 4, \
            f"Expected at least 4 anti-pattern entries, found {len(pattern_headings)}"

    def test_each_anti_pattern_has_do_not_write_example(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## Anti-Patterns.*?(.*?)## Quality Self-Check",
            body,
            re.DOTALL,
        )
        section = section_match.group(1)
        do_not_count = section.count("**Do NOT write**:")
        assert do_not_count >= 4, \
            f"Expected at least 4 'Do NOT write' examples, found {do_not_count}"

    def test_each_anti_pattern_has_write_instead_example(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## Anti-Patterns.*?(.*?)## Quality Self-Check",
            body,
            re.DOTALL,
        )
        section = section_match.group(1)
        write_count = section.count("**Write instead**:")
        assert write_count >= 4, \
            f"Expected at least 4 'Write instead' examples, found {write_count}"


# ---- AC6: Enriched atom handling instructions ----

class TestEnrichedAtomHandling:
    def test_enriched_atoms_placeholder_present(self):
        body = _body(_read_raw())
        assert "{{enriched_atoms_json}}" in body, \
            "{{enriched_atoms_json}} placeholder not found in prompt body"

    def test_prefer_enriched_text_instruction(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## Enriched Atom Handling(.*?)## Role-Archetype",
            body,
            re.DOTALL,
        )
        assert section_match, "Enriched Atom Handling section not found"
        section = section_match.group(1)
        assert "enriched_text" in section, \
            "Section must mention 'enriched_text'"
        # Check that preference for enriched_text is stated
        assert "prefer" in section.lower(), \
            "Section must instruct to 'prefer' enriched_text"

    def test_fallback_to_text_instruction(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## Enriched Atom Handling(.*?)## Role-Archetype",
            body,
            re.DOTALL,
        )
        section = section_match.group(1)
        assert "fall back" in section.lower() or "fallback" in section.lower(), \
            "Section must instruct to fall back to 'text' when enriched_text is absent"

    def test_atom_id_citation_instruction(self):
        body = _body(_read_raw())
        section_match = re.search(
            r"## Enriched Atom Handling(.*?)## Role-Archetype",
            body,
            re.DOTALL,
        )
        section = section_match.group(1)
        assert "atom_id" in section, \
            "Section must mention 'atom_id' citation requirement"

    def test_other_placeholders_present(self):
        body = _body(_read_raw())
        for placeholder in (
            "{{analysis_json}}",
            "{{seniority_level}}",
            "{{distinct_role_count}}",
        ):
            assert placeholder in body, \
                f"Placeholder not found in prompt body: {placeholder!r}"


# ---- AC7: V1 prompt is unchanged ----

class TestV1Untouched:
    def test_v1_file_exists(self):
        assert V1_FILE.is_file(), f"V1 prompt file missing: {V1_FILE}"

    def test_v1_sha256_unchanged(self):
        actual = hashlib.sha256(V1_FILE.read_bytes()).hexdigest()
        assert actual == V1_SHA256, (
            f"resume_composer_v1.md has been modified!\n"
            f"  Expected SHA-256: {V1_SHA256}\n"
            f"  Actual SHA-256:   {actual}"
        )
