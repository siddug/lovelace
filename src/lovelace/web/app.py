"""FastAPI web application — REST API + HTMX dashboard."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from lovelace.web.api import router as api_router

logger = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"


def create_app(orchestrator: Any = None) -> FastAPI:
    """Create the FastAPI application.

    If orchestrator is provided, it is stored in app.state for use by routes.
    """
    app = FastAPI(
        title="Lovelace",
        description="Long-Living Agent Dashboard",
        version="0.1.0",
    )

    # Static files
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # Templates
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    app.state.templates = templates
    app.state.orchestrator = orchestrator

    # API routes
    app.include_router(api_router, prefix="/api")

    # Dashboard pages
    @app.get("/", response_class=HTMLResponse)
    async def dashboard(request: Request):
        return templates.TemplateResponse(request, "dashboard.html")

    @app.get("/tasks", response_class=HTMLResponse)
    async def tasks_page(request: Request):
        return templates.TemplateResponse(request, "tasks.html")

    @app.get("/memory", response_class=HTMLResponse)
    async def memory_page(request: Request):
        return templates.TemplateResponse(request, "memory.html")

    @app.get("/soul", response_class=HTMLResponse)
    async def soul_page(request: Request):
        return templates.TemplateResponse(request, "soul.html")

    @app.get("/cron", response_class=HTMLResponse)
    async def cron_page(request: Request):
        return templates.TemplateResponse(request, "cron.html")

    @app.get("/metrics", response_class=HTMLResponse)
    async def metrics_page(request: Request):
        return templates.TemplateResponse(request, "metrics.html")

    return app
