"""Tests for test fixtures (Story 4.1).

Validates mock LinkedIn HTML, sample documents, claude shim,
and fixture package imports.
"""

import json
import subprocess
import sys

import pdfplumber
import pytest
from bs4 import BeautifulSoup

from tests.fixtures import (
    CLAUDE_SHIM_PATH,
    FIXTURE_DIR,
    LINKEDIN_MOCK_PATH,
    SAMPLE_COVER_PATH,
    SAMPLE_PLAIN_PATH,
    SAMPLE_RESUME_PATH,
)

# --- Selectors (mirrored from extension/src/selectors.ts) ---

JOB_TITLE = ".job-details-jobs-unified-top-card__job-title h1"
COMPANY_NAME = ".job-details-jobs-unified-top-card__company-name a"
JOB_LOCATION = ".job-details-jobs-unified-top-card__primary-description-container .tvm__text"
JD_BODY = ".jobs-description__content .jobs-box__html-content"


# --- Mock LinkedIn HTML Tests ---

class TestLinkedInMockHTML:
    @pytest.fixture(autouse=True)
    def _load_html(self):
        html = LINKEDIN_MOCK_PATH.read_text(encoding="utf-8")
        self.soup = BeautifulSoup(html, "html.parser")

    def test_linkedin_mock_has_job_title_element(self):
        elements = self.soup.select(JOB_TITLE)
        assert len(elements) == 1
        assert elements[0].get_text(strip=True) == "Senior Software Engineer"

    def test_linkedin_mock_has_company_element(self):
        elements = self.soup.select(COMPANY_NAME)
        assert len(elements) == 1
        assert elements[0].get_text(strip=True) == "Acme Corp"

    def test_linkedin_mock_has_location_element(self):
        elements = self.soup.select(JOB_LOCATION)
        assert len(elements) == 1
        assert elements[0].get_text(strip=True) == "San Francisco, CA (Remote)"

    def test_linkedin_mock_has_jd_body_element(self):
        elements = self.soup.select(JD_BODY)
        assert len(elements) == 1
        text = elements[0].get_text()
        assert len(text.strip()) > 0
        # Multi-line: check for bullets
        assert "Design and implement RESTful APIs" in text


# --- Sample PDF Tests ---

class TestSamplePDF:
    def test_sample_pdf_is_valid_pdf(self):
        with pdfplumber.open(SAMPLE_RESUME_PATH) as pdf:
            assert len(pdf.pages) == 2
            # Extraction should not error
            for page in pdf.pages:
                text = page.extract_text()
                assert text is not None

    def test_sample_pdf_has_known_content(self):
        with pdfplumber.open(SAMPLE_RESUME_PATH) as pdf:
            full_text = "\f".join(
                page.extract_text() or "" for page in pdf.pages
            )
            assert "Senior Software Engineer" in full_text
            assert "Increased throughput by 40%" in full_text
            # Page boundary delimiter
            assert "\f" in full_text


# --- Sample DOCX Tests ---

class TestSampleDOCX:
    def test_sample_docx_is_valid_docx(self):
        import docx

        doc = docx.Document(str(SAMPLE_COVER_PATH))
        # At least 3 paragraphs (spec says 3 paragraphs + bullets)
        assert len(doc.paragraphs) >= 3

    def test_sample_docx_has_boilerplate(self):
        import docx

        doc = docx.Document(str(SAMPLE_COVER_PATH))
        full_text = "\n".join(p.text for p in doc.paragraphs)
        assert "I am writing to express my interest in the position" in full_text

    def test_sample_docx_has_bullet_items(self):
        import docx

        doc = docx.Document(str(SAMPLE_COVER_PATH))
        bullet_paragraphs = [
            p for p in doc.paragraphs if p.style.name == "List Bullet"
        ]
        assert len(bullet_paragraphs) >= 1


# --- Sample TXT Tests ---

class TestSampleTXT:
    def test_sample_txt_is_utf8(self):
        text = SAMPLE_PLAIN_PATH.read_text(encoding="utf-8")
        assert len(text) > 0
        # Contains UTF-8 characters (the em dash in résumé)
        assert "résumé" in text


# --- Claude Shim Tests ---

class TestClaudeShim:
    def _run_shim(self, prompt: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(CLAUDE_SHIM_PATH), "-p", prompt],
            capture_output=True,
            text=True,
            timeout=10,
        )

    def test_claude_shim_valid_response(self):
        result = self._run_shim("Extract atoms from this segment about engineering")
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert "segment_id" in data
        assert "candidates" in data
        assert len(data["candidates"]) > 0
        candidate = data["candidates"][0]
        assert "atom_type" in candidate
        assert "text_canonical" in candidate
        assert "evidence_refs" in candidate
        assert len(candidate["text_canonical"]) > 0
        assert len(candidate["evidence_refs"]) > 0

    def test_claude_shim_invalid_response(self):
        result = self._run_shim("__TEST_INVALID__")
        assert result.returncode == 0
        with pytest.raises(json.JSONDecodeError):
            json.loads(result.stdout)

    def test_claude_shim_empty_fields_response(self):
        result = self._run_shim("__TEST_EMPTY_FIELDS__")
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert data["segment_id"] == ""
        assert data["candidates"][0]["text_canonical"] == ""


# --- Fixture Path Tests ---

class TestFixturePaths:
    def test_fixture_paths_exist(self):
        assert FIXTURE_DIR.is_dir()
        assert LINKEDIN_MOCK_PATH.exists()
        assert SAMPLE_RESUME_PATH.exists()
        assert SAMPLE_COVER_PATH.exists()
        assert SAMPLE_PLAIN_PATH.exists()
        assert CLAUDE_SHIM_PATH.exists()

    def test_fixture_dir_is_absolute(self):
        assert FIXTURE_DIR.is_absolute()
