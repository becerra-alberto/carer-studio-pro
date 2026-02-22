"""Composer module (Module E).

Composes resume and cover letter JSON from confirmed JD analysis and selected atoms.
Follows the same claude -p invocation pattern established by the JD analyzer.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from pydantic import ValidationError

from .llm import invoke, load_prompt
from .models.composition import CoverLetterJSON, ResumeJSON

logger = logging.getLogger(__name__)

COVER_LETTER_COMPOSER_PROMPT = "cover_letter_composer_v1.md"
RESUME_COMPOSER_PROMPT = "resume_composer_v1.md"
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


def compose_resume(
    analysis: dict[str, Any],
    atoms: list[dict[str, Any]],
    *,
    claude_cli: str | None = None,
) -> ResumeJSON:
    """Compose a schema-validated resume JSON from confirmed JD analysis and atoms.

    Includes a single-pass repair loop: if the initial LLM output fails validation,
    repair_composition() is called exactly once. If the repaired output also fails,
    CompositionError is raised with both original_errors and repair_errors populated.

    Args:
        analysis: Confirmed application_analysis dict.
        atoms: Selected atom dicts with atom_id, text_canonical, atom_type, etc.
        claude_cli: Optional path to the claude CLI binary (for testing).

    Returns:
        Validated ResumeJSON Pydantic model instance.

    Raises:
        CompositionError: If LLM output fails validation after repair attempt.
        LLMInvocationError: If the claude -p subprocess exits with a non-zero code.
        LLMParseError: If the LLM output cannot be parsed as valid JSON.
    """
    _, _, prompt_hash = load_prompt(RESUME_COMPOSER_PROMPT)

    logger.info(
        "Invoking resume composer: company=%s",
        analysis.get("company", "<unknown>"),
    )
    raw_result = invoke(
        RESUME_COMPOSER_PROMPT,
        {
            "analysis_json": json.dumps(analysis),
            "atoms_json": json.dumps(atoms),
        },
        claude_cli=claude_cli,
        json_schema=ResumeJSON.model_json_schema(),
    )

    # --- Validate initial output ---
    original_errors: list[dict] | None = None
    try:
        resume = ResumeJSON.model_validate(raw_result)
        logger.info("Resume composition complete")
        return resume
    except ValidationError as exc:
        original_errors = _pydantic_errors_to_structured(exc)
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

    try:
        resume = ResumeJSON.model_validate(repaired_result)
        logger.info("Resume composition repair succeeded")
        return resume
    except ValidationError as exc:
        repair_errors = _pydantic_errors_to_structured(exc)
        raise CompositionError(
            f"Resume composition failed after repair attempt: {exc}",
            raw_output=json.dumps(repaired_result),
            errors=repair_errors,
            prompt_version=prompt_hash,
            original_errors=original_errors,
            repair_errors=repair_errors,
        ) from exc


def compose_cover_letter(
    analysis: dict[str, Any],
    atoms: list[dict[str, Any]],
    *,
    claude_cli: str | None = None,
) -> CoverLetterJSON:
    """Compose a schema-validated cover letter JSON from confirmed JD analysis and atoms.

    Includes a single-pass repair loop: if the initial LLM output fails validation
    or the must-haves check, repair_composition() is called exactly once. If the
    repaired output also fails, CompositionError is raised with both original_errors
    and repair_errors populated.

    Args:
        analysis: Confirmed application_analysis dict. Must contain 'must_haves' list
                  and 'company' for logging.
        atoms: Selected atom dicts with atom_id, text_canonical, atom_type, etc.
        claude_cli: Optional path to the claude CLI binary (for testing).

    Returns:
        Validated CoverLetterJSON Pydantic model instance.

    Raises:
        CompositionError: If LLM output fails Pydantic validation or the must-haves
                          cross-reference check fails after repair attempt.
        LLMInvocationError: If the claude -p subprocess exits with a non-zero code.
        LLMParseError: If the LLM output cannot be parsed as valid JSON.
    """
    _, _, prompt_hash = load_prompt(COVER_LETTER_COMPOSER_PROMPT)

    logger.info(
        "Invoking cover letter composer: company=%s",
        analysis.get("company", "<unknown>"),
    )
    raw_result = invoke(
        COVER_LETTER_COMPOSER_PROMPT,
        {
            "analysis_json": json.dumps(analysis),
            "atoms_json": json.dumps(atoms),
        },
        claude_cli=claude_cli,
        json_schema=CoverLetterJSON.model_json_schema(),
    )

    # --- Validate initial output ---
    original_errors: list[dict] | None = None

    try:
        cover_letter = CoverLetterJSON.model_validate(raw_result)
    except ValidationError as exc:
        original_errors = _pydantic_errors_to_structured(exc)
        logger.warning(
            "Cover letter Pydantic validation failed (%d errors); attempting repair",
            len(original_errors),
        )
    else:
        # Pydantic passed; check must-haves
        must_haves = analysis.get("must_haves", [])
        if must_haves and not _any_must_have_addressed(cover_letter, must_haves):
            original_errors = _must_haves_error_structured()
            logger.warning("Cover letter must-haves check failed; attempting repair")
        else:
            logger.info("Cover letter composition complete")
            return cover_letter

    # --- Single repair attempt ---
    repaired_result = repair_composition(
        json.dumps(raw_result),
        CoverLetterJSON.model_json_schema(),
        original_errors,
        claude_cli=claude_cli,
    )

    # Re-validate repaired output
    repair_errors: list[dict] = []

    try:
        cover_letter = CoverLetterJSON.model_validate(repaired_result)
    except ValidationError as exc:
        repair_errors = _pydantic_errors_to_structured(exc)
        raise CompositionError(
            f"Cover letter composition failed after repair attempt: {exc}",
            raw_output=json.dumps(repaired_result),
            errors=repair_errors,
            prompt_version=prompt_hash,
            original_errors=original_errors,
            repair_errors=repair_errors,
        ) from exc

    # Must-haves check on repaired output
    must_haves = analysis.get("must_haves", [])
    if must_haves and not _any_must_have_addressed(cover_letter, must_haves):
        repair_errors = _must_haves_error_structured()
        raise CompositionError(
            "Cover letter composition failed after repair attempt: "
            f"no must_haves_addressed entry in any body paragraph matched any of: {must_haves}",
            raw_output=json.dumps(repaired_result),
            errors=repair_errors,
            prompt_version=prompt_hash,
            original_errors=original_errors,
            repair_errors=repair_errors,
        )

    logger.info("Cover letter composition repair succeeded")
    return cover_letter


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
