"""Bundles all endpoint routers into a single API router (version 1)."""
from fastapi import APIRouter

from app.api.v1.endpoints import (
    auth,
    collections,
    components,
    entries,
    layouts,
    media,
    pages,
    users,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(media.router)
api_router.include_router(components.router)
api_router.include_router(layouts.router)
api_router.include_router(collections.router)
api_router.include_router(entries.router)
api_router.include_router(pages.router)
