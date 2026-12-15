from __future__ import annotations

import hashlib
import hmac
import secrets
from functools import lru_cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4, hash_len=32, salt_len=16)

COMMON_PASSWORDS = {
    "password1234", "123456789012", "qwertyuiop12", "administrator", "changeme12345",
    "backlinkpilot", "shikakucheck1",
}


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


@lru_cache(maxsize=1)
def dummy_password_hash() -> str:
    return _hasher.hash("dummy-password-for-timing-equalization")


def validate_password_strength(password: str) -> list[str]:
    errors: list[str] = []
    if len(password) < 12:
        errors.append("密码长度至少 12 个字符")
    if len(password) > 128:
        errors.append("密码长度不能超过 128 个字符")
    if password.strip() != password or not password.strip():
        errors.append("密码首尾不能是空白字符")
    if password.lower() in COMMON_PASSWORDS:
        errors.append("密码过于常见，请更换")
    if len(set(password)) < 4:
        errors.append("密码字符过于单一，请增加字符种类")
    return errors


def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def generate_temporary_password() -> str:
    return secrets.token_urlsafe(15)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))

