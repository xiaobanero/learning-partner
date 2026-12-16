import hashlib
import secrets

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

HASHER = PasswordHasher(type=Type.ID)
PASSWORD_RULE = "口令至少需要 8 个字符，且不能为空白"


class PasswordRejected(ValueError):
    pass


class UsernameRejected(ValueError):
    pass


def validate_password(password) -> str:
    if not isinstance(password, str) or not password.strip() or len(password) < 8:
        raise PasswordRejected(PASSWORD_RULE)
    return password


def validate_username(username) -> str:
    if (
        not isinstance(username, str)
        or username != username.strip()
        or not username
        or len(username) > 32
        or any(character.isspace() for character in username)
    ):
        raise UsernameRejected("用户名需为 1 到 32 个字符，且不能包含空白")
    return username


def hash_password(password: str) -> str:
    validate_password(password)
    return HASHER.hash(password)


def verify_password(password, hashed) -> bool:
    if not isinstance(password, str) or not hashed:
        return False
    try:
        return HASHER.verify(hashed, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def new_token() -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_csrf() -> str:
    return secrets.token_urlsafe(32)
