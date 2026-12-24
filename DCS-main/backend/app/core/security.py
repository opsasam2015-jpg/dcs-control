"""PIN hachés (PBKDF2) et jetons signés (HMAC-SHA256), sans dépendance externe."""
import base64
import hashlib
import hmac
import json
import os
import time

from app.config import settings

_ITER = 200_000


def hash_pin(pin: str) -> str:
    salt = os.urandom(16)
    h = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, _ITER)
    return f"pbkdf2_sha256${_ITER}${salt.hex()}${h.hex()}"


def verify_pin(pin: str, stored: str) -> bool:
    try:
        _, it, salt, h = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(calc.hex(), h)
    except (ValueError, AttributeError):
        return False


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _sign(payload: str) -> str:
    return _b64(hmac.new(settings.auth_secret.encode(), payload.encode(), hashlib.sha256).digest())


def make_token(agent: dict) -> str:
    claims = {"sub": agent["_id"], "name": agent["name"], "role": agent["role"],
              "tv": agent.get("token_version", 0),  # changé à chaque PIN / désactivation : invalide les sessions
              "exp": int(time.time()) + settings.token_ttl_hours * 3600}
    payload = _b64(json.dumps(claims, separators=(",", ":")).encode())
    return f"{payload}.{_sign(payload)}"


def read_token(token: str) -> dict | None:
    """Revendications du jeton s'il est intact et non expiré, sinon None."""
    try:
        payload, sig = token.split(".")
        if not hmac.compare_digest(sig, _sign(payload)):
            return None
        claims = json.loads(_unb64(payload))
        return claims if claims.get("exp", 0) > time.time() else None
    except (ValueError, json.JSONDecodeError):
        return None
