import sys

from todo.service import create_service


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    service = create_service()
    for title in args:
        service.add(title)
    print(f"{service.count} task(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
