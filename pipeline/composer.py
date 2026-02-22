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
from .models.composition import CoverLetterJSON

logger = logging.getLogger(__name__)

COVER_LETTER_COMPOSER_PROMPT = "cover_letter_composer_v1.md"


class CompositionError(Exception):
    """Raised when LLM output fails composition validation.

    Attributes:
        raw_output: The raw string output from the LLM (JSON-serialized dict).
        errors: List of validation error dicts from Pydantic or business-rule checks.
        prompt_version: SHA-256 hash of the prompt file used.
    """

    def __init__(
        self,
        message: str,
        *,
        raw_output: str = "",
        errors: list[dict] | None = None,
        prompt_version: str = "",
    ) -> None:
        super().__init__(message)
        self.raw_output = raw_output
        self.errors = errors or []
        self.prompt_version = prompt_version


def compose_cover_letter(
    analysis: dict[str, Any],
    atoms: list[dict[str, Any]],
    *,
    claude_cli: str | None = None,
) -> CoverLetterJSON:
    """Compose a schema-validated cover letter JSON from confirmed JD analysis and atoms.

    Args:
        analysis: Confirmed application_analysis dict. Must contain 'must_haves' list
                  and 'company' for logging.
        atoms: Selected atom dicts with atom_id, text_canonical, atom_type, etc.
        claude_cli: Optional path to the claude CLI binary (for testing).

    Returns:
        Validated CoverLetterJSON Pydantic model instance.

    Raises:
        CompositionError: If LLM output fails Pydantic validation or the must-haves
                          cross-reference check fails.
        LLMInvocationError: If the claude -p subprocess exits with a non-zero code.
        LLMParseError: If the LLM output cannot be parsed as valid JSON.
    """
    # --- Step 1: Load prompt to capture prompt_version for error reporting ---
    _, _, prompt_hash = load_prompt(COVER_LETTER_COMPOSER_PROMPT)

    # --- Step 2: Invoke LLM ---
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

    # --- Step 3: Validate with Pydantic ---
    try:
        cover_letter = CoverLetterJSON.model_validate(raw_result)
    except ValidationError as exc:
        raise CompositionError(
            f"Cover letter Pydantic validation failed: {exc}",
            raw_output=json.dumps(raw_result),
            errors=exc.errors(),
            prompt_version=prompt_hash,
        ) from exc

    # --- Step 4: Must-haves cross-reference check ---
    # At least one body paragraph must address (case-insensitive substring containment
    # in either direction) at least one item from analysis["must_haves"].
    must_haves = analysis.get("must_haves", [])
    if must_haves and not _any_must_have_addressed(cover_letter, must_haves):
        raise CompositionError(
            "At least one body paragraph must address a must-have from the analysis; "
            f"no must_haves_addressed entry in any body paragraph matched any of: {must_haves}",
            raw_output=json.dumps(raw_result),
            errors=[
                {
                    "type": "must_haves_not_addressed",
                    "msg": "No body paragraph addresses a must-have from the analysis",
                }
            ],
            prompt_version=prompt_hash,
        )

    logger.info("Cover letter composition complete")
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
