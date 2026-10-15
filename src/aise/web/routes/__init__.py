from fastapi import FastAPI

from aise.web.routes import chat, events, files, pages, phases, trace


def register_routes(app: FastAPI) -> None:
    app.include_router(pages.router)
    app.include_router(phases.router)
    app.include_router(events.router)
    app.include_router(chat.router)
    app.include_router(files.router)
    app.include_router(trace.router)
