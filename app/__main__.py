import sys

if sys.version_info < (3, 12):  # noqa: UP036 - friendly message instead of a syntax error
    sys.exit("RepostKit needs Python 3.12 or newer (3.13+ recommended).")

try:
    from app.main import main
except TypeError as exc:  # pragma: no cover - depends on the interpreter build
    if "unhashable type" in str(exc):
        sys.exit(
            f"Python {sys.version.split()[0]} has a known typing bug that breaks aiogram.\n"
            "Please upgrade to the latest Python 3.12.x, or use Python 3.13 / 3.14."
        )
    raise

if __name__ == "__main__":
    sys.exit(main())
