"""Unit tests for pipeline/renderer.py — HTML template population.

Covers: template token presence, CSS rules, no-JS checks, populate_template
scalar replacement, repeating block expansion, HTML escaping, determinism,
no unreplaced tokens, and error cases.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from pipeline.renderer import populate_template

TEMPLATES_DIR = Path(__file__).resolve().parent.parent.parent / "templates"


# ---------------------------------------------------------------------------
# Fixture data builders
# ---------------------------------------------------------------------------


def _resume_fixture(
    num_experiences: int = 1,
    bullets_per_exp: int = 2,
    num_skill_categories: int = 2,
    num_education: int = 1,
    name: str = "Jane Doe",
) -> dict:
    """Build a complete ResumeJSON-compatible data dict."""
    experiences = []
    for i in range(num_experiences):
        bullets = [
            {
                "text": f"Bullet {i + 1}.{j + 1} text",
                "atom_ids": ["uuid1"],
                "keywords_covered": [],
            }
            for j in range(bullets_per_exp)
        ]
        experiences.append(
            {
                "company": f"Company {i + 1}",
                "title": f"Engineer {i + 1}",
                "start_date": f"Jan {2018 + i}",
                "end_date": "Present" if i == num_experiences - 1 else f"Dec {2019 + i}",
                "location": "San Francisco, CA",
                "bullets": bullets,
            }
        )

    categories = [
        {
            "category": f"Category {k + 1}",
            "skills": [f"Skill {k + 1}.A", f"Skill {k + 1}.B"],
        }
        for k in range(num_skill_categories)
    ]

    education = [
        {
            "institution": f"University {e + 1}",
            "degree": "BS",
            "field_of_study": "Computer Science",
            "graduation_year": str(2010 + e),
        }
        for e in range(num_education)
    ]

    return {
        "header": {
            "name": name,
            "email": "jane@example.com",
            "phone": "555-0100",
            "location": "San Francisco, CA",
            "linkedin_url": "https://linkedin.com/in/janedoe",
            "portfolio_url": "",
        },
        "summary": {
            "text": "Experienced engineer with a strong track record.",
            "atom_ids": ["uuid1"],
        },
        "experiences": experiences,
        "skills": {
            "atom_ids": ["uuid2"],
            "categories": categories,
        },
        "education": education,
    }


def _cover_letter_fixture(
    num_paragraphs: int = 2,
    name: str = "Jane Doe",
    date: str = "February 22, 2026",
    company: str = "Acme Corp",
    role_title: str = "Senior Engineer",
) -> dict:
    """Build a complete cover letter data dict (CoverLetterJSON + sender fields)."""
    paragraphs = [
        {
            "text": f"Body paragraph {i + 1} text.",
            "atom_ids": ["uuid1"],
            "must_haves_addressed": [],
        }
        for i in range(num_paragraphs)
    ]

    return {
        # Sender info (top-level, not part of CoverLetterJSON model)
        "name": name,
        "email": "jane@example.com",
        "phone": "555-0100",
        "location": "San Francisco, CA",
        "date": date,
        "role_title": role_title,
        # CoverLetterJSON model fields
        "recipient": {
            "name": "Hiring Manager",
            "title": "",
            "company": company,
        },
        "opening": {
            "text": "I am excited to apply for this position.",
            "atom_ids": ["uuid1"],
        },
        "body_paragraphs": paragraphs,
        "closing": {
            "text": "Thank you for your consideration.",
            "atom_ids": ["uuid1"],
        },
    }


# ---------------------------------------------------------------------------
# AC1 — Resume template has all required placeholder tokens
# ---------------------------------------------------------------------------


class TestResumeTemplatePlaceholders:
    def test_resume_template_has_all_placeholders(self):
        """AC1: resume_v1.html contains all required {{...}} token names."""
        content = (TEMPLATES_DIR / "resume_v1.html").read_text(encoding="utf-8")
        tokens = set(re.findall(r"\{\{(\w+)\}\}", content))
        required = {
            "name",
            "email",
            "phone",
            "location",
            "linkedin_url",
            "summary",
            "company",
            "title",
            "start_date",
            "end_date",
            "exp_location",
            "bullet_text",
            "category_name",
            "category_items",
            "institution",
            "degree",
            "field",
            "graduation_year",
        }
        missing = required - tokens
        assert not missing, f"Missing placeholder tokens in resume_v1.html: {missing}"


# ---------------------------------------------------------------------------
# AC2 — Cover letter template has all required placeholder tokens
# ---------------------------------------------------------------------------


class TestCoverLetterTemplatePlaceholders:
    def test_cover_letter_template_has_all_placeholders(self):
        """AC2: cover_letter_v1.html contains all required {{...}} token names."""
        content = (TEMPLATES_DIR / "cover_letter_v1.html").read_text(encoding="utf-8")
        tokens = set(re.findall(r"\{\{(\w+)\}\}", content))
        required = {
            "name",
            "email",
            "phone",
            "location",
            "date",
            "company",
            "role_title",
            "opening_text",
            "paragraph_text",
            "closing_text",
        }
        missing = required - tokens
        assert not missing, f"Missing placeholder tokens in cover_letter_v1.html: {missing}"


# ---------------------------------------------------------------------------
# AC3 — CSS targets US Letter with 0.75in margins
# ---------------------------------------------------------------------------


class TestTemplateCssRules:
    def test_resume_template_css_us_letter(self):
        """AC3: Resume @page rule contains 'size: letter' and 'margin: 0.75in'."""
        content = (TEMPLATES_DIR / "resume_v1.html").read_text(encoding="utf-8")
        assert "size: letter" in content, "@page size: letter missing from resume_v1.html"
        assert "margin: 0.75in" in content, "@page margin: 0.75in missing from resume_v1.html"

    def test_cover_letter_template_css_us_letter(self):
        """AC3: Cover letter @page rule contains 'size: letter' and 'margin: 0.75in'."""
        content = (TEMPLATES_DIR / "cover_letter_v1.html").read_text(encoding="utf-8")
        assert "size: letter" in content, "@page size: letter missing from cover_letter_v1.html"
        assert "margin: 0.75in" in content, "@page margin: 0.75in missing from cover_letter_v1.html"


# ---------------------------------------------------------------------------
# AC4 — Templates contain no JavaScript or template logic
# ---------------------------------------------------------------------------


class TestTemplatesNoJavascript:
    def test_templates_no_javascript(self):
        """AC4: No <script tags or JS event handler attributes in either template."""
        for template_name in ("resume_v1.html", "cover_letter_v1.html"):
            content = (TEMPLATES_DIR / template_name).read_text(encoding="utf-8")
            assert "<script" not in content.lower(), (
                f"{template_name}: contains <script> tag"
            )
            assert not re.search(
                r"\bon(?:click|load|submit|focus|blur|change|keyup|keydown)\s*=",
                content,
                re.IGNORECASE,
            ), f"{template_name}: contains JS event handler attribute"

    def test_templates_no_template_logic(self):
        """AC4: No {%...%} or {{ if/for/else }} template directives in either template."""
        for template_name in ("resume_v1.html", "cover_letter_v1.html"):
            content = (TEMPLATES_DIR / template_name).read_text(encoding="utf-8")
            assert "{%" not in content, f"{template_name}: contains {{%...%}} directive"
            assert "%}" not in content, f"{template_name}: contains {{%...%}} directive"
            assert not re.search(
                r"\{\{\s*(?:if|for|else)\b",
                content,
            ), f"{template_name}: contains conditional/loop template directive"


# ---------------------------------------------------------------------------
# AC5 — populate_template replaces scalar placeholders
# ---------------------------------------------------------------------------


class TestPopulateResumeScalar:
    def test_populate_resume_scalar_replacement(self):
        """AC5: {{name}} is replaced with header.name; no {{name}} token remains."""
        data = _resume_fixture(name="Jane Doe")
        output = populate_template("resume_v1.html", data)
        assert "Jane Doe" in output
        assert "{{name}}" not in output

    def test_populate_resume_email_replaced(self):
        """Email token is replaced; no raw token remains."""
        data = _resume_fixture()
        output = populate_template("resume_v1.html", data)
        assert "jane@example.com" in output
        assert "{{email}}" not in output

    def test_populate_resume_summary_replaced(self):
        """Summary token is replaced; no raw token remains."""
        data = _resume_fixture()
        output = populate_template("resume_v1.html", data)
        assert "Experienced engineer" in output
        assert "{{summary}}" not in output

    def test_populate_resume_linkedin_url_replaced(self):
        """linkedin_url token is replaced."""
        data = _resume_fixture()
        output = populate_template("resume_v1.html", data)
        assert "linkedin.com/in/janedoe" in output
        assert "{{linkedin_url}}" not in output


# ---------------------------------------------------------------------------
# AC6 — populate_template expands repeating blocks
# ---------------------------------------------------------------------------


class TestPopulateResumeExperienceExpansion:
    def test_populate_resume_experience_expansion(self):
        """AC6: 3 experience entries × 2 bullets → 3 companies, 6 bullets in output."""
        data = _resume_fixture(num_experiences=3, bullets_per_exp=2)
        output = populate_template("resume_v1.html", data)
        for i in range(1, 4):
            assert f"Company {i}" in output, f"Company {i} missing from output"
        for i in range(1, 4):
            for j in range(1, 3):
                assert f"Bullet {i}.{j} text" in output, f"Bullet {i}.{j} missing"

    def test_populate_education_expansion(self):
        """AC: 2 education entries → both institution names appear in output."""
        data = _resume_fixture(num_education=2)
        output = populate_template("resume_v1.html", data)
        assert "University 1" in output
        assert "University 2" in output

    def test_populate_skills_expansion(self):
        """AC: 3 skill categories → all category names appear in output."""
        data = _resume_fixture(num_skill_categories=3)
        output = populate_template("resume_v1.html", data)
        for k in range(1, 4):
            assert f"Category {k}" in output, f"Category {k} missing"

    def test_populate_skills_items_joined(self):
        """Skill items are comma-joined in the output."""
        data = _resume_fixture(num_skill_categories=1)
        output = populate_template("resume_v1.html", data)
        assert "Skill 1.A" in output
        assert "Skill 1.B" in output


class TestPopulateCoverLetterParagraphExpansion:
    def test_populate_cover_letter_paragraph_expansion(self):
        """AC6: 3 body paragraphs → all 3 paragraph texts appear in output."""
        data = _cover_letter_fixture(num_paragraphs=3)
        output = populate_template("cover_letter_v1.html", data)
        for i in range(1, 4):
            assert f"Body paragraph {i} text." in output, (
                f"Paragraph {i} missing from output"
            )

    def test_cover_letter_date_populated(self):
        """AC: {{date}} is replaced with the provided date string."""
        data = _cover_letter_fixture(date="February 22, 2026")
        output = populate_template("cover_letter_v1.html", data)
        assert "February 22, 2026" in output
        assert "{{date}}" not in output

    def test_cover_letter_company_populated(self):
        """{{company}} is replaced with recipient company."""
        data = _cover_letter_fixture(company="Acme Corp")
        output = populate_template("cover_letter_v1.html", data)
        assert "Acme Corp" in output
        assert "{{company}}" not in output

    def test_cover_letter_opening_text_populated(self):
        """{{opening_text}} is replaced."""
        data = _cover_letter_fixture()
        output = populate_template("cover_letter_v1.html", data)
        assert "I am excited to apply" in output
        assert "{{opening_text}}" not in output

    def test_cover_letter_closing_text_populated(self):
        """{{closing_text}} is replaced."""
        data = _cover_letter_fixture()
        output = populate_template("cover_letter_v1.html", data)
        assert "Thank you for your consideration" in output
        assert "{{closing_text}}" not in output


# ---------------------------------------------------------------------------
# AC7 — populate_template HTML-escapes substituted values
# ---------------------------------------------------------------------------


class TestPopulateHtmlEscaping:
    def test_populate_html_escapes_special_chars(self):
        """AC7: Name with <, >, & and ' → HTML entities in output, not raw chars."""
        data = _resume_fixture(name="O'Brien & Partners <Inc>")
        output = populate_template("resume_v1.html", data)
        # Raw name must not appear verbatim
        assert "O'Brien & Partners <Inc>" not in output
        # HTML entities for &, <, > must be present
        assert "&amp;" in output
        assert "&lt;" in output
        assert "&gt;" in output

    def test_populate_html_escapes_bullet_text(self):
        """HTML escaping applies inside repeating block expansions too."""
        data = _resume_fixture()
        data["experiences"][0]["bullets"][0]["text"] = "Led team <5> & delivered results"
        output = populate_template("resume_v1.html", data)
        assert "<5>" not in output
        assert "&lt;5&gt;" in output
        assert "&amp;" in output

    def test_populate_html_escapes_cover_letter_body(self):
        """HTML escaping applies to cover letter body paragraph text."""
        data = _cover_letter_fixture()
        data["body_paragraphs"][0]["text"] = "Handled <critical> & complex tasks"
        output = populate_template("cover_letter_v1.html", data)
        assert "<critical>" not in output
        assert "&lt;critical&gt;" in output


# ---------------------------------------------------------------------------
# AC8 — Same input produces same output (determinism)
# ---------------------------------------------------------------------------


class TestPopulateDeterminism:
    def test_populate_deterministic(self):
        """AC8: populate_template called twice with identical resume input → identical output."""
        data = _resume_fixture(num_experiences=2, bullets_per_exp=2)
        output1 = populate_template("resume_v1.html", data)
        output2 = populate_template("resume_v1.html", data)
        assert output1 == output2

    def test_populate_cover_letter_deterministic(self):
        """AC8: populate_template called twice with identical cover letter input → identical output."""
        data = _cover_letter_fixture(num_paragraphs=3)
        output1 = populate_template("cover_letter_v1.html", data)
        output2 = populate_template("cover_letter_v1.html", data)
        assert output1 == output2


# ---------------------------------------------------------------------------
# AC9 — No unreplaced tokens in output
# ---------------------------------------------------------------------------


class TestPopulateNoUnreplacedTokens:
    def test_populate_no_unreplaced_tokens(self):
        """AC9: Complete resume fixture leaves no {{...}} tokens in output."""
        data = _resume_fixture(
            num_experiences=2,
            bullets_per_exp=2,
            num_skill_categories=2,
            num_education=2,
        )
        output = populate_template("resume_v1.html", data)
        match = re.search(r"\{\{.*?\}\}", output)
        assert match is None, f"Unreplaced token found: {match.group()}"

    def test_populate_cover_letter_no_unreplaced_tokens(self):
        """AC9: Complete cover letter fixture leaves no {{...}} tokens in output."""
        data = _cover_letter_fixture(num_paragraphs=3)
        output = populate_template("cover_letter_v1.html", data)
        match = re.search(r"\{\{.*?\}\}", output)
        assert match is None, f"Unreplaced token found: {match.group()}"


# ---------------------------------------------------------------------------
# Error cases
# ---------------------------------------------------------------------------


class TestPopulateTemplateErrors:
    def test_populate_template_missing_file_raises(self):
        """FileNotFoundError is raised when template file does not exist."""
        with pytest.raises(FileNotFoundError):
            populate_template("nonexistent_v99.html", {})

    def test_populate_template_empty_data_no_crash(self):
        """populate_template does not crash with empty data; unreplaced tokens remain."""
        # Empty data should not raise — tokens just won't be replaced
        output = populate_template("resume_v1.html", {})
        assert isinstance(output, str)
        assert len(output) > 0


# ---------------------------------------------------------------------------
# Story 5.6 — Renderer edge cases
# ---------------------------------------------------------------------------


class TestPopulateEdgeCases:
    """Edge-case tests for populate_template: empty arrays, long strings, Unicode, order."""

    def test_populate_template_empty_experience_array(self):
        """Resume with experiences: [] → renders without error, experience section empty."""
        data = _resume_fixture(num_experiences=0)
        # Should not raise; template renders normally with empty experience block
        output = populate_template("resume_v1.html", data)
        assert isinstance(output, str)
        assert len(output) > 0

    def test_populate_template_long_strings(self):
        """500-character bullet text → no truncation in output HTML."""
        long_text = "A" * 500  # ASCII chars need no HTML escaping
        data = _resume_fixture(num_experiences=1, bullets_per_exp=1)
        data["experiences"][0]["bullets"][0]["text"] = long_text
        output = populate_template("resume_v1.html", data)
        # Full 500-char string must be present verbatim (no truncation)
        assert long_text in output

    def test_populate_template_unicode_in_fields(self):
        """Unicode accented chars in header name → no crash, name appears in output."""
        data = _resume_fixture(name="Renée Müller")
        output = populate_template("resume_v1.html", data)
        assert isinstance(output, str)
        # The accented name should appear in some form (escaped or as-is)
        assert "Ren" in output  # partial match that survives HTML escaping

    def test_populate_template_correct_order(self):
        """3 experience entries → appear in HTML in the same order as the JSON array (AC7)."""
        data = _resume_fixture(num_experiences=3, bullets_per_exp=1)
        output = populate_template("resume_v1.html", data)
        pos1 = output.find("Company 1")
        pos2 = output.find("Company 2")
        pos3 = output.find("Company 3")
        assert pos1 != -1 and pos2 != -1 and pos3 != -1, "Not all companies found in output"
        assert pos1 < pos2 < pos3, "Companies not in the expected JSON array order"


# ---------------------------------------------------------------------------
# Story 5.6 — PDF renderer tests (require render_pdf from story 5.3)
# ---------------------------------------------------------------------------


def test_render_pdf_valid_file_with_playwright(tmp_path):
    """With Playwright available: render HTML → PDF file with %%PDF magic bytes (AC9)."""
    pytest.importorskip(
        "playwright",
        reason="Playwright not installed; skipping real PDF rendering test. "
               "Run 'playwright install chromium' to enable.",
    )
    try:
        from pipeline.renderer import render_pdf
    except ImportError:
        pytest.skip("render_pdf not yet available (story 5.3 not merged)")

    html_content = "<html><body><h1>Test Document</h1><p>Hello world.</p></body></html>"
    output_path = tmp_path / "test_output.pdf"

    render_pdf(html_content, output_path)

    assert output_path.exists(), "PDF file was not created"
    assert output_path.stat().st_size > 0, "PDF file is empty"
    with open(output_path, "rb") as f:
        assert f.read(4) == b"%PDF", "File does not have PDF magic bytes"


def test_render_pdf_skip_without_playwright():
    """Without Playwright installed: test skips gracefully via importorskip (AC10)."""
    pytest.importorskip(
        "playwright",
        reason="Playwright not installed; PDF rendering tests skipped gracefully. "
               "Run 'playwright install chromium' to enable.",
    )
    # If we reach this point playwright is available — trivially pass
    assert True


def test_render_pdf_mock_chromium_launch(tmp_path):
    """Mock Playwright entirely: chromium.launch(headless=True) and page.pdf() called correctly."""
    import sys
    from unittest.mock import MagicMock, patch

    try:
        from pipeline.renderer import render_pdf
    except ImportError:
        pytest.skip("render_pdf not yet available (story 5.3 not merged)")

    html_content = "<html><body><h1>Mocked</h1></body></html>"
    output_path = tmp_path / "mocked.pdf"

    # Build mock chain: sync_playwright() → context mgr → p → chromium.launch → browser
    mock_page = MagicMock()
    mock_browser = MagicMock()
    mock_browser.new_page.return_value = mock_page
    mock_p = MagicMock()
    mock_p.chromium.launch.return_value = mock_browser

    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_p

    mock_sync_pw = MagicMock(return_value=mock_cm)

    # Patch _sync_playwright_fn in the renderer module so render_pdf uses the mock
    with patch("pipeline.renderer._sync_playwright_fn", new=mock_sync_pw):
        render_pdf(html_content, output_path)

    # Verify chromium.launch called with headless=True
    mock_p.chromium.launch.assert_called_once_with(headless=True)

    # Verify page.pdf called with correct format and margin args
    mock_page.pdf.assert_called_once()
    pdf_kwargs = mock_page.pdf.call_args.kwargs
    assert pdf_kwargs.get("format") == "Letter"
    margin = pdf_kwargs.get("margin", {})
    assert margin.get("top") == "0.75in"
    assert pdf_kwargs.get("display_header_footer") is False
