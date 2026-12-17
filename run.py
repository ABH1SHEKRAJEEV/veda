#!/usr/bin/env python
"""VEDA unified launcher — one command, one origin.

    python run.py              # unified: builds the UI, serves UI + API on :8000
    python run.py --dev        # dev: backend :8000 + Vite dev server :5173
    python run.py --port 9000  # unified mode on a different port
    python run.py --no-build   # serve whatever is already in frontend/dist
    python run.py --reload     # uvicorn auto-reload (backend edits)

Both modes serve the frontend and the API from ONE origin, so no CORS
configuration is needed (the backend disables CORS unless ALLOWED_ORIGIN names a
real frontend origin — SECURITY.md):

  * unified — FastAPI serves the built SPA at `/` and the API at `/api/v1`
    (backend/app/main.py, "Unified single-origin serving"). Best for a demo:
    one process, one URL, nothing to coordinate.
  * --dev   — the Vite dev server proxies `/api` to the backend
    (frontend/vite.config.ts), so the browser still only talks to its own
    origin. Use this while editing the UI.

This script only orchestrates processes; it contains no application logic and
no secret. Every failure is reported explicitly rather than retried silently.
"""
from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

ROOT = Path(__file__).resolve().parent
BACKEND_DIR = ROOT / "backend"
FRONTEND_DIR = ROOT / "frontend"
FRONTEND_DIST = FRONTEND_DIR / "dist"

#: Port the Vite dev proxy forwards `/api` to (frontend/vite.config.ts). Changing
#: it requires editing that target too, so --dev refuses anything else.
PROXY_TARGET_PORT = 8000


def _fail(message: str) -> NoReturn:
    print(f"\n  x {message}\n", file=sys.stderr)
    raise SystemExit(1)


def _npm() -> str:
    # Windows resolves npm to npm.cmd; shutil.which handles both platforms.
    found = shutil.which("npm")
    if not found:
        _fail("npm was not found on PATH. Install Node.js, then re-run.")
    return found


def _port_in_use(port: int) -> bool:
    """True if something is already listening on `port`.

    Checked before starting so a stale server from an earlier run produces a
    clear message instead of a bind error mid-demo.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _require_port_free(port: int) -> None:
    if _port_in_use(port):
        _fail(
            f"port {port} is already in use — stop the process using it "
            f"(a previous run.py or uvicorn?) and try again."
        )


def build_frontend() -> None:
    """Build the shareable UI. Fails loudly rather than serving a stale bundle."""
    if not (FRONTEND_DIR / "node_modules").is_dir():
        _fail(
            "frontend/node_modules is missing. Run:\n"
            "      cd frontend && npm install"
        )

    print("  - building frontend (typecheck + vite build)...")
    result = subprocess.run([_npm(), "run", "build"], cwd=FRONTEND_DIR)
    if result.returncode != 0:
        _fail("frontend build failed (see output above). Nothing was started.")

    if not (FRONTEND_DIST / "index.html").is_file():
        _fail(f"build completed but {FRONTEND_DIST / 'index.html'} is missing.")


def uvicorn_command(port: int, *, reload: bool) -> list[str]:
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
    ]
    if reload:
        command.append("--reload")
    return command


def run_unified(port: int, *, build: bool, reload: bool) -> None:
    if build:
        build_frontend()

    if not (FRONTEND_DIST / "index.html").is_file():
        # The API still runs; it just won't serve a UI. Say so instead of
        # presenting a half-working app.
        print(
            "  ! no frontend build found — serving the API only. "
            "Run without --no-build to build it."
        )

    _require_port_free(port)
    print(f"\n  VEDA is running at http://localhost:{port}")
    print("  - UI:  /")
    print("  - API: /api/v1  (docs at /docs)")
    print("  - no CORS configuration needed: both are this origin\n")
    print("  Press Ctrl+C to stop.\n")

    subprocess.run(uvicorn_command(port, reload=reload), cwd=BACKEND_DIR, check=False)


def run_dev(port: int, *, reload: bool) -> None:
    if port != PROXY_TARGET_PORT:
        _fail(
            f"--dev uses the Vite proxy, which targets port {PROXY_TARGET_PORT} "
            f"(frontend/vite.config.ts). Use --port only in unified mode."
        )
    _require_port_free(port)

    env = dict(os.environ)
    # The dev server proxies /api, so the backend must not also serve a (possibly
    # stale) build at `/` and create two ways to reach the UI.
    env["SERVE_FRONTEND"] = "0"

    print(f"\n  starting backend on http://localhost:{port} (API only)...")
    backend = subprocess.Popen(
        uvicorn_command(port, reload=reload), cwd=BACKEND_DIR, env=env
    )

    print("  starting Vite dev server (UI + /api proxy)...")
    try:
        # Foreground: Ctrl+C stops the dev server, and the backend is stopped in
        # the `finally` below.
        subprocess.run([_npm(), "run", "dev"], cwd=FRONTEND_DIR, check=False)
    finally:
        backend.terminate()
        try:
            backend.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover - defensive
            backend.kill()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run VEDA (frontend + backend) as one origin.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--dev", action="store_true", help="Vite dev server + backend")
    parser.add_argument("--port", type=int, default=8000, help="backend port (default 8000)")
    parser.add_argument("--no-build", action="store_true", help="skip the frontend build")
    parser.add_argument("--reload", action="store_true", help="backend auto-reload")
    args = parser.parse_args()

    if not (BACKEND_DIR / "app" / "main.py").is_file():
        _fail(f"backend not found at {BACKEND_DIR / 'app' / 'main.py'}")

    if args.dev:
        run_dev(args.port, reload=args.reload)
    else:
        run_unified(args.port, build=not args.no_build, reload=args.reload)


if __name__ == "__main__":
    main()
