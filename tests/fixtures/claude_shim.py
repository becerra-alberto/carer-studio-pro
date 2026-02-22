#!/usr/bin/env python3
"""Mock claude -p shim for deterministic testing.

Returns pre-defined JSON responses based on prompt patterns.
Injectable via CLAUDE_CLI_PATH environment variable.

Usage:
    claude_shim.py -p "prompt text"
    echo "prompt text" | claude_shim.py -p -
"""

import json
import re
import sys

# Fallback IDs used when real IDs cannot be parsed from prompt
_DEFAULT_SEGMENT_ID = "seg-00000000-0000-0000-0000-000000000001"
_DEFAULT_ARTIFACT_ID = "art-00000000-0000-0000-0000-000000000001"


def _extract_ids_from_prompt(prompt: str) -> tuple[str, str]:
    """Extract segment_id and artifact_id from an interpolated atomizer prompt.

    The atomizer_v1.md template contains:
        **Segment ID**: {{segment_id}}
        **Artifact ID**: {{artifact_id}}

    After interpolation these become the real UUIDs from the database.
    Parsing them here lets the shim echo real IDs back in evidence_refs,
    satisfying the FK constraints in atom_sources.
    """
    seg_match = re.search(r"\*\*Segment ID\*\*:\s*(\S+)", prompt)
    art_match = re.search(r"\*\*Artifact ID\*\*:\s*(\S+)", prompt)
    seg_id = seg_match.group(1) if seg_match else _DEFAULT_SEGMENT_ID
    art_id = art_match.group(1) if art_match else _DEFAULT_ARTIFACT_ID
    return seg_id, art_id


def _valid_atomizer_response(
    segment_id: str = _DEFAULT_SEGMENT_ID,
    artifact_id: str = _DEFAULT_ARTIFACT_ID,
) -> str:
    """Return valid JSON matching the AtomizerOutput schema."""
    return json.dumps({
        "segment_id": segment_id,
        "candidates": [
            {
                "text_canonical": "Led migration of 3 microservices to Kubernetes, reducing deploy time by 40%",
                "atom_type": "achievement",
                "confidence": 0.92,
                "domain_tags": ["cloud", "infrastructure"],
                "tool_tags": ["kubernetes", "docker"],
                "strength_score": 0.85,
                "evidence_refs": [
                    {
                        "artifact_id": artifact_id,
                        "segment_id": segment_id,
                        "char_offset_start": 0,
                        "char_offset_end": 76,
                        "quote": "Led migration of 3 microservices to Kubernetes, reducing deploy time by 40%",
                    }
                ],
            },
            {
                "text_canonical": "Designed event-driven architecture handling 50K events/second",
                "atom_type": "process_system_design",
                "confidence": 0.88,
                "domain_tags": ["backend", "architecture"],
                "tool_tags": ["kafka", "event-sourcing"],
                "strength_score": 0.80,
                "evidence_refs": [
                    {
                        "artifact_id": artifact_id,
                        "segment_id": segment_id,
                        "char_offset_start": 77,
                        "char_offset_end": 138,
                        "quote": "Designed event-driven architecture handling 50K events/second",
                    }
                ],
            },
        ],
    })


def _invalid_json_response() -> str:
    """Return malformed JSON (missing closing brace)."""
    return '{"segment_id": "seg-001", "candidates": [{"text_canonical": "broken"'


def _empty_fields_response() -> str:
    """Return structurally valid JSON with empty string values for required fields."""
    return json.dumps({
        "segment_id": "",
        "candidates": [
            {
                "text_canonical": "",
                "atom_type": "achievement",
                "confidence": 0.5,
                "domain_tags": [],
                "tool_tags": [],
                "strength_score": None,
                "evidence_refs": [
                    {
                        "artifact_id": "",
                        "segment_id": "",
                        "char_offset_start": 0,
                        "char_offset_end": 1,
                        "quote": "",
                    }
                ],
            }
        ],
    })


def main() -> None:
    # Collect the prompt from -p argument or stdin.
    # invoke() builds: [cli, "-p", prompt, "--no-session-persistence", ...]
    # with optional ["--json-schema", "<json>"] appended after.
    # The prompt is always immediately after "-p", so extraction is straightforward.
    prompt = ""
    args = sys.argv[1:]

    if "-p" in args:
        idx = args.index("-p")
        if idx + 1 < len(args):
            prompt_val = args[idx + 1]
            if prompt_val == "-":
                prompt = sys.stdin.read()
            else:
                prompt = prompt_val
        else:
            prompt = sys.stdin.read()
    else:
        prompt = sys.stdin.read()

    # Route based on prompt content
    if "__TEST_INVALID__" in prompt:
        print(_invalid_json_response())
    elif "__TEST_EMPTY_FIELDS__" in prompt:
        print(_empty_fields_response())
    else:
        # Default: valid atomizer response, echoing real IDs from the prompt
        segment_id, artifact_id = _extract_ids_from_prompt(prompt)
        print(_valid_atomizer_response(segment_id=segment_id, artifact_id=artifact_id))


if __name__ == "__main__":
    main()
