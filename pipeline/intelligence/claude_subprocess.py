"""ClaudeSubprocessProvider — wraps pipeline/llm.py subprocess invocation.

Satisfies IntelligenceProvider protocol for all Phase 4.5 code that routes
through the provider registry. Existing callers (atomizer, analyzer, etc.)
continue using llm.invoke() directly; this adapter is for new routing code.
"""

from __future__ import annotations

import subprocess
import time
from typing import TYPE_CHECKING

from pipeline.intelligence.protocol import InvocationResult

if TYPE_CHECKING:
    pass


class ClaudeSubprocessProvider:
    """IntelligenceProvider that runs `claude -p` as a subprocess.

    Wraps the existing subprocess pattern from pipeline/llm.py without
    replacing it. New Phase 4.5 pipeline stages call through this adapter.
    """

    _provider_name: str = "claude_subprocess"

    def __init__(self, model: str = "claude") -> None:
        self._model = model
        self._last_result: InvocationResult | None = None

    @property
    def provider_name(self) -> str:
        return self._provider_name

    @property
    def model(self) -> str:
        return self._model

    def invoke(self, prompt: str, *, output_schema: dict | None = None) -> str:
        """Run `claude -p <prompt>` and return raw stdout.

        Args:
            prompt: Pre-interpolated prompt string to send to the CLI.
            output_schema: Ignored (claude CLI does not accept JSON schema hints
                via flag in a compatible way; callers validate output themselves).

        Returns:
            Raw stdout string from the subprocess.

        Raises:
            LLMInvocationError: If the subprocess exits with non-zero status.
        """
        from pipeline.llm import LLMInvocationError  # avoid circular at module level

        cmd = ["claude", "-p", prompt]
        if self._model and self._model != "claude":
            cmd += ["--model", self._model]

        t0 = time.perf_counter()
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=False,
            )
        except FileNotFoundError as exc:
            raise LLMInvocationError(f"claude CLI not found on PATH: {exc}") from exc

        latency_ms = (time.perf_counter() - t0) * 1000

        if result.returncode != 0:
            raise LLMInvocationError(
                f"claude -p exited {result.returncode}: {result.stderr.strip()}"
            )

        raw = result.stdout
        self._last_result = InvocationResult(
            response_text=raw,
            latency_ms=latency_ms,
            token_count=None,
            provider_name=self._provider_name,
            model_id=self._model,
        )
        return raw

    def health_check(self) -> bool:
        """Return True if `claude --version` exits 0 within 5 seconds."""
        try:
            result = subprocess.run(
                ["claude", "--version"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            return result.returncode == 0
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            return False

    def last_result(self) -> InvocationResult | None:
        """Return metadata from the most recent invoke() call, or None."""
        return self._last_result
