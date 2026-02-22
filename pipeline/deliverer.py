"""File deliverer for versioned pipeline outputs (Module F — Deliverer).

Delivers generated PDFs and all run artifacts to a deterministic,
human-browsable directory structure:

    {delivery_base}/{company_slug}/{role_slug}/{YYYY-MM-DD}/

Versioning: if the target date directory already exists (same company + role +
same calendar day), appends _v2, _v3, etc. until a free slot is found.

Six files are written per delivery:
    resume.pdf, cover_letter.pdf, resume.json, cover_letter.json,
    lint_report.json, run_summary.md

On success the database is updated:
    - run_outputs row upserted with all paths and serialised JSON
    - runs.status set to 'success', runs.ended_at set to now

On failure no partial output is left on disk (best-effort cleanup) and
runs.status is NOT set to success.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pipeline.config import Settings
from pipeline.models.lint import LintResult

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Public exception
# ---------------------------------------------------------------------------


class DeliveryError(Exception):
    """Raised when artifact delivery fails.

    Attributes:
        path: Delivery directory path where the error occurred.
        cause: Underlying OS or I/O exception, if any.
    """

    def __init__(
        self,
        message: str,
        *,
        path: str = "",
        cause: Exception | None = None,
    ) -> None:
        super().__init__(message)
        self.path = path
        self.cause = cause


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _slugify(text: str) -> str:
    """Convert a raw name to a filesystem-safe slug.

    Algorithm:
    1. Lowercase.
    2. Replace whitespace runs with a single underscore.
    3. Strip all characters that are not ``[a-z0-9_]``.
    4. Collapse consecutive underscores into one.
    5. Strip leading/trailing underscores.

    Examples::

        _slugify("Acme Corp")                  → "acme_corp"
        _slugify("O'Brien & Associates")        → "obrien_associates"
        _slugify("Senior Engineer (Remote)")    → "senior_engineer_remote"
        _slugify("  Acme   Corp  ")             → "acme_corp"
        _slugify("acme_corp")                   → "acme_corp"
        _slugify("Level 5 Engineer")            → "level_5_engineer"
    """
    text = text.lower()
    text = re.sub(r"\s+", "_", text)
    text = re.sub(r"[^a-z0-9_]", "", text)
    text = re.sub(r"_+", "_", text)
    return text.strip("_")


def _next_versioned_path(parent: Path, date_str: str) -> Path:
    """Return the next available versioned delivery directory path.

    Checks in order:
        parent / date_str           (base — no suffix, first run of the day)
        parent / f"{date_str}_v2"
        parent / f"{date_str}_v3"
        …

    Returns the first path that does *not* already exist.

    Args:
        parent: Parent directory (``{delivery_base}/{company_slug}/{role_slug}``).
        date_str: Date in ``YYYY-MM-DD`` format.

    Returns:
        Non-existing ``Path`` to use as the delivery directory.
    """
    base = parent / date_str
    if not base.exists():
        return base

    version = 2
    while True:
        candidate = parent / f"{date_str}_v{version}"
        if not candidate.exists():
            return candidate
        version += 1


def _write_run_summary(
    delivery_dir: Path,
    *,
    run_id: str,
    atoms: list[dict[str, Any]],
    keywords_covered: list[str],
    must_haves_coverage: dict[str, bool],
    lint_result: LintResult,
    prompt_versions: dict[str, str],
    model_versions: dict[str, str],
    template_versions: dict[str, str],
) -> None:
    """Write ``run_summary.md`` into *delivery_dir*.

    The file contains: run_id, delivery directory path, keyword coverage
    percentage, covered keywords, must-haves coverage per item, lint scores
    (with failures/warnings), all selected atoms (ID + 80-char preview), and
    prompt / model / template versions.

    Args:
        delivery_dir: The delivery directory (already created).
        run_id: UUID of the generation run.
        atoms: Selected atom dicts (must contain ``atom_id`` and
               ``text_canonical``).
        keywords_covered: JD keywords matched in the resume.
        must_haves_coverage: Mapping of must-have string → covered (bool).
        lint_result: ``LintResult`` produced by the linter.
        prompt_versions: Mapping of prompt name → version string.
        model_versions: Mapping of step name → model ID.
        template_versions: Mapping of template name → version string.
    """
    kw_pct = round(lint_result.scores.keyword_coverage * 100, 1)

    lines: list[str] = [
        "# Run Summary",
        "",
        f"**Run ID:** {run_id}",
        f"**Delivery Directory:** {delivery_dir}",
        "",
        "## Keyword Coverage",
        "",
        f"- Coverage: {kw_pct}%",
        f"- Keywords covered: {len(keywords_covered)}",
        "",
    ]

    if keywords_covered:
        lines += ["### Covered Keywords", ""]
        for kw in keywords_covered:
            lines.append(f"- {kw}")
        lines.append("")

    lines += [
        "## Must-Haves Coverage",
        "",
    ]
    for must_have, covered in must_haves_coverage.items():
        status = "covered" if covered else "uncovered"
        lines.append(f"- {must_have}: {status}")
    lines.append("")

    lines += [
        "## Lint Scores",
        "",
        f"- keyword_coverage: {lint_result.scores.keyword_coverage:.4f}",
        f"- quantification_rate: {lint_result.scores.quantification_rate:.4f}",
        f"- repetition_count: {lint_result.scores.repetition_count}",
        f"- estimated_resume_pages: {lint_result.scores.estimated_resume_pages:.2f}",
        f"- estimated_cover_letter_pages: {lint_result.scores.estimated_cover_letter_pages:.2f}",
        f"- readability_grade: {lint_result.scores.readability_grade:.2f}",
        f"- pass: {lint_result.pass_}",
        "",
    ]

    if lint_result.failures:
        lines += ["### Lint Failures", ""]
        for failure in lint_result.failures:
            lines.append(f"- {failure}")
        lines.append("")

    if lint_result.warnings:
        lines += ["### Lint Warnings", ""]
        for warning in lint_result.warnings:
            lines.append(f"- {warning}")
        lines.append("")

    lines += ["## Atoms Selected", ""]
    for atom in atoms:
        atom_id = atom.get("atom_id", "<unknown>")
        text = atom.get("text_canonical", "")
        preview = text[:80] + ("..." if len(text) > 80 else "")
        lines.append(f"- **{atom_id}**: {preview}")
    lines.append("")

    lines += ["## Versions", "", "### Prompt Versions", ""]
    for name, version in prompt_versions.items():
        lines.append(f"- {name}: {version}")
    lines.append("")

    lines += ["### Model Versions", ""]
    for name, version in model_versions.items():
        lines.append(f"- {name}: {version}")
    lines.append("")

    lines += ["### Template Versions", ""]
    for name, version in template_versions.items():
        lines.append(f"- {name}: {version}")
    lines.append("")

    (delivery_dir / "run_summary.md").write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def deliver(
    run_id: str,
    company: str,
    role: str,
    date_str: str,
    resume_pdf: bytes,
    cover_letter_pdf: bytes,
    resume_dict: dict[str, Any],
    cover_letter_dict: dict[str, Any],
    lint_result: LintResult,
    atoms: list[dict[str, Any]],
    keywords_covered: list[str],
    must_haves_coverage: dict[str, bool],
    prompt_versions: dict[str, str],
    model_versions: dict[str, str],
    template_versions: dict[str, str],
    db_conn: sqlite3.Connection,
    settings: Settings | None = None,
) -> str:
    """Deliver all run artifacts to a versioned directory and update the database.

    Delivery path::

        {delivery_base_path}/{company_slug}/{role_slug}/{date_str}/

    Where ``company_slug`` and ``role_slug`` are the slugified versions of the
    raw company and role strings. If the date directory already exists a
    ``_v2``, ``_v3``, … suffix is appended.

    Six files are written:
        ``resume.pdf``, ``cover_letter.pdf``, ``resume.json``,
        ``cover_letter.json``, ``lint_report.json``, ``run_summary.md``

    On success the database is updated atomically:
        - ``run_outputs``: upserted with paths and serialised JSON content.
        - ``runs.status``: set to ``"success"``.
        - ``runs.ended_at``: set to current UTC timestamp.

    On any file-write failure the partially written directory is removed
    (best effort) and ``DeliveryError`` is raised without touching the DB.

    Args:
        run_id: UUID of the generation run.
        company: Raw company name (will be slugified).
        role: Raw role title (will be slugified).
        date_str: Calendar date string in ``YYYY-MM-DD`` format.
        resume_pdf: Rendered resume PDF as raw bytes.
        cover_letter_pdf: Rendered cover letter PDF as raw bytes.
        resume_dict: Composed resume JSON dict (Module E output).
        cover_letter_dict: Composed cover letter JSON dict.
        lint_result: ``LintResult`` from the linter (Module F).
        atoms: Selected atom dicts (must include ``atom_id`` and
               ``text_canonical`` for run_summary).
        keywords_covered: JD keywords matched in the resume text.
        must_haves_coverage: Mapping of must-have requirement string → bool
            (True = covered, False = not covered in output).
        prompt_versions: Mapping of prompt name → version hash/string.
        model_versions: Mapping of pipeline step → model identifier.
        template_versions: Mapping of template name → version string.
        db_conn: Open ``sqlite3.Connection`` to use for DB updates.
        settings: Optional ``Settings`` instance; defaults to ``Settings()``
            when ``None``.

    Returns:
        Absolute path of the delivery directory as a ``str``.

    Raises:
        DeliveryError: If the delivery directory cannot be created, or if any
            file write fails.  Partial output is cleaned up on failure and
            the run status is NOT set to success.
    """
    if settings is None:
        settings = Settings()

    base_path = Path(settings.delivery_base_path).expanduser()
    company_slug = _slugify(company)
    role_slug = _slugify(role)
    parent_dir = base_path / company_slug / role_slug
    delivery_dir = _next_versioned_path(parent_dir, date_str)

    # --- Create delivery directory -------------------------------------------
    try:
        delivery_dir.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        raise DeliveryError(
            f"Failed to create delivery directory: {delivery_dir}",
            path=str(delivery_dir),
            cause=exc,
        ) from exc

    # --- Write all 6 files; clean up and raise on any error ------------------
    lint_report_dict = lint_result.model_dump(by_alias=True)
    try:
        (delivery_dir / "resume.pdf").write_bytes(resume_pdf)
        (delivery_dir / "cover_letter.pdf").write_bytes(cover_letter_pdf)
        (delivery_dir / "resume.json").write_text(
            json.dumps(resume_dict, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        (delivery_dir / "cover_letter.json").write_text(
            json.dumps(cover_letter_dict, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        (delivery_dir / "lint_report.json").write_text(
            json.dumps(lint_report_dict, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        _write_run_summary(
            delivery_dir,
            run_id=run_id,
            atoms=atoms,
            keywords_covered=keywords_covered,
            must_haves_coverage=must_haves_coverage,
            lint_result=lint_result,
            prompt_versions=prompt_versions,
            model_versions=model_versions,
            template_versions=template_versions,
        )
    except OSError as exc:
        # Best-effort cleanup — never let a partial delivery persist on disk.
        try:
            shutil.rmtree(delivery_dir)
        except Exception:  # noqa: BLE001
            logger.warning("Failed to clean up partial delivery at %s", delivery_dir)
        raise DeliveryError(
            f"Failed to write delivery artifact: {exc}",
            path=str(delivery_dir),
            cause=exc,
        ) from exc

    # --- Update database (only reached on full success) ----------------------
    delivery_dir_str = str(delivery_dir.resolve())
    resume_pdf_path = delivery_dir_str + "/resume.pdf"
    cover_letter_pdf_path = delivery_dir_str + "/cover_letter.pdf"

    db_conn.execute(
        """
        INSERT INTO run_outputs (
            run_id, resume_pdf_path, cover_letter_pdf_path,
            resume_json, cover_letter_json, lint_report_json,
            delivery_directory
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(run_id) DO UPDATE SET
            resume_pdf_path       = excluded.resume_pdf_path,
            cover_letter_pdf_path = excluded.cover_letter_pdf_path,
            resume_json           = excluded.resume_json,
            cover_letter_json     = excluded.cover_letter_json,
            lint_report_json      = excluded.lint_report_json,
            delivery_directory    = excluded.delivery_directory
        """,
        (
            run_id,
            resume_pdf_path,
            cover_letter_pdf_path,
            json.dumps(resume_dict, ensure_ascii=False),
            json.dumps(cover_letter_dict, ensure_ascii=False),
            json.dumps(lint_report_dict, ensure_ascii=False),
            delivery_dir_str,
        ),
    )

    ended_at = datetime.now(timezone.utc).isoformat()
    db_conn.execute(
        "UPDATE runs SET status = 'success', ended_at = ?, updated_at = ? WHERE run_id = ?",
        (ended_at, ended_at, run_id),
    )
    db_conn.commit()

    logger.info("Delivered run %s → %s", run_id, delivery_dir_str)
    return delivery_dir_str
