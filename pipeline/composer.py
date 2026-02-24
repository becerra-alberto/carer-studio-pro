"""Composer module (Module E).

Composes resume and cover letter JSON from confirmed JD analysis and selected atoms.
Follows the same claude -p invocation pattern established by the JD analyzer.

Provides:
  - compose_resume(): Invoke the LLM to draft a schema-validated ResumeJSON.
  - compose_cover_letter(): Invoke the LLM to draft a schema-validated CoverLetterJSON.
  - citation_audit(): Verify all atom_ids in composed output are from the selection set.
  - CitationAuditResult: Structured result of the citation audit.
  - CompositionError: Exception raised when composition or citation audit fails.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Union

from pydantic import ValidationError

from .llm import invoke, load_prompt
from .models.composition import CoverLetterJSON, ResumeJSON

logger = logging.getLogger(__name__)

COVER_LETTER_COMPOSER_PROMPT = "cover_letter_composer_v1.md"
COVER_LETTER_COMPOSER_PROMPT_V2 = "cover_letter_composer_v2.md"
RESUME_COMPOSER_PROMPT = "resume_composer_v1.md"
RESUME_COMPOSER_PROMPT_V2 = "resume_composer_v2.md"
CAREER_WRITING_PRINCIPLES_PROMPT = "career_writing_principles_v1.md"
REPAIR_PROMPT = "repair_v1.md"


class CompositionError(Exception):
    """Raised when LLM output fails composition validation.

    Attributes:
        raw_output: The raw string output from the LLM (JSON-serialized dict).
        errors: List of validation error dicts from Pydantic or business-rule checks.
        prompt_version: SHA-256 hash of the prompt file used.
        original_errors: Populated on double failure — errors from the first attempt.
        repair_errors: Populated on double failure — errors from the repair attempt.
    """

    def __init__(
        self,
        message: str,
        *,
        raw_output: str = "",
        errors: list[dict] | None = None,
        prompt_version: str = "",
        original_errors: list[dict] | None = None,
        repair_errors: list[dict] | None = None,
    ) -> None:
        super().__init__(message)
        self.raw_output = raw_output
        self.errors = errors or []
        self.prompt_version = prompt_version
        self.original_errors = original_errors or []
        self.repair_errors = repair_errors or []


@dataclass
class CitationAuditResult:
    """Result of a citation audit against the run selection set.

    Attributes:
        passed: True if all cited atom_ids are in the selection set.
        cited_ids: All atom_ids found in the composition output.
        uncited_selection_ids: Atoms in the selection that were never referenced.
        outside_ids: Atom_ids referenced but NOT in the selection set.
        violations: Human-readable description of each outside-id violation.
    """

    passed: bool
    cited_ids: set[str] = field(default_factory=set)
    uncited_selection_ids: set[str] = field(default_factory=set)
    outside_ids: set[str] = field(default_factory=set)
    violations: list[str] = field(default_factory=list)


def citation_audit(
    output: Union[ResumeJSON, CoverLetterJSON],
    selection_atom_ids: set[str],
) -> CitationAuditResult:
    """Verify all atom_ids in composed output belong to the selection set.

    Traverses the Pydantic model tree to collect every atom_id referenced,
    then computes set differences against ``selection_atom_ids``.

    Args:
        output: A validated ``ResumeJSON`` or ``CoverLetterJSON`` instance.
        selection_atom_ids: Set of atom_ids from ``run_selection`` for this run.

    Returns:
        ``CitationAuditResult`` with pass/fail status and set membership details.
    """
    cited: set[str] = set()

    if isinstance(output, ResumeJSON):
        cited.update(output.summary.atom_ids)
        for experience in output.experiences:
            for bullet in experience.bullets:
                cited.update(bullet.atom_ids)
        cited.update(output.skills.atom_ids)
    elif isinstance(output, CoverLetterJSON):
        cited.update(output.opening.atom_ids)
        for paragraph in output.body_paragraphs:
            cited.update(paragraph.atom_ids)
        cited.update(output.closing.atom_ids)

    outside = cited - selection_atom_ids
    uncited = selection_atom_ids - cited

    violations: list[str] = [
        f"Atom '{atom_id}' is referenced in the output but is not in the selection set."
        for atom_id in sorted(outside)
    ]

    return CitationAuditResult(
        passed=len(outside) == 0,
        cited_ids=cited,
        uncited_selection_ids=uncited,
        outside_ids=outside,
        violations=violations,
    )


def repair_composition(
    failing_output: str,
    target_schema: dict[str, Any],
    errors: list[dict],
    *,
    claude_cli: str | None = None,
) -> dict[str, Any]:
    """Invoke the repair prompt to fix a failing composition output.

    This function only invokes the LLM and returns the raw parsed result.
    It does NOT validate the repaired output — validation is the caller's responsibility.

    Args:
        failing_output: The raw JSON string that failed validation.
        target_schema: The JSON schema the output must conform to.
        errors: Structured list of validation/citation errors, each with
                'location', 'error_type', and 'message' keys.
        claude_cli: Optional path to the claude CLI binary (for testing).

    Returns:
        Parsed dict from the repair LLM call (unvalidated).

    Raises:
        LLMInvocationError: If the claude -p subprocess exits with a non-zero code.
        LLMParseError: If the LLM output cannot be parsed as valid JSON.
    """
    logger.info("Invoking composition repair prompt")
    return invoke(
        REPAIR_PROMPT,
        {
            "failing_output": failing_output,
            "target_schema": json.dumps(target_schema),
            "errors_json": json.dumps(errors),
        },
        claude_cli=claude_cli,
    )


def _pydantic_errors_to_structured(exc: ValidationError) -> list[dict]:
    """Convert a Pydantic ValidationError to a list of structured error dicts."""
    result = []
    for err in exc.errors():
        location = ".".join(str(part) for part in err.get("loc", []))
        result.append(
            {
                "location": location,
                "error_type": err.get("type", "value_error"),
                "message": err.get("msg", str(err)),
            }
        )
    return result


def _must_haves_error_structured() -> list[dict]:
    """Return a structured error list for a must-haves cross-reference failure."""
    return [
        {
            "location": "body_paragraphs[*].must_haves_addressed",
            "error_type": "must_haves_not_addressed",
            "message": "No body paragraph addresses a must-have from the analysis",
        }
    ]


def _citation_errors(audit: CitationAuditResult) -> list[dict]:
    """Convert a failed citation audit result to structured error dicts."""
    return [
        {
            "location": "citation_audit",
            "error_type": "citation_outside",
            "message": v,
        }
        for v in audit.violations
    ]


def _resume_business_errors(
    resume: ResumeJSON,
    distinct_role_count: int,
) -> list[dict]:
    """Check business rules that Pydantic models don't cover."""
    errors: list[dict] = []
    if len(resume.experiences) < distinct_role_count:
        errors.append(
            {
                "location": "experiences",
                "error_type": "insufficient_experiences",
                "message": (
                    f"Resume has {len(resume.experiences)} experience entries"
                    f" but {distinct_role_count} distinct roles expected"
                ),
            }
        )
    if not resume.skills.categories:
        errors.append(
            {
                "location": "skills.categories",
                "error_type": "empty_skill_categories",
                "message": "Resume skills section has no categories",
            }
        )
    return errors


def _validate_resume(
    raw: dict[str, Any],
    selection_ids: set[str],
    distinct_role_count: int,
) -> tuple[ResumeJSON | None, list[dict] | None]:
    """Validate a resume dict through Pydantic, business rules, and citation audit.

    Returns (resume, None) on success, or (None, errors) on failure.
    """
    try:
        resume = ResumeJSON.model_validate(raw)
    except ValidationError as exc:
        return None, _pydantic_errors_to_structured(exc)

    biz = _resume_business_errors(resume, distinct_role_count)
    if biz:
        return None, biz

    audit = citation_audit(resume, selection_ids)
    if not audit.passed:
        return None, _citation_errors(audit)

    return resume, None


def _validate_cover_letter(
    raw: dict[str, Any],
    selection_ids: set[str],
    must_haves: list[str],
) -> tuple[CoverLetterJSON | None, list[dict] | None]:
    """Validate a cover letter dict through Pydantic, must-haves, and citation audit.

    Returns (cover_letter, None) on success, or (None, errors) on failure.
    """
    try:
        cover_letter = CoverLetterJSON.model_validate(raw)
    except ValidationError as exc:
        return None, _pydantic_errors_to_structured(exc)

    if must_haves and not _any_must_have_addressed(cover_letter, must_haves):
        return None, _must_haves_error_structured()

    audit = citation_audit(cover_letter, selection_ids)
    if not audit.passed:
        return None, _citation_errors(audit)

    return cover_letter, None


def _build_enriched_atoms_payload(
    conn: sqlite3.Connection | None,
    atoms: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], bool]:
    """Build enriched_atoms_json payload and determine if any enrichments exist.

    For each atom in the selection, queries the enriched_atoms table for the
    most recent enrichment record. Returns a payload list and a bool indicating
    whether any atom has enrichment data.

    If conn is None or the enriched_atoms table does not exist, returns the
    original atoms list unchanged and has_any=False for v1 fallback.

    Args:
        conn: Open SQLite connection, or None (triggers v1 fallback).
        atoms: Selected atom dicts with atom_id, text_canonical, atom_type, etc.

    Returns:
        Tuple of (enriched_atoms_json, has_any_enrichment).
    """
    if conn is None:
        return atoms, False

    atom_ids = [a["atom_id"] for a in atoms if "atom_id" in a]
    if not atom_ids:
        return atoms, False

    try:
        placeholders = ",".join("?" * len(atom_ids))
        rows = conn.execute(
            f"""
            SELECT atom_id, enriched_text, score_overall, gap_labels
            FROM enriched_atoms
            WHERE atom_id IN ({placeholders})
            ORDER BY created_at DESC
            """,
            atom_ids,
        ).fetchall()
    except sqlite3.OperationalError:
        # Table doesn't exist — pre-Phase 4.5 install, fall back to v1
        return atoms, False

    # Keep most recent enrichment per atom_id (rows are DESC by created_at)
    enrichment_by_id: dict[str, dict[str, Any]] = {}
    for atom_id, enriched_text, score_overall, gap_labels_json in rows:
        if atom_id not in enrichment_by_id:
            enrichment_by_id[atom_id] = {
                "enriched_text": enriched_text,
                "quality_score": score_overall,
                "gap_labels": json.loads(gap_labels_json) if gap_labels_json else [],
            }

    has_any_enrichment = bool(enrichment_by_id)

    enriched_payload: list[dict[str, Any]] = []
    for atom in atoms:
        atom_id = atom.get("atom_id", "")
        enrichment = enrichment_by_id.get(atom_id)
        enriched_payload.append({
            "atom_id": atom_id,
            "text": atom.get("text_canonical", ""),
            "enriched_text": enrichment["enriched_text"] if enrichment else None,
            "atom_type": atom.get("atom_type", ""),
            "quality_score": enrichment["quality_score"] if enrichment else None,
            "gap_labels": enrichment["gap_labels"] if enrichment else [],
        })

    return enriched_payload, has_any_enrichment


def _load_enrichments(
    conn: "sqlite3.Connection | None",
    atom_ids: list[str],
) -> dict[str, dict]:
    """Query enriched_atoms for the given atom_ids.

    Returns a dict mapping atom_id -> {enriched_text, quality_score, gap_labels}.
    Returns empty dict if conn is None, atom_ids is empty, or the table does not exist.
    """
    if conn is None or not atom_ids:
        return {}
    try:
        placeholders = ",".join("?" * len(atom_ids))
        rows = conn.execute(
            f"""
            SELECT atom_id, enriched_text, score_overall, gap_labels
            FROM enriched_atoms
            WHERE atom_id IN ({placeholders})
            ORDER BY created_at DESC
            """,
            atom_ids,
        ).fetchall()
        enrichments: dict[str, dict] = {}
        for atom_id, enriched_text, score_overall, gap_labels_raw in rows:
            if atom_id not in enrichments:
                gap_labels = json.loads(gap_labels_raw) if gap_labels_raw else []
                enrichments[atom_id] = {
                    "enriched_text": enriched_text,
                    "quality_score": score_overall,
                    "gap_labels": gap_labels,
                }
        return enrichments
    except sqlite3.OperationalError:
        return {}


def _build_enriched_atoms_json(
    atoms: list[dict[str, Any]],
    enrichments: dict[str, dict],
) -> list[dict[str, Any]]:
    """Build the enriched atoms payload for v2 prompts.

    Each entry contains atom_id, text (raw), enriched_text (null if no enrichment),
    atom_type, quality_score (null if no enrichment), gap_labels.
    """
    result = []
    for atom in atoms:
        atom_id = atom.get("atom_id", "")
        enrichment = enrichments.get(atom_id)
        entry: dict[str, Any] = {
            "atom_id": atom_id,
            "text": atom.get("text_canonical", ""),
            "enriched_text": enrichment["enriched_text"] if enrichment else None,
            "atom_type": atom.get("atom_type", ""),
            "quality_score": enrichment["quality_score"] if enrichment else None,
            "gap_labels": enrichment["gap_labels"] if enrichment else [],
        }
        result.append(entry)
    return result


def compose_resume(
    analysis: dict[str, Any],
    atoms: list[dict[str, Any]],
    *,
    conn: sqlite3.Connection | None = None,
    distinct_role_count: int = 1,
    claude_cli: str | None = None,
) -> ResumeJSON:
    """Compose a schema-validated resume JSON from confirmed JD analysis and atoms.

    Includes a single-pass repair loop: if the initial LLM output fails Pydantic
    validation, business rules, or citation audit, repair_composition() is called
    exactly once. If the repaired output also fails, CompositionError is raised
    with both original_errors and repair_errors populated.

    Args:
        analysis: Confirmed application_analysis dict.
        atoms: Selected atom dicts with atom_id, text_canonical, atom_type, etc.
        conn: Optional SQLite connection for querying enriched_atoms. When
            provided and enrichments exist, the v2 prompt is used. When None or
            no enrichments exist, falls back to v1 prompt and behavior.
        distinct_role_count: Number of distinct roles represented in the atom set.
        claude_cli: Optional path to the claude CLI binary (for testing).

    Returns:
        Validated ResumeJSON Pydantic model instance.

    Raises:
        CompositionError: If LLM output fails validation after repair attempt.
        LLMInvocationError: If the claude -p subprocess exits with a non-zero code.
        LLMParseError: If the LLM output cannot be parsed as valid JSON.
    """
    selection_ids = {a["atom_id"] for a in atoms if "atom_id" in a}

    enriched_payload, has_enrichment = _build_enriched_atoms_payload(conn, atoms)

    if has_enrichment:
        prompt_file = RESUME_COMPOSER_PROMPT_V2
        principles_text, _, _ = load_prompt(CAREER_WRITING_PRINCIPLES_PROMPT)
        invoke_vars: dict[str, Any] = {
            "analysis_json": json.dumps(analysis),
            "enriched_atoms_json": json.dumps(enriched_payload),
            "role_archetype": analysis.get("role_archetype", ""),
            "seniority_level": analysis.get("seniority_level", ""),
            "career_writing_principles": principles_text,
            "distinct_role_count": str(distinct_role_count),
        }
    else:
        prompt_file = RESUME_COMPOSER_PROMPT
        invoke_vars = {
            "analysis_json": json.dumps(analysis),
            "atoms_json": json.dumps(atoms),
        }

    _, _, prompt_hash = load_prompt(prompt_file)

    logger.info(
        "Invoking resume composer: company=%s prompt=%s",
        analysis.get("company", "<unknown>"),
        prompt_file,
    )
    raw_result = invoke(
        prompt_file,
        invoke_vars,
        claude_cli=claude_cli,
        json_schema=ResumeJSON.model_json_schema(),
    )

    # --- Validate initial output ---
    resume, original_errors = _validate_resume(
        raw_result, selection_ids, distinct_role_count
    )
    if resume is not None:
        logger.info("Resume composition complete")
        return resume

    logger.warning(
        "Resume composition validation failed (%d errors); attempting repair",
        len(original_errors),
    )

    # --- Single repair attempt ---
    repaired_result = repair_composition(
        json.dumps(raw_result),
        ResumeJSON.model_json_schema(),
        original_errors,
        claude_cli=claude_cli,
    )

    resume, repair_errors = _validate_resume(
        repaired_result, selection_ids, distinct_role_count
    )
    if resume is not None:
        logger.info("Resume composition repair succeeded")
        return resume

    raise CompositionError(
        f"Resume composition failed after repair attempt: {repair_errors}",
        raw_output=json.dumps(repaired_result),
        errors=repair_errors,
        prompt_version=prompt_hash,
        original_errors=original_errors,
        repair_errors=repair_errors,
    )


def compose_cover_letter(
    analysis: dict[str, Any],
    atoms: list[dict[str, Any]],
    *,
    conn: sqlite3.Connection | None = None,
    claude_cli: str | None = None,
) -> CoverLetterJSON:
    """Compose a schema-validated cover letter JSON from confirmed JD analysis and atoms.

    Includes a single-pass repair loop: if the initial LLM output fails validation,
    must-haves check, or citation audit, repair_composition() is called exactly once.
    If the repaired output also fails, CompositionError is raised with both
    original_errors and repair_errors populated.

    Args:
        analysis: Confirmed application_analysis dict. Must contain 'must_haves' list
                  and 'company' for logging.
        atoms: Selected atom dicts with atom_id, text_canonical, atom_type, etc.
        conn: Optional SQLite connection for querying enriched_atoms. When
            provided and enrichments exist, the v2 prompt is used. When None or
            no enrichments exist, falls back to v1 prompt and behavior.
        claude_cli: Optional path to the claude CLI binary (for testing).

    Returns:
        Validated CoverLetterJSON Pydantic model instance.

    Raises:
        CompositionError: If LLM output fails Pydantic validation, the must-haves
                          cross-reference check, or citation audit after repair attempt.
        LLMInvocationError: If the claude -p subprocess exits with a non-zero code.
        LLMParseError: If the LLM output cannot be parsed as valid JSON.
    """
    selection_ids = {a["atom_id"] for a in atoms if "atom_id" in a}
    must_haves = analysis.get("must_haves", [])

    enriched_payload, has_enrichment = _build_enriched_atoms_payload(conn, atoms)

    if has_enrichment:
        prompt_file = COVER_LETTER_COMPOSER_PROMPT_V2
        principles_text, _, _ = load_prompt(CAREER_WRITING_PRINCIPLES_PROMPT)
        invoke_vars: dict[str, Any] = {
            "analysis_json": json.dumps(analysis),
            "enriched_atoms_json": json.dumps(enriched_payload),
            "role_archetype": analysis.get("role_archetype", ""),
            "seniority_level": analysis.get("seniority_level", ""),
            "career_writing_principles": principles_text,
        }
    else:
        prompt_file = COVER_LETTER_COMPOSER_PROMPT
        invoke_vars = {
            "analysis_json": json.dumps(analysis),
            "atoms_json": json.dumps(atoms),
        }

    _, _, prompt_hash = load_prompt(prompt_file)

    logger.info(
        "Invoking cover letter composer: company=%s prompt=%s",
        analysis.get("company", "<unknown>"),
        prompt_file,
    )
    raw_result = invoke(
        prompt_file,
        invoke_vars,
        claude_cli=claude_cli,
        json_schema=CoverLetterJSON.model_json_schema(),
    )

    # --- Validate initial output ---
    cover_letter, original_errors = _validate_cover_letter(
        raw_result, selection_ids, must_haves
    )
    if cover_letter is not None:
        logger.info("Cover letter composition complete")
        return cover_letter

    logger.warning(
        "Cover letter composition validation failed (%d errors); attempting repair",
        len(original_errors),
    )

    # --- Single repair attempt ---
    repaired_result = repair_composition(
        json.dumps(raw_result),
        CoverLetterJSON.model_json_schema(),
        original_errors,
        claude_cli=claude_cli,
    )

    cover_letter, repair_errors = _validate_cover_letter(
        repaired_result, selection_ids, must_haves
    )
    if cover_letter is not None:
        logger.info("Cover letter composition repair succeeded")
        return cover_letter

    raise CompositionError(
        f"Cover letter composition failed after repair attempt: {repair_errors}",
        raw_output=json.dumps(repaired_result),
        errors=repair_errors,
        prompt_version=prompt_hash,
        original_errors=original_errors,
        repair_errors=repair_errors,
    )


def _any_must_have_addressed(
    cover_letter: CoverLetterJSON,
    must_haves: list[str],
) -> bool:
    """Return True if at least one body paragraph addresses at least one must-have.

    Matching uses case-insensitive substring containment in either direction:
    the addressed entry is contained in the must-have string, or the must-have
    string is contained in the addressed entry.
    """
    for para in cover_letter.body_paragraphs:
        for addressed in para.must_haves_addressed:
            addressed_lower = addressed.lower()
            for must_have in must_haves:
                must_have_lower = must_have.lower()
                if addressed_lower in must_have_lower or must_have_lower in addressed_lower:
                    return True
    return False
