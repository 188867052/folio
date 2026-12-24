"""FOLIO-4：统一身份认证（SSO）客户端与本站会话令牌。

与 Agent Pilot 使用同一套自研 SSO（8083）：
- 浏览器访问 SSO /login?clientId=folio&redirectUri=...&state=...&next=...
- 登录成功后 SSO 携带一次性 ticket 回跳 /api/auth/sso/callback
- 本站后端服务器到服务器校验 ticket，签发 HttpOnly Cookie 会话令牌
- 退出登录后清理 Cookie 并跳转 SSO /logout 撤销全局会话
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from fastapi import HTTPException, Request

COOKIE_NAME = "folio_token"
TOKEN_TTL_HOURS = 8
SESSION_CACHE_TTL_SECONDS = 5.0
_SESSION_CACHE: dict[str, tuple[float, bool]] = {}


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def sso_enabled() -> bool:
    return _env("FOLIO_SSO_ENABLED", "true").lower() not in ("0", "false", "no", "off")


def sso_server() -> str:
    return _env("FOLIO_SSO_SERVER_URL", "http://122.51.32.81:8083").rstrip("/")


def client_id() -> str:
    return _env("FOLIO_SSO_CLIENT_ID", "folio")


def client_secret() -> str:
    return _env("FOLIO_SSO_CLIENT_SECRET", "folio-dev-sso-secret")


def redirect_uri() -> str:
    return _env("FOLIO_SSO_REDIRECT_URI", "http://122.51.32.81:8085/api/auth/sso/callback")


def auth_secret() -> str:
    explicit = _env("FOLIO_AUTH_SECRET")
    if explicit:
        return explicit
    return hashlib.sha256(("folio-auth:" + client_secret()).encode("utf-8")).hexdigest()


def safe_next(raw: str | None) -> str:
    value = (raw or "").strip()
    if not value.startswith("/") or value.startswith("//"):
        return "/"
    return value


def build_login_url(next_path: str = "/") -> str:
    query = (
        f"clientId={urllib.parse.quote(client_id(), safe='')}"
        f"&redirectUri={urllib.parse.quote(redirect_uri(), safe='')}"
        f"&next={urllib.parse.quote(safe_next(next_path), safe='')}"
    )
    return f"{sso_server()}/login?{query}"


def public_config() -> dict[str, Any]:
    return {
        "enabled": sso_enabled(),
        "clientId": client_id(),
        "loginUrl": build_login_url("/"),
        "logoutUrl": f"{sso_server()}/logout",
    }


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue_token(email: str, display_name: str, session_hash: str | None = None) -> str:
    now = int(time.time())
    payload = {
        "sub": email,
        "name": display_name,
        "sid": session_hash or "",
        "iat": now,
        "exp": now + TOKEN_TTL_HOURS * 3600,
    }
    body = _b64encode(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(auth_secret().encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64encode(signature)}"


def verify_token(token: str | None) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    body, signature = token.rsplit(".", 1)
    expected = hmac.new(auth_secret().encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    try:
        provided = _b64decode(signature)
    except Exception:
        return None
    if not hmac.compare_digest(expected, provided):
        return None
    try:
        payload = json.loads(_b64decode(body).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    if not payload.get("sub") or int(payload.get("exp") or 0) < int(time.time()):
        return None
    return payload


def token_from_request(request: Request) -> str | None:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return request.cookies.get(COOKIE_NAME)


def resolve_identity(request: Request) -> dict[str, Any] | None:
    return verify_token(token_from_request(request))


def _post_json(url: str, payload: dict[str, Any], timeout: float = 10.0) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "folio-sso-client",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8")
    return json.loads(raw) if raw.strip() else {}


def validate_ticket(ticket: str) -> dict[str, Any] | None:
    """服务器到服务器校验 SSO 一次性票据，返回身份信息；失败返回 None。"""
    if not ticket or not client_secret():
        return None
    try:
        data = _post_json(
            f"{sso_server()}/api/sso/tickets/validate",
            {
                "ticket": ticket,
                "clientId": client_id(),
                "clientSecret": client_secret(),
                "redirectUri": redirect_uri(),
            },
        )
    except Exception:
        return None
    email = str(data.get("email") or "").strip().lower()
    if not email:
        return None
    display_name = str(data.get("displayName") or "").strip()
    if email == "admin@sso.com":
        display_name = "Admin"
    elif email == "agent@sso.com":
        display_name = "Agent"
    if not display_name:
        display_name = email.split("@")[0]
    session_hash = data.get("sessionHash") or None
    return {"email": email, "displayName": display_name, "sessionHash": session_hash}


def check_session_active(session_hash: str | None) -> bool:
    """向 SSO 确认全局会话仍有效（单点登出）；SSO 暂时不可达时放行避免整体锁死。"""
    if not session_hash:
        return True
    now = time.time()
    cached = _SESSION_CACHE.get(session_hash)
    if cached is not None and now - cached[0] < SESSION_CACHE_TTL_SECONDS:
        return cached[1]
    active = True
    try:
        data = _post_json(
            f"{sso_server()}/api/sso/sessions/check",
            {
                "clientId": client_id(),
                "clientSecret": client_secret(),
                "sessionHash": session_hash,
            },
            timeout=5.0,
        )
        active = bool(data.get("active"))
    except urllib.error.HTTPError:
        active = False
    except Exception:
        active = True
    _SESSION_CACHE[session_hash] = (now, active)
    return active


def session_is_valid(identity: dict[str, Any] | None) -> bool:
    if not identity:
        return False
    return check_session_active(identity.get("sid") or None)


def require_identity(request: Request) -> dict[str, Any]:
    identity = resolve_identity(request)
    if not session_is_valid(identity):
        raise HTTPException(
            status_code=401,
            detail="未登录或登录已过期",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return identity  # type: ignore[return-value]
