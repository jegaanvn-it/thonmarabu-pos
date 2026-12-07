from __future__ import annotations

from functools import lru_cache

from argon2 import PasswordHasher, Type, extract_parameters
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256
PIN_LENGTH = 6
PRODUCTION_ARGON2_TIME_COST = 3
PRODUCTION_ARGON2_MEMORY_COST = 65536
PRODUCTION_ARGON2_PARALLELISM = 4


class PasswordPolicyError(ValueError):
    """Raised when a password does not meet the local minimum length policy."""


class InvalidCredentialHashError(ValueError):
    """Raised for malformed or non-Argon2id values read from credential storage."""


@lru_cache(maxsize=1)
def password_hasher() -> PasswordHasher:
    return PasswordHasher(
        type=Type.ID,
        time_cost=PRODUCTION_ARGON2_TIME_COST,
        memory_cost=PRODUCTION_ARGON2_MEMORY_COST,
        parallelism=PRODUCTION_ARGON2_PARALLELISM,
    )


def validate_password(password: str) -> None:
    if not isinstance(password, str) or not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise PasswordPolicyError(
            f"password must contain between {MIN_PASSWORD_LENGTH} and "
            f"{MAX_PASSWORD_LENGTH} characters"
        )
    if not password.strip() or "\x00" in password:
        raise PasswordPolicyError("password cannot be blank")
    if len(set(password)) < 4:
        raise PasswordPolicyError("password must contain at least four distinct characters")


def validate_pin(pin: str) -> None:
    if (
        not isinstance(pin, str)
        or len(pin) != PIN_LENGTH
        or not pin.isascii()
        or not pin.isdigit()
    ):
        raise ValueError(f"approval PIN must contain exactly {PIN_LENGTH} digits")


def hash_secret(secret: str) -> str:
    if not isinstance(secret, str) or not secret:
        raise ValueError("secret cannot be empty")
    return password_hasher().hash(secret)


def hash_password(password: str) -> str:
    validate_password(password)
    return hash_secret(password)


def hash_pin(pin: str) -> str:
    validate_pin(pin)
    return hash_secret(pin)


def is_argon2id_hash(value: str) -> bool:
    try:
        return extract_parameters(value).type is Type.ID
    except (InvalidHashError, TypeError, ValueError):
        return False


def verify_secret(stored_hash: str, secret: str) -> bool:
    if not is_argon2id_hash(stored_hash):
        raise InvalidCredentialHashError("stored credential is not a valid Argon2id hash")
    try:
        return password_hasher().verify(stored_hash, secret)
    except VerifyMismatchError:
        return False
    except (InvalidHashError, VerificationError, TypeError, ValueError) as error:
        raise InvalidCredentialHashError(
            "stored credential is not a valid Argon2id hash"
        ) from error
