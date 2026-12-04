"""Errors that the interface can show without a Python traceback."""

from __future__ import annotations


class AppError(Exception):
    """A recoverable problem with a message written for the project manager."""


class GroqConfigError(AppError):
    """The API key or model configuration is missing or rejected."""


class ModelUnavailableError(AppError):
    """The configured model could not be used. The app does not switch models by itself."""


class RateLimitAppError(AppError):
    """Groq returned HTTP 429. The user should retry manually."""


class ModelOutputError(AppError):
    """The model response was empty or failed Pydantic validation."""


class DocumentError(AppError):
    """The uploaded file could not be read as text."""


class ScheduleValidationError(AppError):
    """The schedule graph is not safe to calculate."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        bullet = "\n".join(f"- {item}" for item in errors)
        super().__init__(f"The schedule was rejected.\n{bullet}")


class MissingBaselineError(AppError):
    """Scope comparison was requested before the project manager approved a baseline."""
