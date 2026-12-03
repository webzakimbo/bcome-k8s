from __future__ import annotations


class BcomeError(Exception):
    """Base for every error that is shown to the user as a message, not a traceback."""

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class ConfigError(BcomeError):
    pass


class UsageError(BcomeError):
    pass


class NotFoundError(BcomeError):
    pass


class KubectlError(BcomeError):
    pass


class AuthError(KubectlError):
    pass


class NetworkError(KubectlError):
    pass


class Aborted(BcomeError):
    pass
