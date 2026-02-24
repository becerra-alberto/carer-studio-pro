"""Unit tests for the Cover Letter Composer v2 prompt (Story 3.2).

Verifies:
- Prompt file exists with valid YAML frontmatter (purpose, version, input_variables,
  output_schema, date)
- All five input variable placeholders are present in the prompt body
- output_schema matches CoverLetterJSON
- Five-part narrative structure is defined (Motivation, Fit, Evidence, Differentiator, Close)
- Theme selection rules are present and prohibit dumping all atoms
- Seniority-based tone guidance covers at least four tiers
- Anti-resume-paraphrase instruction is explicit
- Career writing principles integration is addressed
- V1 prompt file is unchanged (SHA-256 comparison)
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

PROMPTS_DIR = Path(__file__).resolve().parent.parent.parent / "prompts"
V2_FILE = PROMPTS_DIR / "cover_letter_composer_v2.md"
V1_FILE = PROMPTS_DIR / "cover_letter_composer_v1.md"

# SHA-256 of cover_letter_composer_v1.md at story-3.2 branch cut.
# Captured via: sha256sum prompts/cover_letter_composer_v1.md
V1_EXPECTED_SHA256 = "52f33bbac94b1dd363a5041090441e4754d2cabd8b5bc13d1cc4974e5b6e3ea4"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _read_raw(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _parse_frontmatter(raw: str) -> dict:
    """Extract YAML frontmatter as a flat dict (simple key: value lines only)."""
    match = re.match(r"\A---\n(.*?)\n---\n", raw, re.DOTALL)
    assert match, f"No YAML frontmatter found in {raw[:80]!r}"
    fm: dict = {}
    for line in match.group(1).splitlines():
        if ":" in line and not line.strip().startswith("-"):
            key, _, value = line.partition(":")
            fm[key.strip()] = value.strip()
    return fm


def _parse_input_variables(raw: str) -> list[str]:
    """Extract list items under 'input_variables:' in YAML frontmatter."""
    match = re.search(r"input_variables:\n((?:  - \S+\n?)+)", raw)
    if not match:
        return []
    return [line.strip().lstrip("- ") for line in match.group(1).splitlines() if line.strip()]


def _body(raw: str) -> str:
    """Return text after stripping YAML frontmatter."""
    match = re.match(r"\A---\n.*?\n---\n", raw, re.DOTALL)
    return raw[match.end():] if match else raw


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# AC1: Prompt file exists with correct frontmatter
# ---------------------------------------------------------------------------


class TestFileStructure:
    def test_v2_file_exists(self):
        assert V2_FILE.is_file(), f"Missing prompt file: {V2_FILE}"

    def test_frontmatter_has_purpose(self):
        fm = _parse_frontmatter(_read_raw(V2_FILE))
        assert fm.get("purpose") == "cover_letter_composer", (
            f"frontmatter 'purpose' should be 'cover_letter_composer', got: {fm.get('purpose')!r}"
        )

    def test_frontmatter_has_version_2(self):
        fm = _parse_frontmatter(_read_raw(V2_FILE))
        assert fm.get("version") == "2", (
            f"frontmatter 'version' should be '2', got: {fm.get('version')!r}"
        )

    def test_frontmatter_has_date(self):
        fm = _parse_frontmatter(_read_raw(V2_FILE))
        assert fm.get("date"), "frontmatter 'date' is missing or empty"

    def test_frontmatter_output_schema_is_cover_letter_json(self):
        fm = _parse_frontmatter(_read_raw(V2_FILE))
        assert fm.get("output_schema") == "CoverLetterJSON", (
            f"output_schema must be 'CoverLetterJSON', got: {fm.get('output_schema')!r}"
        )

    def test_frontmatter_has_all_five_input_variables(self):
        variables = _parse_input_variables(_read_raw(V2_FILE))
        expected = {
            "enriched_atoms_json",
            "analysis_json",
            "role_archetype",
            "seniority_level",
            "career_writing_principles",
        }
        missing = expected - set(variables)
        assert not missing, f"Missing input_variables in frontmatter: {sorted(missing)}"


# ---------------------------------------------------------------------------
# AC2: Five-part narrative structure
# ---------------------------------------------------------------------------


class TestFivePartStructure:
    def test_all_five_parts_present(self):
        body = _body(_read_raw(V2_FILE))
        parts = ["Motivation", "Fit", "Evidence", "Differentiator", "Close"]
        for part in parts:
            assert part in body, f"Five-part structure missing part: {part!r}"

    def test_motivation_references_company_context(self):
        body = _body(_read_raw(V2_FILE))
        assert "company_context" in body, (
            "Motivation section must reference 'company_context' as content source"
        )

    def test_evidence_references_themes(self):
        body = _body(_read_raw(V2_FILE))
        assert "theme" in body.lower(), (
            "Evidence section must reference theme selection"
        )

    def test_close_section_mentions_forward_looking(self):
        body = _body(_read_raw(V2_FILE))
        assert "forward" in body.lower() or "next step" in body.lower(), (
            "Close section must mention forward-looking statement or next step"
        )


# ---------------------------------------------------------------------------
# AC3: Theme selection rules
# ---------------------------------------------------------------------------


class TestThemeSelection:
    def test_theme_selection_section_present(self):
        body = _body(_read_raw(V2_FILE))
        assert "Theme Selection" in body, "Prompt must contain a Theme Selection section"

    def test_exactly_2_to_3_themes_specified(self):
        body = _body(_read_raw(V2_FILE))
        # Should mention selecting 2-3 themes
        assert "2" in body and "3" in body, "Theme selection must specify 2-3 themes"
        assert re.search(r"2[–\-]3|exactly 2|exactly 3|2 or 3", body), (
            "Theme selection must explicitly state 2-3 themes to select"
        )

    def test_quality_score_used_for_selection(self):
        body = _body(_read_raw(V2_FILE))
        assert "quality_score" in body, (
            "Theme selection must reference quality_score for atom selection"
        )

    def test_prohibition_against_dumping_all_atoms(self):
        body = _body(_read_raw(V2_FILE))
        # Must explicitly prohibit dumping all atoms
        prohibition_indicators = ["Never include all atoms", "Do NOT dump", "not dump", "Prohibition"]
        found = any(indicator in body for indicator in prohibition_indicators)
        assert found, (
            "Prompt must explicitly prohibit dumping all atoms into the letter"
        )

    def test_jd_priority_alignment_mentioned(self):
        body = _body(_read_raw(V2_FILE))
        assert "must_haves" in body or "JD" in body, (
            "Theme selection must reference JD priorities (must_haves or JD alignment)"
        )


# ---------------------------------------------------------------------------
# AC4: Seniority-based tone guidance
# ---------------------------------------------------------------------------


class TestSeniorityToneGuidance:
    def test_seniority_level_placeholder_present(self):
        body = _body(_read_raw(V2_FILE))
        assert "{{seniority_level}}" in body, (
            "Prompt body must reference {{seniority_level}} placeholder"
        )

    def test_four_seniority_tiers_defined(self):
        body = _body(_read_raw(V2_FILE))
        tiers = ["junior", "senior", "staff", "director"]
        for tier in tiers:
            assert tier in body, f"Seniority tone guidance missing tier: {tier!r}"

    def test_tone_guidance_specifies_vocabulary_register(self):
        body = _body(_read_raw(V2_FILE))
        # Should mention vocabulary/register/confidence per tier
        assert "register" in body.lower() or "vocabulary" in body.lower(), (
            "Tone guidance must specify vocabulary register per seniority tier"
        )

    def test_tone_guidance_specifies_confidence_level(self):
        body = _body(_read_raw(V2_FILE))
        assert "confidence" in body.lower(), (
            "Tone guidance must specify confidence level per seniority tier"
        )

    def test_tone_guidance_specifies_framing_approach(self):
        body = _body(_read_raw(V2_FILE))
        assert "framing" in body.lower() or "approach" in body.lower(), (
            "Tone guidance must specify framing approach per seniority tier"
        )


# ---------------------------------------------------------------------------
# AC5: Anti-resume-paraphrase instruction
# ---------------------------------------------------------------------------


class TestAntiResumeParaphrase:
    def test_explicit_not_a_prose_version_statement(self):
        raw = _read_raw(V2_FILE)
        assert "NOT a prose version" in raw or "not be a prose paraphrase" in raw.lower() or \
               "NOT a prose" in raw, (
            "Prompt must explicitly state that the cover letter is NOT a prose version of resume"
        )

    def test_what_not_to_do_example_present(self):
        body = _body(_read_raw(V2_FILE))
        # The spec requires "at least one example of what NOT to do"
        not_to_do_indicators = ["Do NOT do this", "NOT do this", "do not do", "Anti-Resume"]
        found = any(indicator.lower() in body.lower() for indicator in not_to_do_indicators)
        assert found, (
            "Prompt must include an example of what NOT to do (bullet turned into paragraph)"
        )

    def test_what_to_do_example_present(self):
        body = _body(_read_raw(V2_FILE))
        # The spec requires showing what TO do (narrative evidence weaving)
        to_do_indicators = ["DO this", "narrative evidence", "instead", "DO this instead"]
        found = any(indicator.lower() in body.lower() for indicator in to_do_indicators)
        assert found, (
            "Prompt must include an example of what TO do (narrative evidence weaving)"
        )

    def test_rule_each_paragraph_makes_argument(self):
        body = _body(_read_raw(V2_FILE))
        assert "argument" in body.lower(), (
            "Prompt must state that each paragraph makes a coherent argument"
        )


# ---------------------------------------------------------------------------
# AC6: Career writing principles integration
# ---------------------------------------------------------------------------


class TestCareerWritingPrinciples:
    def test_career_writing_principles_placeholder_present(self):
        body = _body(_read_raw(V2_FILE))
        assert "{{career_writing_principles}}" in body, (
            "Prompt body must contain {{career_writing_principles}} placeholder"
        )

    def test_principles_applied_to_narrative_prose(self):
        body = _body(_read_raw(V2_FILE))
        # Must clarify that principles apply to narrative prose, not bullets
        assert "narrative" in body.lower(), (
            "Prompt must clarify that writing principles apply to narrative prose"
        )

    def test_bullet_constraints_distinguished_from_narrative(self):
        body = _body(_read_raw(V2_FILE))
        # Must clarify the difference in application between bullets and narrative
        distinction_indicators = [
            "bullet-specific", "Bullet-specific", "NOT apply to cover letter",
            "not apply to cover", "different constraints", "prose operates"
        ]
        found = any(ind.lower() in body.lower() for ind in distinction_indicators)
        assert found, (
            "Prompt must distinguish how writing principles apply differently in narrative vs resume"
        )


# ---------------------------------------------------------------------------
# Variable placeholders present in body
# ---------------------------------------------------------------------------


class TestVariablePlaceholders:
    """All five input variable placeholders must appear in the prompt body."""

    def test_enriched_atoms_json_placeholder(self):
        body = _body(_read_raw(V2_FILE))
        assert "{{enriched_atoms_json}}" in body, (
            "Prompt body must contain {{enriched_atoms_json}} placeholder"
        )

    def test_analysis_json_placeholder(self):
        body = _body(_read_raw(V2_FILE))
        assert "{{analysis_json}}" in body, (
            "Prompt body must contain {{analysis_json}} placeholder"
        )

    def test_role_archetype_placeholder(self):
        body = _body(_read_raw(V2_FILE))
        assert "{{role_archetype}}" in body, (
            "Prompt body must contain {{role_archetype}} placeholder"
        )

    def test_seniority_level_placeholder(self):
        body = _body(_read_raw(V2_FILE))
        assert "{{seniority_level}}" in body, (
            "Prompt body must contain {{seniority_level}} placeholder"
        )

    def test_career_writing_principles_placeholder(self):
        body = _body(_read_raw(V2_FILE))
        assert "{{career_writing_principles}}" in body, (
            "Prompt body must contain {{career_writing_principles}} placeholder"
        )


# ---------------------------------------------------------------------------
# AC7: V1 prompt untouched
# ---------------------------------------------------------------------------


class TestV1Unchanged:
    def test_v1_file_exists(self):
        assert V1_FILE.is_file(), f"V1 prompt file missing: {V1_FILE}"

    def test_v1_sha256_unchanged(self):
        actual = _sha256(V1_FILE)
        assert actual == V1_EXPECTED_SHA256, (
            f"cover_letter_composer_v1.md has been modified!\n"
            f"  Expected SHA-256: {V1_EXPECTED_SHA256}\n"
            f"  Actual SHA-256:   {actual}"
        )
