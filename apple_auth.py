"""Проверка identity token Sign in with Apple."""

import hmac
from typing import Optional

LINK_NONCE_PREFIX = "advantace-link-"


def verify_apple_identity_token(
    identity_token: str,
    audience: Optional[str] = None,
    *,
    expected_nonce: Optional[str] = None,
) -> str:
    """Возвращает `sub`. В тестах функция подменяется."""
    import jwt
    from jwt import PyJWKClient

    token = (identity_token or "").strip()
    if not token:
        raise ValueError("empty token")
    client = PyJWKClient("https://appleid.apple.com/auth/keys")
    signing_key = client.get_signing_key_from_jwt(token)
    options = {"verify_aud": bool(audience)}
    if expected_nonce is not None:
        if not audience or not expected_nonce.startswith(LINK_NONCE_PREFIX):
            raise ValueError("invalid link request")
        options.update(require=["iat", "exp", "sub", "nonce"], strict_aud=True)
    payload = jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256"],
        audience=audience,
        issuer="https://appleid.apple.com",
        options=options,
    )
    nonce = payload.get("nonce")
    if expected_nonce is not None:
        if not isinstance(nonce, str) or not hmac.compare_digest(nonce, expected_nonce):
            raise ValueError("invalid link proof")
    elif isinstance(nonce, str) and nonce.startswith(LINK_NONCE_PREFIX):
        raise ValueError("link proof is not a login")
    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub or sub != sub.strip():
        raise ValueError("no sub")
    return str(sub)
