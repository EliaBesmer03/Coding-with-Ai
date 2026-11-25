from fastapi import FastAPI

from aise.web.routes import (
    events,
    files,
    history,
    maintenance,
    pages,
    phases,
    proposals,
    trace,
    workspace,
)


def register_routes(app: FastAPI) -> None:
    app.include_router(pages.router)
    app.include_router(workspace.router)
    app.include_router(phases.router)
    app.include_router(proposals.router)
    app.include_router(events.router)
    app.include_router(files.router)
    app.include_router(trace.router)
    app.include_router(history.router)
    app.include_router(maintenance.router)
