"""Test fixtures package — path constants and helpers for loading fixtures."""

from pathlib import Path

FIXTURE_DIR: Path = Path(__file__).resolve().parent

LINKEDIN_MOCK_PATH: Path = FIXTURE_DIR / "linkedin_mock.html"
SAMPLE_RESUME_PATH: Path = FIXTURE_DIR / "sample_resume.pdf"
SAMPLE_COVER_PATH: Path = FIXTURE_DIR / "sample_cover.docx"
SAMPLE_PLAIN_PATH: Path = FIXTURE_DIR / "sample_plain.txt"
CLAUDE_SHIM_PATH: Path = FIXTURE_DIR / "claude_shim.py"
