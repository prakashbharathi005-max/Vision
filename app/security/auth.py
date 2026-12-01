"""Single-user operator authorization and CSRF/origin safeguards."""

import hmac
from urllib.parse import urlparse

from fastapi import HTTPException, Request, status

from app.config import get_settings

_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def _is_allowed_origin(origin_header: str, request: Request) -> bool:
    parsed = urlparse(origin_header)
    host = (parsed.hostname or "").lower()
    req_host = (request.url.hostname or "").lower()
    return host in _LOOPBACK_HOSTS or (bool(req_host) and host == req_host)


def require_authorized_operator(request: Request) -> str:
    """
    Server-side single-user authorization safeguard.

    - If VISION_API_TOKEN is configured, requires a matching Bearer or X-Vision-Token header.
    - Rejects cross-origin mutating requests (CSRF defense).
    - Outside development without an API token, restricts access to loopback clients.
    """
    settings = get_settings()

    if settings.vision_api_token and settings.vision_api_token.strip():
        expected = settings.vision_api_token.strip()
        auth_header = request.headers.get("authorization", "")
        bearer = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
        provided = bearer or request.headers.get("x-vision-token", "").strip()
        if not provided:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required: missing operator API token.",
            )
        if not hmac.compare_digest(provided, expected):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: invalid operator API token.",
            )

    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        origin = request.headers.get("origin")
        if origin and not _is_allowed_origin(origin, request):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: cross-origin mutating request blocked.",
            )
        referer = request.headers.get("referer")
        if not origin and referer and not _is_allowed_origin(referer, request):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: cross-origin referer blocked.",
            )

    if settings.app_env != "development" and not (settings.vision_api_token and settings.vision_api_token.strip()):
        client_host = (request.client.host if request.client else "").lower()
        if client_host not in _LOOPBACK_HOSTS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: non-local access requires VISION_API_TOKEN.",
            )

    return "owner"
