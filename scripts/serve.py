"""Run the HTTP API locally:  .venv/Scripts/python scripts/serve.py [--port 8000]

Uses sentinel.runtime.run, so on Windows the event loop is the SelectorEventLoop that
psycopg's async driver needs. On Linux (Docker / Hugging Face Spaces) plain
`uvicorn sentinel.api.app:app --host 0.0.0.0 --port 7860` works as well.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn  # noqa: E402

from sentinel.api.app import create_app, open_real_services  # noqa: E402
from sentinel.runtime import run  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO)
    server = uvicorn.Server(uvicorn.Config(create_app(open_real_services), host=args.host, port=args.port,
                                           loop="none", log_level="info"))
    run(server.serve())


if __name__ == "__main__":
    main()
