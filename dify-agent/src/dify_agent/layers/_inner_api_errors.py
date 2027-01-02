"""Shared error type for Dify inner API clients."""

from __future__ import annotations


class _DifyInnerApiClientError(RuntimeError):
    """Base error for failures at an inner API HTTP boundary."""

    status_code: int | None
    error_code: str | None
    retryable: bool

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        error_code: str | None = None,
        retryable: bool,
    ) -> None:
        self.status_code = status_code
        self.error_code = error_code
        self.retryable = retryable
        super().__init__(message)
