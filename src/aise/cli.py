"""Command line: `aise serve` starts the local web interface."""

import argparse
from pathlib import Path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="aise", description="AI-assisted software engineering")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="start the web interface on this machine")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--workspaces", type=Path, default=Path("workspaces"))
    serve.add_argument("--showcases", type=Path, default=Path("showcases"))
    serve.add_argument(
        "--stand-in", action="store_true", help="use stand-in phase agents (no real phase work)"
    )
    args = parser.parse_args(argv)

    import uvicorn

    from aise.web.app import Settings, create_app

    settings = Settings(
        workspaces=args.workspaces, showcases=args.showcases, port=args.port, stand_in=args.stand_in
    )
    print(f"aise is running on http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
    # open live-activity streams (SSE) must not keep Ctrl+C waiting forever
    uvicorn.run(
        create_app(settings),
        host="127.0.0.1",
        port=args.port,
        log_level="warning",
        timeout_graceful_shutdown=3,
    )


if __name__ == "__main__":
    main()
