"""IITD IAM (OIDC) authentication and signed session handling for server mode."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

COOKIE_NAME = "agentkit_console_session"


@dataclass(frozen=True)
class IAMConfig:
    issuer: str
    client_id: str
    client_secret: str
    redirect_uri: str
    session_secret: str
    owner_emails: frozenset[str]
    cto_emails: frozenset[str]

    @property
    def enabled(self) -> bool:
        return bool(self.issuer and self.client_id)

    @classmethod
    def from_env(cls) -> IAMConfig:
        owners = {e.strip().lower() for e in os.environ.get("AGENTKIT_OWNER_EMAILS", "").split(",") if e.strip()}
        ctos = {e.strip().lower() for e in os.environ.get("AGENTKIT_CTO_EMAILS", "").split(",") if e.strip()}
        return cls(
            issuer=os.environ.get("IAM_ISSUER", "").rstrip("/"),
            client_id=os.environ.get("IAM_CLIENT_ID", ""),
            client_secret=os.environ.get("IAM_CLIENT_SECRET", ""),
            redirect_uri=os.environ.get("IAM_REDIRECT_URI", ""),
            session_secret=os.environ.get("SESSION_SECRET", "") or secrets.token_hex(32),
            owner_emails=frozenset(owners),
            cto_emails=frozenset(ctos),
        )


def resolve_role(claims: dict[str, Any], cfg: IAMConfig) -> str:
    email = str(claims.get("email") or "").strip().lower()
    if email and email in cfg.owner_emails:
        return "owner"
    if email and email in cfg.cto_emails:
        return "cto"
    realm_roles = set((claims.get("realm_access") or {}).get("roles") or [])
    if "owner" in realm_roles or "admin" in realm_roles:
        return "owner"
    if "cto" in realm_roles:
        return "cto"
    return "developer"


def sign_session(user: dict[str, Any], secret: str, ttl_seconds: int = 28800) -> str:
    payload = {**user, "exp": int(time.time()) + ttl_seconds}
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
    sig = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def verify_session(cookie_val: str | None, secret: str) -> dict[str, Any] | None:
    if not cookie_val or "." not in cookie_val:
        return None
    body, sig = cookie_val.rsplit(".", 1)
    expected = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(body.encode("ascii")).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict) or int(data.get("exp", 0)) < int(time.time()):
        return None
    return data


def build_authorize_url(cfg: IAMConfig, state: str) -> str:
    params = urllib.parse.urlencode(
        {
            "client_id": cfg.client_id,
            "redirect_uri": cfg.redirect_uri,
            "response_type": "code",
            "scope": "openid profile email",
            "state": state,
        }
    )
    return f"{cfg.issuer}/protocol/openid-connect/auth?{params}"


def exchange_code_for_user(cfg: IAMConfig, code: str) -> dict[str, Any]:
    token_url = f"{cfg.issuer}/protocol/openid-connect/token"
    with httpx.Client(timeout=5.0) as client:
        resp = client.post(
            token_url,
            data={
                "grant_type": "authorization_code",
                "client_id": cfg.client_id,
                "client_secret": cfg.client_secret,
                "code": code,
                "redirect_uri": cfg.redirect_uri,
            },
        )
        resp.raise_for_status()
        tok = resp.json()
        jwks_client = jwt.PyJWKClient(f"{cfg.issuer}/protocol/openid-connect/certs")
        signing_key = jwks_client.get_signing_key_from_jwt(tok["id_token"])
        claims = jwt.decode(
            tok["id_token"],
            signing_key.key,
            algorithms=["RS256"],
            audience=cfg.client_id,
            issuer=cfg.issuer,
        )
    return {
        "sub": str(claims.get("sub") or ""),
        "email": str(claims.get("email") or ""),
        "name": str(claims.get("name") or claims.get("preferred_username") or claims.get("email") or "user"),
        "role": resolve_role(claims, cfg),
    }
