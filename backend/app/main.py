"""FastAPI application entrypoint for Self-Host NAS Hub (API + Caddy fallback SPA)."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from .routers import auth, backups, notifications, services, settings, shares, storage, system, wizard
from .services.telegram_bot import start_background_guardian, stop_background_guardian


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    start_background_guardian()
    system.start_telemetry_sampler()
    try:
        yield
    finally:
        system.stop_telemetry_sampler()
        stop_background_guardian()


app = FastAPI(
    title="Self-Host NAS Control Plane",
    version="1.0.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    lifespan=_lifespan,
)

app.include_router(auth.router)
app.include_router(wizard.router)
app.include_router(system.router)
app.include_router(storage.router)
app.include_router(services.router)
app.include_router(backups.router)
app.include_router(shares.router)
app.include_router(settings.router)
app.include_router(notifications.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _get_dist_dir() -> Path:
    default_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    return Path(os.environ.get("SELFHOST_NAS_DIST", str(default_dist)))


@app.get("/{full_path:path}", include_in_schema=False)
def fallback_spa(full_path: str):
    """Serve built frontend SPA directly on :8090 if Caddy reverse proxy is offline."""
    if full_path == "api" or full_path.startswith("api/") or full_path == "files" or full_path.startswith("files/"):
        raise HTTPException(status_code=404, detail="Not found")

    dist_root = _get_dist_dir().resolve()
    index_file = dist_root / "index.html"
    if not index_file.is_file():
        raise HTTPException(status_code=404, detail="Frontend bundle not built")

    rel = full_path.lstrip("/")
    if rel:
        candidate = (dist_root / rel).resolve()
        if candidate.is_relative_to(dist_root) and candidate.is_file():
            headers = (
                {"Cache-Control": "public, max-age=31536000, immutable"}
                if rel.startswith(("assets/", "fonts/"))
                else {"Cache-Control": "no-cache, must-revalidate"}
            )
            return FileResponse(candidate, headers=headers)

    return FileResponse(index_file, headers={"Cache-Control": "no-cache, must-revalidate"})
