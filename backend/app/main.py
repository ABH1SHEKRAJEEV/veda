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
"""
from __future__ import annotations

import os

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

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
    client (AGENTS.md Rule #8, API_SPEC.md error handling)."""
    return JSONResponse(
        status_code=422,
        content={
            "error": "invalid_input",
            "message": "Request body failed validation. Check the API spec for the required fields.",
        },
    )
