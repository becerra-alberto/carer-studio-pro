#!/usr/bin/env python3
"""Golden LLM shim for integration tests.

Executable script that replaces claude -p in golden run tests. Detects
prompt type from the -p argument and returns the appropriate mock JSON
from the tests/golden/ fixture directory.

Usage by pipeline/llm.py invoke():
    golden_shim.py -p "<prompt>" --output-format json --system-prompt "..." --tools ""

The shim outputs raw JSON to stdout (no envelope wrapping needed; llm.py
handles non-envelope output gracefully).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

GOLDEN_DIR = Path(__file__).resolve().parent


def _detect_prompt_type(prompt: str) -> str:
    """Detect which prompt template was used from the interpolated text."""
    prompt_lower = prompt.lower()

    # Check for repair prompt first (has the most distinctive markers)
    if "failing_output" in prompt_lower or "repair" in prompt_lower:
        return "repair"

    # Cover letter vs resume — check cover letter first (more specific)
    if "cover letter" in prompt_lower or "cover_letter" in prompt_lower:
        return "cover_letter"

    if "resume" in prompt_lower:
        return "resume"

    # Fallback: JD analysis
    if "job description" in prompt_lower or "jd" in prompt_lower:
        return "jd_analysis"

    # Default to resume if nothing matches
    return "resume"


def _load_fixture(name: str) -> dict:
    """Load a mock fixture JSON file from the golden directory."""
    path = GOLDEN_DIR / name
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    # Parse the -p argument from argv
    prompt = ""
    args = sys.argv[1:]
    for i, arg in enumerate(args):
        if arg == "-p" and i + 1 < len(args):
            prompt = args[i + 1]
            break

    prompt_type = _detect_prompt_type(prompt)

    fixture_map = {
        "resume": "mock_resume_response.json",
        "cover_letter": "mock_cover_letter_response.json",
        "jd_analysis": "mock_jd_analysis_response.json",
    }

    fixture_name = fixture_map.get(prompt_type)
    if fixture_name is None:
        # For repair prompts, this shouldn't happen in a golden run
        print(json.dumps({"error": f"Unexpected prompt type: {prompt_type}"}))
        sys.exit(1)

    data = _load_fixture(fixture_name)

    # Output raw JSON — llm.py handles non-envelope output
    print(json.dumps(data))


if __name__ == "__main__":
    main()
