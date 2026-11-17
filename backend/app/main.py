"""FastAPI application entrypoint for Self-Host NAS Hub."""

from __future__ import annotations

from fastapi import FastAPI

from .routers import auth, backups, services, settings, shares, storage, system, wizard

app = FastAPI(
    title="Self-Host NAS Control Plane",
    version="1.0.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

app.include_router(auth.router)
app.include_router(wizard.router)
app.include_router(system.router)
app.include_router(storage.router)
app.include_router(services.router)
app.include_router(backups.router)
app.include_router(shares.router)
app.include_router(settings.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
