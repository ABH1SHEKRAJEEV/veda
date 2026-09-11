"""
FastAPI application entry point.

Mounts all routers under /api/v1. Only the diplotype router is implemented
in this phase; phenoconversion and recommendation routers are stubs.
"""
from __future__ import annotations

from fastapi import FastAPI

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
