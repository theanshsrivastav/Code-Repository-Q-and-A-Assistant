"""Groq SDK wrapper with temperature bounds, timeout, and a single retry."""

import time
from dataclasses import dataclass
from typing import Protocol


class LLMError(RuntimeError):
    """Raised when the LLM request fails after retry."""


@dataclass(frozen=True)
class LLMResult:
    """Text response and token usage returned by the LLM."""

    text: str
    tokens: int


class LLMClient(Protocol):
    """Minimal interface so tests and CI can substitute a fake LLM."""

    def generate(self, messages: list[dict[str, str]]) -> LLMResult:
        """Return generated answer text and total tokens used."""
        ...


class GroqLLMClient:
    """Production LLM client using the official Groq Python SDK."""

    def __init__(
        self,
        api_key: str,
        model: str = "openai/gpt-oss-120b",
        temperature: float = 0.1,
        timeout_seconds: float = 30.0,
    ) -> None:
        if not api_key:
            raise LLMError("GROQ_API_KEY is not configured.")
        if not (0.0 <= temperature <= 0.2):
            raise ValueError("LLM temperature must stay between 0.0 and 0.2 for grounded answers.")
        self.model = model
        self.temperature = temperature
        self.timeout_seconds = timeout_seconds

        from groq import Groq

        self._client = Groq(api_key=api_key, timeout=timeout_seconds, max_retries=0)

    def generate(self, messages: list[dict[str, str]]) -> LLMResult:
        """Call Groq chat completions with one retry on transient failure."""
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                response = self._client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    temperature=self.temperature,
                )
                content = response.choices[0].message.content or ""
                usage = getattr(response, "usage", None)
                total_tokens = int(getattr(usage, "total_tokens", 0) or 0)
                return LLMResult(text=content.strip(), tokens=total_tokens)
            except Exception as exc:
                last_error = exc
                if attempt == 0:
                    time.sleep(0.5)
        raise LLMError(f"Groq request failed after retry: {last_error}") from last_error
