"""Rate limiting (slowapi) for the public abuse-prone endpoints.

Currently protected:

- ``POST /api/v1/auth/login`` – brute-force protection for the CMS login.

Client IP: behind the reverse proxy (Caddy on the host, nginx in the CMS
container) the direct peer is never the visitor, so ``X-Forwarded-For`` carries
the real address. The header is only trusted when the direct peer comes from a
private network (Docker bridge / loopback / Caddy on the same host) –
otherwise anyone hitting the backend port directly could spoof it and rotate
IPs at will. Only the right-most (proxy-appended) entry is used; the CMS nginx
overwrites the header with ``$remote_addr`` so client-supplied entries never
reach the backend.
"""
import ipaddress
import logging

from fastapi import Request
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from starlette.responses import JSONResponse

logger = logging.getLogger("minomi.rate_limit")


def client_ip(request: Request) -> str:
    """Resolve the visitor IP, trusting X-Forwarded-For only from proxies.

    The *right-most* entry is used, not the first one: nginx appends the
    address of its direct peer (``$proxy_add_x_forwarded_for``), so the first
    entry is attacker-controlled when a client sends its own header. With the
    nginx config in ``cms/nginx.conf`` (which overwrites the header with
    ``$remote_addr``) this is also the real visitor address.
    """
    peer = request.client.host if request.client else ""
    try:
        peer_is_proxy = ipaddress.ip_address(peer).is_private
    except ValueError:
        peer_is_proxy = False

    if peer_is_proxy:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            entries = [part.strip() for part in forwarded.split(",") if part.strip()]
            if entries:
                # Last entry = address appended by the closest trusted proxy.
                return entries[-1]
    return peer or "unknown"


limiter = Limiter(key_func=client_ip)


def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """429 with a German, frontend-compatible message (``detail`` key)."""
    logger.warning(
        "Rate limit exceeded: %s %s (%s)",
        request.method,
        request.url.path,
        client_ip(request),
    )
    return JSONResponse(
        status_code=429,
        content={
            "detail": "Zu viele Anfragen. Bitte warte einen Moment und versuche es erneut."
        },
    )


def register_rate_limiting(app) -> None:
    """Wire the limiter into the FastAPI app (called once in app.main)."""
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)
    app.add_middleware(SlowAPIMiddleware)
