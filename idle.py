"""Convenient source-tree launcher for Windows and POSIX."""

import sys

if __name__ == "__main__":
    if sys.version_info < (3, 11):
        sys.exit("Python 3.11+ required")
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    from idle_intelligence.cli import main

    raise SystemExit(main())
