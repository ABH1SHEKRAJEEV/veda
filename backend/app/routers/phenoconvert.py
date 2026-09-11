"""
FastAPI router for POST /api/v1/phenoconvert.

Compute effective phenotype given base phenotype + active medication list
(API_SPEC.md). The request may optionally carry genetic_activity_score; when
supplied, CYP2D6 rules apply numerically per DATA_MODEL_ADDENDUM.md §2. When
absent, only rules that are deterministic without a base score are applied
(strong → activity score 0 → poor); everything else is disclosed as a warning
rather than guessed (AGENTS.md Rules #2, #15).

genetic_phenotype is echoed unchanged; effective_phenotype is a separate
output field (AGENTS.md Rule #4).
"""
from __future__ import annotations

from typing import List, Optional
from pydantic import BaseModel, field_validator
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.services.phenoconversion_engine import (
    ConflictingSourceDataError,
    apply_phenoconversion,
    score_to_band,
)

router = APIRouter()


class PhenoconvertRequest(BaseModel):
    """Request body for POST /api/v1/phenoconvert (API_SPEC.md)."""

    gene: str
    genetic_phenotype: str
    active_medications: List[str] = []
    genetic_activity_score: Optional[float] = None

    @field_validator("gene", "genetic_phenotype")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be empty")
        return v

    @field_validator("active_medications")
    @classmethod
    def _meds_non_empty_items(cls, v: List[str]) -> List[str]:
        cleaned = [m.strip() for m in v]
        if any(not m for m in cleaned):
            raise ValueError("active_medications entries must not be empty")
        return cleaned


class PhenoconvertResponse(BaseModel):
    """Successful phenoconversion (HTTP 200)."""

    gene: str
    genetic_phenotype: str
    effective_phenotype: str
    genetic_activity_score: Optional[float]
    effective_activity_score: Optional[float]
    phenoconversion_applied: bool
    contributing_edges: List[dict]
    interaction_warnings: List[str]
    reasoning_path: List[str]


class ConflictingSourceDataResponse(BaseModel):
    """Explicit conflict-disclosure (HTTP 409) — G12."""

    error: str = "conflicting_source_data"
    message: str


class GenericErrorResponse(BaseModel):
    """Generic 4xx/5xx error (no stack traces, no internal paths)."""

    error: str
    message: str


@router.post(
    "/phenoconvert",
    summary="Apply active medications to a genetic phenotype",
    response_model=PhenoconvertResponse,
    responses={
        200: {"model": PhenoconvertResponse},
        409: {"model": ConflictingSourceDataResponse},
        400: {"model": GenericErrorResponse},
    },
)
async def phenoconvert(request: PhenoconvertRequest) -> JSONResponse:
    """Compute the medication-adjusted effective phenotype."""
    try:
        gene_upper = request.gene.strip().upper()
        score = request.genetic_activity_score

        # Phenotype-only input for CYP2D6: the strong rule is deterministic
        # without a base score (activity score → 0 → poor band); moderate
        # arithmetic is not applicable without a numeric base score.
        if gene_upper == "CYP2D6" and score is None:
            phenotype_lower = request.genetic_phenotype.strip().lower()
            if phenotype_lower == "poor":
                score = 0.0  # poor band ⇒ AS = 0 (CPIC 2021); deterministic
            else:
                return JSONResponse(
                    status_code=400,
                    content=GenericErrorResponse(
                        error="invalid_input",
                        message=(
                            "genetic_activity_score is required to apply "
                            "CYP2D6 phenoconversion rules to this phenotype. "
                            "Supply the numeric activity score from the "
                            "diplotype call."
                        ),
                    ).model_dump(),
                )

        try:
            result = apply_phenoconversion(
                gene=request.gene,
                genetic_phenotype=request.genetic_phenotype,
                genetic_activity_score=score,
                active_medications=request.active_medications,
            )
        except ConflictingSourceDataError:
            return JSONResponse(
                status_code=409,
                content=ConflictingSourceDataResponse(
                    error="conflicting_source_data",
                    message=(
                        "One or more active medications have interaction "
                        "strengths that are disputed across sources and have "
                        "not been adjudicated. This interaction cannot be "
                        "scored until resolved."
                    ),
                ).model_dump(),
            )

        return JSONResponse(
            status_code=200,
            content=PhenoconvertResponse(
                gene=result.gene,
                genetic_phenotype=result.genetic_phenotype,
                effective_phenotype=result.effective_phenotype,
                genetic_activity_score=result.genetic_activity_score,
                effective_activity_score=result.effective_activity_score,
                phenoconversion_applied=result.phenoconversion_applied,
                contributing_edges=[e.to_dict() for e in result.contributing_edges],
                interaction_warnings=result.interaction_warnings,
                reasoning_path=result.reasoning_path,
            ).model_dump(),
        )

    except Exception:
        # Do not leak internal errors (API_SPEC.md error handling)
        return JSONResponse(
            status_code=500,
            content=GenericErrorResponse(
                error="internal_error",
                message="An internal error occurred. Please try again.",
            ).model_dump(),
        )
