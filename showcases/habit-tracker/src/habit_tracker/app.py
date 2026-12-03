# @trace -> UC-6, REQ-4, REQ-7, CON-1, CON-2
from habit_tracker.application import Application


def main() -> None:
    Application().start()


if __name__ == "__main__":
    main()
