from fastapi import FastAPI

from aise.web.routes import pages, phases


def register_routes(app: FastAPI) -> None:
    app.include_router(pages.router)
    app.include_router(phases.router)
