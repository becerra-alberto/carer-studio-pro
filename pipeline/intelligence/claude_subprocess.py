"""ClaudeSubprocessProvider — IntelligenceProvider adapter for claude -p subprocess.

Wraps the existing claude -p invocation pattern to satisfy the IntelligenceProvider
protocol. New Phase 4.5 code routes through this adapter; existing callers
(atomizer, analyzer, composer, linter) continue using pipeline.llm.invoke() directly.
"""

from __future__ import annotations

import os
import subprocess
import time
from typing import Any

from pipeline.intelligence.protocol import IntelligenceProvider, InvocationResult
from pipeline.llm import LLMInvocationError

# Satisfy the runtime_checkable isinstance check by ensuring IntelligenceProvider
# is imported (needed for type annotation and isinstance usage in callers).
__all__ = ["ClaudeSubprocessProvider"]

_DEFAULT_MODEL = "claude"


class ClaudeSubprocessProvider:
    """Adapts the claude -p subprocess invocation to the IntelligenceProvider protocol.

    Design:
    - invoke() accepts a pre-interpolated prompt string and calls claude -p directly.
    - Returns raw stdout as str (caller handles JSON parsing / schema validation).
    - Model "claude" (default) omits the --model flag, letting the CLI choose.
    - Named non-default models (haiku, sonnet, opus) pass --model <name>.
    - health_check() runs claude --version with a 5-second timeout.
    - Timing is captured via time.perf_counter(); token_count is always None
      (claude CLI does not expose token counts via stdout).
    """

    _provider_name: str = "claude_subprocess"

    def __init__(
        self,
        model: str = _DEFAULT_MODEL,
        *,
        claude_cli: str | None = None,
    ) -> None:
        self._model = model
        self._cli = claude_cli or os.environ.get("CLAUDE_CLI_PATH", "claude")
        self._last_result: InvocationResult | None = None

    @property
    def provider_name(self) -> str:
        return self._provider_name

    @property
    def model(self) -> str:
        return self._model

    def invoke(self, prompt: str, *, output_schema: dict | None = None) -> str:
        """Call claude -p with the given pre-interpolated prompt.

        Args:
            prompt: Fully interpolated prompt string ready for the LLM.
            output_schema: Optional schema hint. When provided, adds
                --output-format json to the subprocess command.

        Returns:
            Raw stdout from the claude CLI as a str.

        Raises:
            LLMInvocationError: If the subprocess exits with a non-zero code
                or times out.
        """
        cmd = [self._cli, "-p", prompt, "--no-session-persistence"]

        if self._model != _DEFAULT_MODEL:
            cmd.extend(["--model", self._model])

        if output_schema is not None:
            cmd.extend(["--output-format", "json"])

        start = time.perf_counter()
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=300,
            )
        except FileNotFoundError as exc:
            raise LLMInvocationError(f"claude CLI not found on PATH: {exc}") from exc

        latency_ms = (time.perf_counter() - start) * 1000.0

        if result.returncode != 0:
            raise LLMInvocationError(
                f"claude -p exited {result.returncode}: {result.stderr.strip()}"
            )

        self._last_result = InvocationResult(
            response_text=result.stdout,
            latency_ms=latency_ms,
            token_count=None,
            provider_name=self._provider_name,
            model_id=self._model,
        )

        return result.stdout

    def health_check(self) -> bool:
        """Return True if the claude CLI is available and exits successfully.

        Runs claude --version with a 5-second timeout.
        Returns False (never raises) on any error including FileNotFoundError
        or subprocess.TimeoutExpired.
        """
        try:
            result = subprocess.run(
                [self._cli, "--version"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return result.returncode == 0
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            return False

    def last_invocation_result(self) -> InvocationResult | None:
        """Return metadata from the most recent invoke() call, or None."""
        return self._last_result
