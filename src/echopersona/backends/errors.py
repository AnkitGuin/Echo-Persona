"""Classified, actionable backend exceptions."""
from __future__ import annotations


class BackendError(RuntimeError):
    """Base error for actionable ASR, chat, and TTS backend failures."""

    category = 'backend_error'


class DependencyMissingError(BackendError):
    category = 'dependency_missing'


class ModelDownloadError(BackendError):
    category = 'model_download'


class BackendTimeoutError(BackendError):
    category = 'timeout'


class InvalidOutputError(BackendError):
    category = 'invalid_output'


class ResourceLimitError(BackendError):
    category = 'resource_limit'
