"""FastAPI entry point for Vetra."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes_auth import router as auth_router
from app.api.routes_scans import router as scans_router
from app.core.config import settings

app = FastAPI(title=settings.app_name, version=settings.app_version)

# The frontend runs on a local Vite port during development.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(scans_router)


@app.get("/api/health")
def health() -> dict[str, str]:
    """Return a simple health status."""
    return {"status": "ok", "service": "vetra-api"}
