"""
Healthcare AI OS - Authentication Utilities
JWT tokens, password hashing, and RBAC (Python 3.10 - 3.14 compatible)
"""

import base64
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from loguru import logger

from backend.core.config import settings
from backend.core.models import UserRole

try:
    import bcrypt as _bcrypt
except ImportError:
    _bcrypt = None

try:
    import jwt as _pyjwt
except ImportError:
    _pyjwt = None

try:
    from jose import JWTError as _JoseJWTError, jwt as _jose_jwt
except ImportError:
    _JoseJWTError = Exception
    _jose_jwt = None

# Role permission matrix
ROLE_PERMISSIONS: Dict[str, List[str]] = {
    UserRole.ADMIN: ["*"],
    UserRole.AUDITOR: ["audit:read", "audit:write", "upload:write", "regulation:read", "chat:read", "hyura:read", "hyura:write"],
    UserRole.VERIFIKATOR: ["audit:read", "audit:write", "upload:write", "regulation:read", "chat:read", "hyura:read", "hyura:write"],
    UserRole.CASEMIX: ["audit:read", "audit:write", "upload:write", "regulation:read", "chat:read", "hyura:read", "hyura:write"],
    UserRole.CASE_MANAGER: ["audit:read", "audit:write", "upload:write", "regulation:read", "chat:read", "hyura:read", "hyura:write"],
    UserRole.DOKTER: ["audit:read", "upload:write", "regulation:read", "chat:read", "hyura:read", "hyura:write"],
    UserRole.REKAM_MEDIS: ["audit:read", "upload:write", "regulation:read", "hyura:read"],
    UserRole.PERAWAT: ["audit:read", "regulation:read", "chat:read", "hyura:read", "hyura:write"],
}


def hash_password(password: str) -> str:
    pw_bytes = password.encode("utf-8")[:72]
    if _bcrypt is not None:
        return _bcrypt.hashpw(pw_bytes, _bcrypt.gensalt()).decode("utf-8")
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw_bytes, salt.encode("utf-8"), 100_000).hex()
    return f"pbkdf2${salt}${dk}"


def verify_password(plain: str, hashed: str) -> bool:
    try:
        if hashed.startswith("pbkdf2$"):
            _, salt, expected = hashed.split("$", 2)
            dk = hashlib.pbkdf2_hmac("sha256", plain.encode("utf-8")[:72], salt.encode("utf-8"), 100_000).hex()
            return hmac.compare_digest(dk, expected)
        if _bcrypt is not None:
            return _bcrypt.checkpw(plain.encode("utf-8")[:72], hashed.encode("utf-8"))
        return False
    except Exception as e:
        logger.warning(f"Password verify error: {e}")
        return False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * ((4 - len(data) % 4) % 4)
    return base64.urlsafe_b64decode(data + pad)


def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(minutes=settings.jwt_access_token_expire_minutes))
    to_encode["exp"] = int(expire.timestamp())

    if _pyjwt is not None:
        token = _pyjwt.encode(to_encode, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
        return token if isinstance(token, str) else token.decode("utf-8")
    if _jose_jwt is not None:
        return _jose_jwt.encode(to_encode, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)

    # Pure-Python HS256 fallback
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    payload = _b64url_encode(json.dumps(to_encode, separators=(",", ":")).encode("utf-8"))
    sig = _b64url_encode(
        hmac.new(settings.jwt_secret_key.encode("utf-8"), f"{header}.{payload}".encode("ascii"), hashlib.sha256).digest()
    )
    return f"{header}.{payload}.{sig}"


def decode_token(token: str) -> Optional[Dict[str, Any]]:
    try:
        if _pyjwt is not None:
            return _pyjwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
        if _jose_jwt is not None:
            return _jose_jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])

        parts = token.split(".")
        if len(parts) != 3:
            return None
        header_b64, payload_b64, sig_b64 = parts
        expected = _b64url_encode(
            hmac.new(
                settings.jwt_secret_key.encode("utf-8"),
                f"{header_b64}.{payload_b64}".encode("ascii"),
                hashlib.sha256,
            ).digest()
        )
        if not hmac.compare_digest(sig_b64, expected):
            return None
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if payload.get("exp") and int(datetime.now(timezone.utc).timestamp()) > int(payload["exp"]):
            return None
        return payload
    except Exception as e:
        logger.warning(f"JWT decode error: {e}")
        return None


def has_permission(role: str, permission: str) -> bool:
    perms = ROLE_PERMISSIONS.get(role, [])
    return "*" in perms or permission in perms
