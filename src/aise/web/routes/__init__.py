from fastapi import FastAPI

from aise.web.routes import pages


def register_routes(app: FastAPI) -> None:
    app.include_router(pages.router)
