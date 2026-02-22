"""HTML template renderer for resume and cover letter documents.

Performs deterministic token replacement and repeating block expansion,
producing fully populated HTML strings ready for PDF conversion.

Also provides ``render_pdf()`` for converting populated HTML to PDF via
Playwright headless Chromium (requires the ``playwright`` package and a
Chromium browser binary installed via ``playwright install chromium``).

No template engine dependencies — pure Python string manipulation with
HTML escaping for injection safety.
"""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

from pipeline.config import Settings

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"

# ---------------------------------------------------------------------------
# Playwright lazy import — None when not installed
# ---------------------------------------------------------------------------

try:
    from playwright.sync_api import sync_playwright as _sync_playwright_fn
except ImportError:  # pragma: no cover
    _sync_playwright_fn = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Public exception
# ---------------------------------------------------------------------------


class RendererError(Exception):
    """Raised when PDF rendering fails."""


def _escape(value: Any) -> str:
    """HTML-escape a value, converting special characters to entities.

    Escapes &, <, >, " and ' to prevent injection via substituted values.
    """
    s = html.escape(str(value), quote=True)
    # html.escape does not escape single quotes by default even with quote=True
    # (it only escapes double quotes). Escape them explicitly for safety.
    s = s.replace("'", "&#x27;")
    return s


def _replace_tokens(fragment: str, tokens: dict[str, str]) -> str:
    """Replace {{key}} placeholders in *fragment* with HTML-escaped values.

    Args:
        fragment: HTML string containing zero or more {{key}} tokens.
        tokens: Mapping of token names to raw (unescaped) substitution values.

    Returns:
        Fragment with all matching tokens replaced.
    """
    for key, value in tokens.items():
        fragment = fragment.replace("{{" + key + "}}", _escape(value))
    return fragment


def _expand_block(
    html_content: str,
    block_name: str,
    items: list[dict],
    extractor: Any,
) -> str:
    """Find a named repeating block and expand it for each item in *items*.

    Repeating blocks are delimited by HTML comments::

        <!-- BEGIN:block_name -->
        ...fragment with {{tokens}}...
        <!-- END:block_name -->

    The entire delimited region (including markers) is replaced with the
    fragment duplicated and populated for each item. If *items* is empty the
    region is removed entirely.

    Args:
        html_content: Full HTML string to search.
        block_name: Name matching the BEGIN/END comment markers.
        items: List of dicts, one per repetition.
        extractor: Callable(fragment, item) -> populated_fragment_str.

    Returns:
        HTML with the named block expanded.
    """
    pattern = re.compile(
        rf"<!-- BEGIN:{re.escape(block_name)} -->(.*?)<!-- END:{re.escape(block_name)} -->",
        re.DOTALL,
    )

    def replacer(match: re.Match) -> str:
        fragment = match.group(1)
        if not items:
            return ""
        return "".join(extractor(fragment, item) for item in items)

    return pattern.sub(replacer, html_content)


def _render_resume(html_content: str, data: dict) -> str:
    """Populate a resume template from a ResumeJSON-compatible data dict.

    Expected data structure (mirrors ResumeJSON.model_dump())::

        {
            "header": {"name": ..., "email": ..., "phone": ...,
                       "location": ..., "linkedin_url": ...},
            "summary": {"text": ...},
            "experiences": [
                {
                    "company": ..., "title": ...,
                    "start_date": ..., "end_date": ..., "location": ...,
                    "bullets": [{"text": ...}, ...]
                }, ...
            ],
            "skills": {"categories": [{"category": ..., "skills": [...]}, ...]},
            "education": [
                {"institution": ..., "degree": ...,
                 "field_of_study": ..., "graduation_year": ...}, ...
            ],
        }
    """
    header = data.get("header", {})
    summary_section = data.get("summary", {})

    # --- Expand experience blocks (with nested bullet blocks) ---------------

    def bullet_extractor(bfrag: str, bullet: dict) -> str:
        return _replace_tokens(bfrag, {"bullet_text": bullet.get("text", "")})

    def experience_extractor(fragment: str, exp: dict) -> str:
        # Inner pass: expand nested bullet block first
        fragment = _expand_block(
            fragment, "bullet", exp.get("bullets", []), bullet_extractor
        )
        # Outer pass: replace experience-level scalar tokens
        return _replace_tokens(
            fragment,
            {
                "company": exp.get("company", ""),
                "title": exp.get("title", ""),
                "start_date": exp.get("start_date", ""),
                "end_date": exp.get("end_date", "Present"),
                "exp_location": exp.get("location", ""),
            },
        )

    html_content = _expand_block(
        html_content,
        "experience",
        data.get("experiences", []),
        experience_extractor,
    )

    # --- Expand skill_category blocks ----------------------------------------

    def skill_extractor(fragment: str, cat: dict) -> str:
        return _replace_tokens(
            fragment,
            {
                "category_name": cat.get("category", ""),
                "category_items": ", ".join(cat.get("skills", [])),
            },
        )

    html_content = _expand_block(
        html_content,
        "skill_category",
        data.get("skills", {}).get("categories", []),
        skill_extractor,
    )

    # --- Expand education blocks ---------------------------------------------

    def education_extractor(fragment: str, edu: dict) -> str:
        return _replace_tokens(
            fragment,
            {
                "institution": edu.get("institution", ""),
                "degree": edu.get("degree", ""),
                "field": edu.get("field_of_study", ""),
                "graduation_year": edu.get("graduation_year", ""),
            },
        )

    html_content = _expand_block(
        html_content,
        "education",
        data.get("education", []),
        education_extractor,
    )

    # --- Replace top-level scalar tokens ------------------------------------

    html_content = _replace_tokens(
        html_content,
        {
            "name": header.get("name", ""),
            "email": header.get("email", ""),
            "phone": header.get("phone", ""),
            "location": header.get("location", ""),
            "linkedin_url": header.get("linkedin_url", ""),
            "summary": summary_section.get("text", ""),
        },
    )

    return html_content


def _render_cover_letter(html_content: str, data: dict) -> str:
    """Populate a cover letter template from a CoverLetterJSON-compatible data dict.

    Expected data structure (mirrors CoverLetterJSON.model_dump() plus
    optional top-level sender fields)::

        {
            # Sender / context fields (top-level, caller-supplied)
            "name": ...,
            "email": ...,
            "phone": ...,
            "location": ...,
            "date": ...,
            "role_title": ...,
            # CoverLetterJSON model fields
            "recipient": {"company": ..., "name": ..., "title": ...},
            "opening": {"text": ...},
            "body_paragraphs": [{"text": ...}, ...],
            "closing": {"text": ...},
        }
    """
    recipient = data.get("recipient", {})
    opening = data.get("opening", {})
    closing = data.get("closing", {})

    # --- Expand body paragraph blocks ----------------------------------------

    def paragraph_extractor(fragment: str, para: dict) -> str:
        return _replace_tokens(
            fragment,
            {"paragraph_text": para.get("text", "")},
        )

    html_content = _expand_block(
        html_content,
        "paragraph",
        data.get("body_paragraphs", []),
        paragraph_extractor,
    )

    # --- Replace scalar tokens -----------------------------------------------

    html_content = _replace_tokens(
        html_content,
        {
            "name": data.get("name", ""),
            "email": data.get("email", ""),
            "phone": data.get("phone", ""),
            "location": data.get("location", ""),
            "date": data.get("date", ""),
            "company": recipient.get("company", ""),
            "role_title": data.get("role_title", ""),
            "opening_text": opening.get("text", ""),
            "closing_text": closing.get("text", ""),
        },
    )

    return html_content


def populate_template(template_name: str, data_dict: dict) -> str:
    """Load an HTML template and populate all placeholders from *data_dict*.

    Handles:

    - Scalar token replacement: ``{{key}}`` → HTML-escaped string value.
    - Repeating block expansion: ``<!-- BEGIN:name -->...<!-- END:name -->``
      blocks are duplicated for each item in the corresponding JSON array.
    - HTML escaping: all substituted values are escaped to prevent injection.

    Template routing is based on the filename:

    - ``resume_*.html`` → uses ResumeJSON-compatible dict schema.
    - ``cover_letter_*.html`` → uses CoverLetterJSON-compatible dict schema
      (plus optional top-level sender fields).

    Args:
        template_name: Filename of the template (e.g. ``resume_v1.html``) in
            the ``/templates/`` directory relative to the repo root.
        data_dict: Structured dict matching the template's expected schema.

    Returns:
        Fully populated HTML string. Identical inputs always produce identical
        outputs (deterministic).

    Raises:
        FileNotFoundError: If *template_name* is not found in ``/templates/``.
    """
    path = TEMPLATES_DIR / template_name
    if not path.is_file():
        raise FileNotFoundError(
            f"Template not found: {path}"
        )

    html_content = path.read_text(encoding="utf-8")

    if "resume" in template_name:
        return _render_resume(html_content, data_dict)
    elif "cover_letter" in template_name:
        return _render_cover_letter(html_content, data_dict)
    else:
        # Generic fallback: scalar replacement only from flat dict
        return _replace_tokens(
            html_content, {k: str(v) for k, v in data_dict.items()}
        )


def render_pdf(
    html_content: str | None,
    output_path: str | Path,
    settings: Settings | None = None,
) -> str:
    """Render an HTML string to a PDF file using Playwright headless Chromium.

    Uses US Letter format (8.5 × 11 in) with configurable margins.  Requires
    the ``playwright`` Python package and a Chromium binary installed via
    ``playwright install chromium``.

    Args:
        html_content: Fully populated HTML string to render.
        output_path: Destination path for the output PDF file.
        settings: Optional ``Settings`` instance for margin configuration.
            Margins default to ``"0.75in"`` on all sides.

    Returns:
        Absolute path of the written PDF file as a ``str``.

    Raises:
        RendererError: If *html_content* is empty or ``None``, if Playwright
            is not installed, or if Chromium PDF generation fails.
    """
    if not html_content:
        raise RendererError("HTML content is empty or None; cannot render PDF")

    if settings is None:
        settings = Settings()

    output_path = Path(output_path)

    if _sync_playwright_fn is None:
        raise RendererError(
            "Playwright is not installed. Run: playwright install chromium"
        )

    margin = {
        "top": getattr(settings, "render_margin_top", "0.75in"),
        "right": getattr(settings, "render_margin_right", "0.75in"),
        "bottom": getattr(settings, "render_margin_bottom", "0.75in"),
        "left": getattr(settings, "render_margin_left", "0.75in"),
    }

    try:
        with _sync_playwright_fn() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.set_content(html_content, wait_until="load")
                page.pdf(
                    path=str(output_path),
                    format="Letter",
                    margin=margin,
                    display_header_footer=False,
                    print_background=True,
                )
            finally:
                browser.close()
    except RendererError:
        raise
    except Exception as exc:
        raise RendererError(f"PDF rendering failed: {exc}") from exc

    return str(output_path.resolve())


def render_resume_pdf(
    resume_json: dict,
    settings: Settings | None = None,
) -> tuple[str, str]:
    """Render a resume JSON dict to HTML and PDF.

    Convenience wrapper: populates the resume template, saves the HTML,
    then renders to PDF via Playwright headless Chromium.

    Args:
        resume_json: ResumeJSON-compatible dict.
        settings: Optional Settings instance.

    Returns:
        Tuple of (html_path, pdf_path) as strings.
    """
    import tempfile

    if settings is None:
        settings = Settings()

    html_content = populate_template("resume_v1.html", resume_json)

    html_dir = Path(tempfile.mkdtemp(prefix="carer_resume_"))
    html_path = html_dir / "resume.html"
    html_path.write_text(html_content, encoding="utf-8")

    pdf_path = html_dir / "resume.pdf"
    render_pdf(html_content, pdf_path, settings)

    return str(html_path), str(pdf_path)


def render_cover_letter_pdf(
    cover_letter_json: dict,
    settings: Settings | None = None,
) -> tuple[str, str]:
    """Render a cover letter JSON dict to HTML and PDF.

    Convenience wrapper: populates the cover letter template, saves the HTML,
    then renders to PDF via Playwright headless Chromium.

    Args:
        cover_letter_json: CoverLetterJSON-compatible dict.
        settings: Optional Settings instance.

    Returns:
        Tuple of (html_path, pdf_path) as strings.
    """
    import tempfile

    if settings is None:
        settings = Settings()

    html_content = populate_template("cover_letter_v1.html", cover_letter_json)

    html_dir = Path(tempfile.mkdtemp(prefix="carer_cl_"))
    html_path = html_dir / "cover_letter.html"
    html_path.write_text(html_content, encoding="utf-8")

    pdf_path = html_dir / "cover_letter.pdf"
    render_pdf(html_content, pdf_path, settings)

    return str(html_path), str(pdf_path)
