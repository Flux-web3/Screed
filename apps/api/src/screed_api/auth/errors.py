"""Authentication errors. Messages are safe to show to clients."""

from __future__ import annotations


class AuthError(Exception):
    status_code = 400
    code = "auth_error"

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.default_message)

    default_message = "Authentication error"


class InvalidCredentials(AuthError):
    status_code = 401
    code = "invalid_credentials"
    default_message = "Invalid email or password"


class WrongPassword(AuthError):
    """Re-authentication failed for a sensitive action by a signed-in user."""

    status_code = 403
    code = "wrong_password"
    default_message = "Password is incorrect"


class ReauthenticationRequired(AuthError):
    """A sensitive action on an account without a password needs a recent sign-in."""

    status_code = 403
    code = "reauthentication_required"
    default_message = "Sign in again with Telegram, then confirm within 15 minutes"


class ConfirmationRequired(AuthError):
    """An account without a password must type the confirmation word instead."""

    status_code = 422
    code = "confirmation_required"
    default_message = "Type DELETE to confirm"


class AccountDisabled(AuthError):
    status_code = 403
    code = "account_disabled"
    default_message = "This account is disabled"


class EmailNotVerified(AuthError):
    status_code = 403
    code = "email_not_verified"
    default_message = "Verify your email address before signing in"


class InvalidToken(AuthError):
    status_code = 400
    code = "invalid_token"
    default_message = "This link is invalid or has expired"


class IdentityAlreadyLinked(AuthError):
    status_code = 409
    code = "identity_already_linked"
    default_message = "This identity is already linked to another account"


class InvalidInitData(AuthError):
    """Mini App init data failed signature, structure or freshness checks."""

    status_code = 401
    code = "invalid_init_data"
    default_message = "Telegram sign-in data is invalid or expired. Reopen the Mini App."


class TelegramNotLinked(AuthError):
    status_code = 403
    code = "telegram_not_linked"
    default_message = (
        "This Telegram account is not linked to a SCREED account. Sign in or create an "
        "account, then link Telegram."
    )


class TelegramNotConfigured(AuthError):
    status_code = 503
    code = "telegram_not_configured"
    default_message = "Telegram sign-in is not available"
