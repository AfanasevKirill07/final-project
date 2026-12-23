"""Хеширование паролей и токены доступа.

Пароли — PBKDF2-HMAC-SHA256 из стандартной библиотеки (соль на пользователя);
токен — компактный подписанный HMAC-токен формата, похожего на JWT HS256
(header.payload.signature), без внешних зависимостей. Секрет подписи
берётся только из настроек.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

_ALGORITHM = "pbkdf2_sha256"
# OWASP допускает 600k итераций PBKDF2-HMAC-SHA256 для паролей.
_ITERATIONS = 600_000


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)
    return "$".join(
        [
            _ALGORITHM,
            str(_ITERATIONS),
            _b64encode(salt),
            _b64encode(digest),
        ]
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt_b64, digest_b64 = encoded.split("$", 3)
        if algorithm != _ALGORITHM:
            return False
        expected = _b64decode(digest_b64)
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            _b64decode(salt_b64),
            int(iterations),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def _sign(secret: str, signing_input: str) -> str:
    signature = hmac.new(
        secret.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256
    ).digest()
    return _b64encode(signature)


def create_access_token(
    *, user_id: int, username: str, role: str, secret: str, ttl_minutes: int
) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": str(user_id),
        "username": username,
        "role": role,
        "exp": int(time.time()) + ttl_minutes * 60,
    }
    header_b64 = _b64encode(json.dumps(header, separators=(",", ":")).encode())
    payload_b64 = _b64encode(json.dumps(payload, separators=(",", ":")).encode())
    signing_input = f"{header_b64}.{payload_b64}"
    return f"{signing_input}.{_sign(secret, signing_input)}"


def verify_access_token(token: str, secret: str) -> dict:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("malformed token")
    signing_input = f"{parts[0]}.{parts[1]}"
    if not hmac.compare_digest(_sign(secret, signing_input), parts[2]):
        raise ValueError("invalid signature")
    try:
        payload = json.loads(_b64decode(parts[1]))
    except (ValueError, TypeError) as exc:
        raise ValueError("malformed payload") from exc
    if not isinstance(payload, dict):
        raise ValueError("malformed payload")
    exp = payload.get("exp")
    if not isinstance(exp, int) or exp < int(time.time()):
        raise ValueError("token expired")
    return payload
