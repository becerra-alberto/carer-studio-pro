#!/usr/bin/env python3
"""Diagnostic: test the exact claude -p configuration used by llm.py."""
import json
import subprocess
import sys
import time
from pathlib import Path

# Load the actual atomizer prompt
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline.llm import load_prompt, interpolate

template, prompt_path, prompt_hash = load_prompt("atomizer_v1.md")

# Use a real-ish segment
test_segment = "Led migration of 3 services to Kubernetes, reducing deploy time by 40%"
prompt = interpolate(template, {
    "segment_id": "test-0001",
    "artifact_id": "art-0001",
    "segment_text": test_segment,
})

SYSTEM_PROMPT = "You are a structured data extraction API. Execute the user's extraction prompt and return ONLY the requested JSON output. Never ask clarifying questions. Never describe what you see. Never offer options. Just produce the JSON output as instructed by the prompt."

def test_call(label, cmd):
    print(f"\n--- {label} ---")
    t0 = time.time()
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    elapsed = round(time.time() - t0, 1)
    print(f"exit={result.returncode} stdout_len={len(result.stdout)} duration={elapsed}s")

    # Parse envelope
    try:
        envelope = json.loads(result.stdout.strip())
        text = envelope.get("result", "")
        print(f"result_len={len(text)}")
        print(f"result (first 300): {text[:300]!r}")
    except:
        print(f"stdout (first 300): {result.stdout[:300]!r}")

# Test: Full atomizer prompt with system-prompt + tools ""
test_call("system-prompt + tools empty + output-format json", [
    "claude", "-p", prompt,
    "--no-session-persistence",
    "--output-format", "json",
    "--system-prompt", SYSTEM_PROMPT,
    "--tools", "",
])

# Test: Same but without tools restriction
test_call("system-prompt only + output-format json", [
    "claude", "-p", prompt,
    "--no-session-persistence",
    "--output-format", "json",
    "--system-prompt", SYSTEM_PROMPT,
])

print("\n--- Done ---")
