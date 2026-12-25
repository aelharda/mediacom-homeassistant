"""Exceptions for the aiomediacom client library."""

from __future__ import annotations


class MediacomError(Exception):
    """Base exception for all aiomediacom errors."""


class MediacomConnectionError(MediacomError):
    """Raised when communicating with Mediacom fails due to network/timeout errors."""


class MediacomApiError(MediacomError):
    """Raised when the Mediacom API returns an unexpected HTTP error."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class MediacomAuthError(MediacomError):
    """Base exception for authentication and authorization errors."""


class MediacomInvalidAuthError(MediacomAuthError):
    """Raised when the username or password is rejected."""


class MediacomCaptchaRequiredError(MediacomAuthError):
    """Raised when Mediacom requires reCAPTCHA verification for login."""


class MediacomSessionExpiredError(MediacomAuthError):
    """Raised when the access/refresh token has expired and reauthentication is required."""


class MediacomTwoFactorError(MediacomAuthError):
    """Base exception for 2FA errors."""


class MediacomInvalidTwoFactorCodeError(MediacomTwoFactorError):
    """Raised when the submitted 6-digit 2FA code is rejected (HTTP 406)."""


class MediacomFeatureUnavailableError(MediacomApiError):
    """Raised when an endpoint returns HTTP 503 with Reason=FeatureUnavailable."""

    def __init__(
        self,
        message: str,
        feature: str | None = None,
        status: int = 503,
    ) -> None:
        super().__init__(message, status=status)
        self.feature = feature
