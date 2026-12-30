"""Application entry point: create the FastAPI app and include the routers."""
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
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
