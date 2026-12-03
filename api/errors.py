"""
Errors raised by the service layer.
The API (stage 5) turns each into the matching HTTP status code.
"""


class AuthenticationError(Exception):
    """Login failed or the session is missing/expired (HTTP 401)."""


class PermissionDeniedError(Exception):
    """The user is logged in but not allowed to do this (HTTP 403)."""


class NotFoundError(Exception):
    """
    The item does not exist, or the user may not know it exists (HTTP 404).
    Used instead of PermissionDeniedError where revealing that a
    document exists would itself leak information.
    """


class InvalidInputError(ValueError):
    """The request data is invalid (HTTP 400/422)."""
