"""Generic LLM invocation wrapper using claude -p subprocess.

Handles prompt loading from /prompts/, variable interpolation, subprocess
invocation, temp file management, JSON parsing, and audit logging.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"


class LLMInvocationError(Exception):
    """Raised when the claude -p subprocess exits with a non-zero code."""


class LLMParseError(Exception):
    """Raised when the LLM output cannot be parsed as valid JSON."""


def _strip_yaml_frontmatter(text: str) -> str:
    """Strip YAML frontmatter (between --- markers) from prompt text.

    Frontmatter is registry metadata, not prompt content for the LLM.
    """
    match = re.match(r"\A---\n.*?\n---\n", text, re.DOTALL)
    if match:
        return text[match.end():]
    return text


def load_prompt(name: str) -> tuple[str, str, str]:
    """Load a prompt template file and return (template, file_path, file_hash).

    Args:
        name: Prompt filename (e.g. 'atomizer_v1.md') in the prompts/ directory.

    Returns:
        Tuple of (template_text, absolute_file_path, sha256_hex_hash).
        The hash covers the full file (including frontmatter) for version tracking.
        The template has frontmatter stripped.
    """
    path = PROMPTS_DIR / name
    if not path.is_file():
        raise FileNotFoundError(f"Prompt file not found: {path}")
    content = path.read_text(encoding="utf-8")
    file_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
    template = _strip_yaml_frontmatter(content)
    return template, str(path), file_hash


def interpolate(template: str, variables: dict[str, str]) -> str:
    """Replace {{variable}} placeholders in a prompt template.

    Args:
        template: The raw prompt template text.
        variables: Mapping of variable names to substitution values.

    Returns:
        The interpolated prompt string.
    """
    result = template
    for key, value in variables.items():
        result = result.replace("{{" + key + "}}", value)
    return result


def invoke(
    prompt_name: str,
    variables: dict[str, str],
    *,
    claude_cli: str | None = None,
    json_schema: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Load a prompt, interpolate variables, invoke claude -p, parse JSON output.

    Args:
        prompt_name: Filename of the prompt template in prompts/.
        variables: Variables to interpolate into the template.
        claude_cli: Path to the claude CLI binary. Defaults to CLAUDE_CLI_PATH
                    env var, falling back to 'claude'.
        json_schema: Optional JSON schema dict. When provided, passed via
                     --json-schema to force structured JSON output from claude.

    Returns:
        Parsed JSON dict from the LLM response.

    Raises:
        LLMInvocationError: If the subprocess exits with non-zero code.
        LLMParseError: If the output is not valid JSON.
    """
    template, prompt_path, prompt_hash = load_prompt(prompt_name)
    prompt = interpolate(template, variables)

    cli = claude_cli or os.environ.get("CLAUDE_CLI_PATH", "claude")

    start = time.monotonic()
    temp_path = ""
    try:
        cmd = [
            cli, "-p", prompt,
            "--no-session-persistence",
            "--output-format", "json",
            "--system-prompt", "You are a structured data extraction API. Execute the user's extraction prompt and return ONLY the requested JSON output. Never ask clarifying questions. Never describe what you see. Never offer options. Just produce the JSON output as instructed by the prompt.",
            "--tools", "",
        ]
        # NOTE: --json-schema causes empty stdout in claude 2.1.50+.
        # Use --output-format json + --system-prompt + --tools "" to force
        # structured extraction without project context interference.
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=300,
        )
        duration = time.monotonic() - start

        # Write raw output to temp file for audit
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".json",
            prefix="llm_output_",
            delete=False,
        ) as tmp:
            tmp.write(result.stdout)
            temp_path = tmp.name

        logger.info(
            "LLM invocation: prompt=%s hash=%s temp=%s duration=%.2fs exit=%d stdout_len=%d stderr_len=%d",
            prompt_path,
            prompt_hash,
            temp_path,
            duration,
            result.returncode,
            len(result.stdout),
            len(result.stderr),
        )
        if result.stderr:
            logger.debug("LLM stderr: %s", result.stderr[:500])

        if result.returncode != 0:
            raise LLMInvocationError(
                f"claude -p exited with code {result.returncode}: {result.stderr}"
            )

        # --output-format json wraps output in a JSON envelope.
        # Extract the "result" field which contains the model's text output.
        raw = result.stdout.strip()
        try:
            envelope = json.loads(raw)
            if isinstance(envelope, dict) and "result" in envelope:
                raw = envelope["result"].strip()
        except (json.JSONDecodeError, TypeError):
            pass  # Not an envelope — use raw stdout as-is

        # The model's text output may contain JSON in markdown fences
        # with surrounding prose. Extract the JSON block.
        fence_match = re.search(r"```json\s*\n(.*?)\n```", raw, re.DOTALL)
        if fence_match:
            raw = fence_match.group(1).strip()
        else:
            # Fallback: strip leading/trailing fences only
            raw = re.sub(r"^```(?:json)?\s*\n", "", raw)
            raw = re.sub(r"\n```\s*$", "", raw)
            raw = raw.strip()

        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise LLMParseError(
                f"Failed to parse LLM output as JSON: {exc}"
            ) from exc

        return parsed

    except subprocess.TimeoutExpired as exc:
        duration = time.monotonic() - start
        logger.error(
            "LLM invocation timed out: prompt=%s duration=%.2fs",
            prompt_path,
            duration,
        )
        raise LLMInvocationError(f"claude -p timed out after 300s") from exc
