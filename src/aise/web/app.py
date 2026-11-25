"""FastAPI app factory: settings, security middleware, templates, routes (see SPEC-web-shell.md)."""

import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from aise.core import LLMClient

WEB = Path(__file__).parent
log = logging.getLogger("aise.web")

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "  # Mermaid SVGs and CodeMirror inject <style>
        "img-src 'self' data:; object-src 'none'; base-uri 'none'; "
        "frame-ancestors 'none'; form-action 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    # same-origin, not no-referrer: under no-referrer browsers send `Origin: null` for plain
    # form posts ("Create project"), which the same-origin check must then refuse
    "Referrer-Policy": "same-origin",
}
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass(frozen=True)
class Settings:
    workspaces: Path
    showcases: Path
    port: int = 8000
    stand_in: bool = False
    llm: LLMClient | None = None  # replaces the orchestrator's model (tests, demos)
    allowed_hosts: frozenset[str] = field(default_factory=frozenset)
    heartbeat_s: float = 15.0  # SSE keep-alive; also how often a closed tab is noticed

    def hosts(self) -> set[str]:
        return {f"127.0.0.1:{self.port}", f"localhost:{self.port}", *self.allowed_hosts}


templates = Jinja2Templates(directory=WEB / "templates")


def asset_url(name: str) -> str:
    """URL of an own static file with a content version, so browsers fetch it again after a
    change instead of running a cached copy (Safari caches heuristically without one)."""
    content = (WEB / "static" / name).read_bytes()
    return f"/static/{name}?v={hashlib.sha256(content).hexdigest()[:12]}"


templates.env.globals["asset_url"] = asset_url

_BOLD = re.compile(r"\*\*([^*\n]+)\*\*")
_CODE = re.compile(r"`([^`\n]+)`")


def inline_markdown(text: str) -> Markup:
    """Bold and inline code from agent messages; everything is escaped first, so no HTML from
    the model ever reaches the page."""
    safe = str(escape(text))
    safe = _BOLD.sub(r"<strong>\1</strong>", safe)
    return Markup(_CODE.sub(r"<code>\1</code>", safe))


templates.env.filters["md"] = inline_markdown


def render(request: Request, name: str, status_code: int = 200, **context: Any) -> HTMLResponse:
    projects = request.app.state.projects
    return templates.TemplateResponse(
        request,
        name,
        {"stand_in_phases": projects.stand_in_phases, **context},
        status_code=status_code,
    )


def create_app(settings: Settings) -> FastAPI:
    from aise.web.projects import ProjectRegistry
    from aise.web.routes import register_routes

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.projects = ProjectRegistry(settings)
    app.add_middleware(LocalOnlyMiddleware, settings=settings)
    app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")
    register_routes(app)

    from aise.store.errors import StoreError, UnsafePathError
    from aise.web.projects import ProjectError
    from aise.workflow import GateError, PhaseFailedError, WorkflowBusyError

    @app.exception_handler(ProjectError)
    async def project_error(request: Request, exc: ProjectError) -> Response:
        return error_response(request, exc.status_code, exc.message)

    @app.exception_handler(GateError)
    @app.exception_handler(WorkflowBusyError)
    @app.exception_handler(PhaseFailedError)  # a synchronous agent step (accept) refused
    async def conflict(request: Request, exc: Exception) -> Response:
        return error_response(request, 409, str(exc))

    @app.exception_handler(UnsafePathError)
    async def unsafe(request: Request, exc: Exception) -> Response:
        return error_response(request, 400, str(exc))

    @app.exception_handler(StoreError)
    async def store_error(request: Request, exc: Exception) -> Response:
        return error_response(request, 400, str(exc))

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> Response:
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        return error_response(request, 500, "Something went wrong. Details are in the server log.")

    return app


def error_response(request: Request, status_code: int, message: str) -> HTMLResponse:
    response = templates.TemplateResponse(
        request, "partials/error.html", {"message": message}, status_code=status_code
    )
    response.headers.update(SECURITY_HEADERS)
    return response


class LocalOnlyMiddleware(BaseHTTPMiddleware):
    """Only this machine: Host must be localhost (DNS rebinding), unsafe methods need a
    same-origin Origin or Referer (cross-site requests from other tabs)."""

    def __init__(self, app: Any, settings: Settings) -> None:
        super().__init__(app)
        self.hosts = settings.hosts()

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.headers.get("host") not in self.hosts:
            return self._forbidden("This server only answers requests for localhost.")
        if request.method in UNSAFE_METHODS and not self._same_origin(request):
            return self._forbidden("Cross-origin request refused.")
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    def _same_origin(self, request: Request) -> bool:
        origin = request.headers.get("origin")
        source = (origin if origin != "null" else None) or request.headers.get("referer")
        if not source:
            return False
        parts = urlsplit(source)
        return parts.scheme in ("http", "https") and parts.netloc in self.hosts

    @staticmethod
    def _forbidden(message: str) -> Response:
        return Response(message, status_code=403, media_type="text/plain", headers=SECURITY_HEADERS)
