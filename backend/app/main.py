"""Application entry point: create the FastAPI app and include the routers."""
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api.v1.router import api_router
from app.core.config import get_settings, validate_production_config
from app.core.rate_limit import register_rate_limiting
from app.services.fields import _german_pydantic_message
from app.services.media import max_upload_bytes

settings = get_settings()

# Refuse to start with the public placeholder secret (anyone could forge admin
# JWTs) or a trivially short key. Fails fast before the API serves requests.
validate_production_config(settings)

# Total request body cap: FastAPI checks this before parsing the body, so
# unauthenticated clients cannot stream huge multipart uploads into memory.
MAX_REQUEST_BODY_BYTES = max(
    settings.max_request_body_mb * 1024 * 1024,
    max_upload_bytes() + 1024 * 1024,
)

# Make app logs (minomi.*) visible – uvicorn only configures its own loggers.
_minomi_logger = logging.getLogger("minomi")
if not _minomi_logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(levelname)s [%(name)s] %(message)s"))
    _minomi_logger.addHandler(_handler)
_minomi_logger.setLevel(logging.INFO)

app = FastAPI(
    title=settings.app_name,
    version=__version__,
    max_body_size=MAX_REQUEST_BODY_BYTES,
    # Docs are served by custom routes below with self-hosted assets (no CDN).
    docs_url=None,
    redoc_url=None,
    description=(
        "Headless-CMS-Backend **minomi**. Liefert Inhalte (Seiten, Sammlungen, "
        "Blöcke, Layouts) für die öffentliche Website (Delivery-API) und die "
        "Verwaltungsoberfläche (Admin-API).\n\n"
        "Die Delivery-API ist öffentlich lesend; Schreib-Zugriffe erfordern "
        "eine Anmeldung (JWT) mit der Rolle *admin* oder *editor*."
    ),
    openapi_tags=[
        {"name": "Auth", "description": "Anmeldung per E-Mail/Passwort, JWT-Token."},
        {
            "name": "Users",
            "description": "Verwaltung der CMS-Nutzer (Admins & Editoren). Nur für Admins.",
        },
        {
            "name": "Media",
            "description": "Mediathek: Upload, Metadaten, Löschschutz (Editoren & Admins).",
        },
        {
            "name": "Components",
            "description": "Blöcke: wiederverwendbare Bausteine mit Felddefinitionen (Schreiben nur Admins).",
        },
        {
            "name": "Layouts",
            "description": "Layouts: Seitenstruktur aus Bereichen mit Nutzungsregeln (Schreiben nur Admins).",
        },
        {
            "name": "Collections",
            "description": "Sammlungen: Content-Typen mit Felddefinitionen (Schreiben nur Admins).",
        },
        {
            "name": "Entries",
            "description": "Einträge einer Sammlung (Editoren & Admins).",
        },
        {
            "name": "Pages",
            "description": "Seiten und Seitenelemente (Editoren & Admins).",
        },
        {"name": "System", "description": "Gesundheitscheck und API-Info."},
    ],
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

register_rate_limiting(app)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """German, readable validation errors in the ``{"detail": ...}`` format."""
    messages: list[str] = []
    for error in exc.errors():
        raw_loc = list(error.get("loc", ()))
        if raw_loc and raw_loc[0] in ("body", "query", "path"):
            raw_loc = raw_loc[1:]
        loc = raw_loc
        field = ".".join(str(part) for part in loc)
        message = _german_pydantic_message(error)
        messages.append(f"{field}: {message}" if field else message)
    return JSONResponse(
        status_code=422,
        content={"detail": "; ".join(messages) or "Ungültige Eingabe."},
    )


app.include_router(api_router, prefix=settings.api_v1_prefix)

# --- Self-hosted API documentation (no external CDN assets) ------------------
# Swagger UI and ReDoc are bundled in app/static/docs (with their licenses) and
# served from the same origin as the API. This removes the third-party script
# risk for the CMS origin (the JWT lives in localStorage).
_DOCS_DIR = Path(__file__).resolve().parent / "static" / "docs"
_DOCS_CSP = (
    "default-src 'none'; "
    "script-src 'self' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self' data:; "
    "connect-src 'self'; worker-src 'self' blob:; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


def _docs_headers() -> dict[str, str]:
    return {
        "Content-Security-Policy": _DOCS_CSP,
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "X-Frame-Options": "DENY",
    }


app.mount(
    "/docs-assets",
    StaticFiles(directory=str(_DOCS_DIR)),
    name="docs-assets",
)


@app.get("/docs", include_in_schema=False)
def swagger_ui() -> HTMLResponse:
    """Swagger UI with locally hosted assets (CSP-compatible, no CDN)."""
    html = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{settings.app_name} – API-Dokumentation</title>
  <link rel="stylesheet" href="/docs-assets/swagger-ui.css">
</head>
<body>
  <div id="swagger-ui"></div>
  <script src="/docs-assets/swagger-ui-bundle.js"></script>
  <script src="/docs-assets/swagger-ui-standalone-preset.js"></script>
  <script src="/docs-assets/swagger-ui-init.js"></script>
</body>
</html>
"""
    return HTMLResponse(html, headers=_docs_headers())


@app.get("/redoc", include_in_schema=False)
def redoc_ui() -> HTMLResponse:
    """ReDoc with locally hosted assets (CSP-compatible, no CDN)."""
    html = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{settings.app_name} – API-Referenz</title>
  <style>body {{ margin: 0; padding: 0; }}</style>
</head>
<body>
  <redoc spec-url="/openapi.json"></redoc>
  <script src="/docs-assets/redoc.standalone.js"></script>
</body>
</html>
"""
    return HTMLResponse(html, headers=_docs_headers())


# Public serving of uploaded files (media volume).
media_directory = Path(settings.media_dir)
media_directory.mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=str(media_directory)), name="media")


@app.get("/", summary="API-Info", tags=["System"])
def root() -> dict:
    """Returns basic information about the API."""
    return {
        "name": settings.app_name,
        "version": app.version,
        "documentation": "/docs",
        "api": settings.api_v1_prefix,
    }


@app.get("/healthz", summary="Gesundheitscheck", tags=["System"])
def healthz() -> dict:
    """Used e.g. by the Docker healthcheck."""
    return {"status": "ok"}
