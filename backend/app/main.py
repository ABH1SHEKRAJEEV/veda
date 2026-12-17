"""
FastAPI application entry point.

Mounts all routers under /api/v1.

Error-handling contract (API_SPEC.md): every 4xx/5xx body is the generic,
non-leaking {"error": ..., "message": ...} shape — no stack traces, no
internal paths, no database text. Request-validation failures (FastAPI's
default 422 would echo field paths and pydantic details) are overridden here
so malformed input gets the same generic contract as every other error.

CORS (SECURITY.md): configured restrictively from the ALLOWED_ORIGIN
environment variable — never a wildcard. An unset/placeholder variable
disables browser cross-origin access entirely rather than falling back to
"*".

Single-origin operation: when a frontend build is present, the same app also
serves it at `/` (see "Unified single-origin serving" below), so the UI and the
API share one origin. That removes the CORS question entirely for local runs
and is additive only — the endpoint surface and every error response are
identical with or without a build on disk.
"""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.routing import Match, Mount

from app.routers.diplotype import router as diplotype_router
from app.routers.phenoconvert import router as phenoconvert_router
from app.routers.recommend import router as recommend_router

app = FastAPI(
    title="VEDA — Variant & Enzyme Drug-response Analytics",
    version="0.1.0",
    description=(
        "Pharmacogenomic clinical decision-support API. "
        "See ARCHITECTURE.md and API_SPEC.md for full contract details."
    ),
)

app.include_router(diplotype_router, prefix="/api/v1")
app.include_router(phenoconvert_router, prefix="/api/v1")
app.include_router(recommend_router, prefix="/api/v1")

# ---------------------------------------------------------------------------
# CORS — restrictive by default (SECURITY.md)
# ---------------------------------------------------------------------------
_ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", "").strip()

# An origin value that must never be honoured. SECURITY.md is explicit: CORS is
# "configured restrictively to only the deployed frontend origin, not
# wildcard". Passing "*" through to Starlette's `allow_origins` would emit
# `Access-Control-Allow-Origin: *` — i.e. development convenience (or a
# misconfigured deploy) would silently become an unsafe production
# configuration. A wildcard is therefore treated exactly like an unset or
# placeholder value: CORS is disabled entirely rather than opened up.
_UNSAFE_ORIGIN_VALUES = {"*", "null"}

if (
    _ALLOWED_ORIGIN
    and _ALLOWED_ORIGIN not in _UNSAFE_ORIGIN_VALUES
    and not _ALLOWED_ORIGIN.startswith("your-")
):
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[_ALLOWED_ORIGIN],
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
# Unset/placeholder/wildcard => no CORS middleware: browsers get no cross-origin
# permission at all. Never default to "*".

# ---------------------------------------------------------------------------
# Generic validation-error contract (API_SPEC.md)
# ---------------------------------------------------------------------------


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Malformed request bodies get the same generic error body as every
    other failure — field paths and pydantic internals never reach the
    client (engineering rule 8, API_SPEC.md error handling)."""
    return JSONResponse(
        status_code=422,
        content={
            "error": "invalid_input",
            "message": "Request body failed validation. Check the API spec for the required fields.",
        },
    )


# ---------------------------------------------------------------------------
# Unified single-origin serving (optional)
# ---------------------------------------------------------------------------
# TECH_STACK.md deploys the frontend and the backend separately
# (Vercel/Netlify + Render/Railway), so this mount is not part of the deployed
# topology and nothing requires it: the API contract is byte-identical with or
# without it. It exists so a local run serves the built UI and the API from ONE
# origin — `python run.py`, or `uvicorn app.main:app` after
# `npm --prefix frontend run build` — which is what makes the browser demo work
# without any CORS configuration, since CORS here is deliberately disabled
# unless ALLOWED_ORIGIN names the real frontend origin (SECURITY.md).

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_FRONTEND_DIST = _REPO_ROOT / "frontend" / "dist"

#: Values of SERVE_FRONTEND that switch the mount off (API-only backend work).
_DISABLED_VALUES = {"0", "false", "no", "off"}


def is_api_path(path: str) -> bool:
    """True for the API's own namespace (`/api`, `/api/...`), never the SPA."""
    return path == "/api" or path.startswith("/api/")


class UnifiedFrontendMount(Mount):
    """Mount the built SPA at `/` and never match an `/api` path.

    A plain mount at `/` matches every path regardless of method, so it would
    swallow the API's own answers: unknown API paths would become the static
    app's 404 and a documented endpoint called with the wrong method would stop
    being 405 (both are pinned by `tests/test_api_contract.py`). Returning
    `Match.NONE` for `/api` keeps routing byte-identical to a deployment with no
    frontend build present — the API contract cannot depend on whether a build
    happens to be on disk.

    The guard lives on the route's `matches()` (not on `StaticFiles`, which in
    this Starlette version is a plain ASGI app rather than a route) because
    `matches()` is what the router consults before dispatching.
    """

    def matches(self, scope: dict) -> tuple[Match, dict]:
        if is_api_path(scope.get("path", "")):
            return Match.NONE, {}
        return super().matches(scope)


def mount_frontend(target: FastAPI, dist: Path) -> None:
    """Serve the built SPA from `dist` at `/` on `target`.

    Registered last, so the API's routes always win, and appended as a route
    rather than via `app.mount()` so that the `/api` guard above is the one the
    router consults.
    """
    target.router.routes.append(
        UnifiedFrontendMount(
            "/",
            app=StaticFiles(directory=str(dist), html=True),
            name="frontend",
        )
    )


def resolve_frontend_dist() -> Path | None:
    """The frontend build to serve, or None when there is nothing to serve.

    Returns None — leaving the app API-only — when the build is absent (a fresh
    clone: `dist/` is git-ignored), when `SERVE_FRONTEND` disables it, or when a
    configured `FRONTEND_DIST` does not contain a served `index.html`.
    """
    if os.environ.get("SERVE_FRONTEND", "").strip().lower() in _DISABLED_VALUES:
        return None

    configured = os.environ.get("FRONTEND_DIST", "").strip()
    dist = Path(configured) if configured else _DEFAULT_FRONTEND_DIST
    return dist if (dist / "index.html").is_file() else None


_frontend_dist = resolve_frontend_dist()

if _frontend_dist is not None:
    mount_frontend(app, _frontend_dist)
