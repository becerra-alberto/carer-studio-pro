#!/usr/bin/env python3
"""Test shim for claude -p invocations.

Replaces real claude CLI calls during tests. Returns pre-defined JSON
responses without making any API calls.

Usage: python claude_shim.py -p "<prompt>"
"""

import json
import sys


def main():
    """Return a pre-defined JSON response for any claude -p call."""
    response = {
        "atoms": [],
        "_shim": True,
        "_prompt": " ".join(sys.argv[1:]),
    }
    print(json.dumps(response))


if __name__ == "__main__":
    main()
