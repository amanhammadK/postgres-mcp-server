"""Module entrypoint for `python -m pg_mcp_guard`."""

from __future__ import annotations

from pg_mcp_guard.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
