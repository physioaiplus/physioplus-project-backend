from functools import lru_cache
import os

from cryptography.fernet import Fernet


class EncryptionConfigError(RuntimeError):
    """Raised when token encryption is not safely configured."""


@lru_cache(maxsize=1)
def get_key() -> bytes:
    key = os.getenv("ENCRYPTION_KEY", "").strip()
    if not key:
        raise EncryptionConfigError(
            "ENCRYPTION_KEY is required for Google Calendar token encryption and OAuth state protection."
        )

    key_bytes = key.encode("utf-8")
    try:
        Fernet(key_bytes)
    except Exception as exc:
        raise EncryptionConfigError(
            "ENCRYPTION_KEY is invalid; expected a valid Fernet key from Fernet.generate_key().decode()."
        ) from exc

    return key_bytes


def encryption_is_configured() -> bool:
    try:
        get_key()
        return True
    except RuntimeError:
        return False


def encrypt_token(token: str) -> str:
    f = Fernet(get_key())
    return f.encrypt(token.encode("utf-8")).decode("utf-8")


def decrypt_token(token: str) -> str:
    f = Fernet(get_key())
    return f.decrypt(token.encode("utf-8")).decode("utf-8")
