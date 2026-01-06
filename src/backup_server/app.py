"""Main FastAPI application."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .config import settings
from .database import db
from .routers import dashboard, backups, config
from .scheduler import start_scheduler, stop_scheduler


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan events."""
    # Startup
    await db.connect()
    if settings.scheduler_enabled:
        await start_scheduler()
    yield
    # Shutdown
    await stop_scheduler()
    await db.close()


app = FastAPI(
    title="Backup Server",
    description="Web-based backup management for rsync and restic",
    version="0.1.0",
    lifespan=lifespan,
)

# Mount static files
static_path = Path(__file__).parent / "static"
static_path.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=static_path), name="static")

# Include routers
app.include_router(dashboard.router)
app.include_router(backups.router)
app.include_router(config.router)


@app.get("/health")
async def health_check():
    """Health check endpoint (no auth required)."""
    return {"status": "healthy"}
