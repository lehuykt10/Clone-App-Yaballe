import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from cryptography.fernet import Fernet

from config import get_config

SESSION_DAYS = 14


def _pw_bytes(password: str) -> bytes:
    # bcrypt only accepts 72 bytes; pre-hash so long passwords are not cut off.
    return base64.b64encode(hashlib.sha256(password.encode()).digest())


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_pw_bytes(password), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(_pw_bytes(password), hashed.encode())


def make_token(subject: str, purpose: str, ttl: timedelta, **extra: Any) -> str:
    claims = {"sub": subject, "aud": purpose, "exp": datetime.now(timezone.utc) + ttl, **extra}
    return jwt.encode(claims, get_config().secret_key, algorithm="HS256")


def read_token(token: str, purpose: str) -> dict[str, Any] | None:
    try:
        return jwt.decode(token, get_config().secret_key, algorithms=["HS256"], audience=purpose)
    except jwt.InvalidTokenError:
        return None


def _fernet() -> Fernet:
    digest = hashlib.sha256(b"encrypt:" + get_config().secret_key.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(value: Any) -> str:
    return _fernet().encrypt(json.dumps(value).encode()).decode()


def decrypt(value: str) -> Any:
    return json.loads(_fernet().decrypt(value.encode()))
