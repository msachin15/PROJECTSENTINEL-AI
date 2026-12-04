"""Groq chat client.

This is the only module that talks to Groq. It requests strict JSON Schema output
and then validates the body with Pydantic. It never executes tools, writes files,
or changes the database. Structured output and tool calling are not combined.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from config import ROOT, Settings, get_settings
from services.errors import (
    GroqConfigError,
    ModelOutputError,
    ModelUnavailableError,
    RateLimitAppError,
)
from services.schema_utils import strict_json_schema

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TokenUsage:
    """Token counts copied off a Groq response. Shown in the UI; the API key is never included."""

    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    model: str


class GroqLLMClient:
    """Reusable Chat Completions client for schema-constrained responses."""

    def __init__(self, settings: Settings | None = None, model: str | None = None) -> None:
        """Build a client for one model. The SDK object is created on the first request, not here."""

        self.settings = settings or get_settings()
        if not self.settings.has_api_key:
            raise GroqConfigError(
                "GROQ_API_KEY is not set. Add groq.api_key in the local TOML .env file, "
                "or set api_key under Streamlit Secrets on Community Cloud."
            )
        self.model = model or self.settings.groq_model
        self._client: Any = None

    def complete_structured(
        self,
        messages: list[dict[str, str]],
        response_model: type[BaseModel],
        schema_name: str,
    ) -> tuple[BaseModel, TokenUsage]:
        """Call Groq and return a validated model plus token usage.

        Transient failures are retried a bounded number of times. A 429 is
        surfaced for a manual retry unless the server asks for a very short wait.
        """

        schema = strict_json_schema(response_model)
        attempts = self.settings.max_retries + 1
        last_error: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                content, usage = self._request(messages, schema, schema_name)
                return self._parse(content, response_model), usage
            except (RateLimitAppError, ModelUnavailableError, GroqConfigError, ModelOutputError):
                raise
            except _RetryableError as exc:
                last_error = exc
                logger.warning(
                    "Groq transient failure model=%s schema=%s attempt=%s error=%s",
                    self.model,
                    schema_name,
                    attempt,
                    type(exc.__cause__ or exc).__name__,
                )
                if attempt >= attempts:
                    break
                time.sleep(min(1.5 * attempt, 4))
        raise ModelOutputError(
            "The model request did not complete after the configured retries. "
            "Check the connection and retry manually. No partial result was saved."
        ) from last_error

    def _request(
        self,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        schema_name: str,
    ) -> tuple[str, TokenUsage]:
        """Send one chat request. If the installed SDK rejects reasoning_effort, retry that call without it."""

        logger.info(
            "Groq request model=%s schema=%s message_chars=%s",
            self.model,
            schema_name,
            sum(len(message.get("content", "")) for message in messages),
        )
        try:
            try:
                response = self._create(messages, schema, schema_name, include_reasoning=True)
            except TypeError:
                response = self._create(messages, schema, schema_name, include_reasoning=False)
        except Exception as exc:
            if isinstance(exc, (ModelOutputError, RateLimitAppError, ModelUnavailableError, GroqConfigError, _RetryableError)):
                raise
            self._raise_api_error(exc)
        choice = response.choices[0].message
        content = choice.content or ""
        raw_usage = getattr(response, "usage", None)
        usage = TokenUsage(
            prompt_tokens=int(getattr(raw_usage, "prompt_tokens", 0) or 0),
            completion_tokens=int(getattr(raw_usage, "completion_tokens", 0) or 0),
            total_tokens=int(getattr(raw_usage, "total_tokens", 0) or 0),
            model=self.model,
        )
        if not content.strip():
            raise _RetryableError("The model returned an empty response.")
        return content, usage

    def _create(self, messages: list[dict[str, str]], schema: dict[str, Any], schema_name: str, include_reasoning: bool) -> Any:
        """Call chat completions with strict JSON Schema. Tools are never attached to this request."""

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": self.settings.max_completion_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "strict": True,
                    "schema": schema,
                },
            },
        }
        if include_reasoning and self.settings.reasoning_effort in {"low", "medium", "high"}:
            kwargs["reasoning_effort"] = self.settings.reasoning_effort
        return self._sdk().chat.completions.create(**kwargs)

    def _sdk(self) -> Any:
        """Create the Groq SDK client once and reuse it. The key stays on the client, not in logs."""

        if self._client is None:
            from groq import Groq

            self._client = Groq(api_key=self.settings.groq_api_key, timeout=self.settings.timeout_seconds)
        return self._client

    def _parse(self, content: str, response_model: type[BaseModel]) -> BaseModel:
        """Parse JSON, including a fenced block, and reject anything Pydantic does not accept."""

        body = content.strip()
        if body.startswith("```"):
            body = body.strip("`")
            body = body.removeprefix("json").strip()
        try:
            data = json.loads(body)
            return response_model.model_validate(data)
        except (json.JSONDecodeError, ValidationError) as exc:
            logger.warning("Invalid structured output model=%s error=%s", self.model, type(exc).__name__)
            raise _RetryableError("Invalid structured output") from exc

    def _raise_api_error(self, exc: Exception) -> None:
        """Translate provider exceptions. Never include the API key in the message."""

        status = getattr(exc, "status_code", None)
        safe = _public_error_text(exc)
        name = type(exc).__name__
        if status == 429 or name == "RateLimitError":
            retry_after = _retry_after_seconds(exc)
            if retry_after is not None and retry_after <= 2:
                time.sleep(retry_after)
                raise _RetryableError("Short rate-limit wait") from exc
            raise RateLimitAppError(
                "Groq returned a rate limit (HTTP 429). Wait and retry manually. "
                "Free-tier limits belong to your Groq organisation and can change. "
                "The current configured input budget is "
                f"{self.settings.request_char_budget} characters per request. "
                "No further automatic retries will be made for this action."
            ) from exc
        if name == "AuthenticationError" or status in {401, 403}:
            raise GroqConfigError(
                "Groq rejected the API key. Check groq.api_key in the TOML .env file. The key was not displayed."
            ) from exc
        if name in {"APITimeoutError", "APIConnectionError"} or status in {408, 409, 500, 502, 503, 504}:
            raise _RetryableError(name) from exc
        if status == 404 or (status == 400 and "model" in safe.casefold() and "does not exist" in safe.casefold()):
            raise ModelUnavailableError(
                f"The configured model '{self.model}' is unavailable ({safe}). "
                f"The fallback model is '{self.settings.groq_fallback_model}'. "
                "It was not selected automatically. Enable 'Use fallback model' in the sidebar and retry, "
                "or update GROQ_MODEL."
            ) from exc
        if status == 400:
            raise ModelOutputError(
                f"Groq rejected the structured request. {safe} Retry, or switch model configuration if this persists."
            ) from exc
        raise ModelOutputError(f"The Groq request failed. {safe}") from exc


class _RetryableError(Exception):
    """Internal marker for one more attempt. It is not shown directly to users."""


def read_prompt(filename: str) -> str:
    """Load a system prompt from the prompts folder. The file is the instruction, not user content."""

    path = ROOT / "prompts" / filename
    return path.read_text(encoding="utf-8")


def _retry_after_seconds(exc: Exception) -> float | None:
    """Read a Retry-After header when the provider sent one. Missing or odd values mean no short wait."""

    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) or {}
    raw = headers.get("retry-after") if hasattr(headers, "get") else None
    try:
        return float(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def _public_error_text(exc: Exception) -> str:
    """Shorten a provider error and hide it entirely when the text might contain the API key."""

    text = str(exc).replace("\n", " ")
    lowered = text.casefold()
    if "bearer " in lowered or "gsk_" in lowered or "api_key" in lowered or "api key" in lowered:
        return "The provider returned an error. The details were withheld because they may contain credentials."
    return text[:400]
