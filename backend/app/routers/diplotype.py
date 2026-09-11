"""
FastAPI router for POST /api/v1/diplotype.

Validates input, calls the DiplotypeCaller service, and returns the
appropriate response model. All business logic lives in the service;
this module only handles HTTP concerns.

Error handling (API_SPEC.md):
  - 422 for ambiguous input
  - 404 for unsupported gene/diplotype
  - Generic 400 for invalid request fields
  - No stack traces or internal details ever returned to the client
"""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.schemas.diplotype import (
    AmbiguousDiplotypeResponse,
    DiplotypeRequest,
    DiplotypeResponse,
    GenericErrorResponse,
    UnsupportedDiplotypeResponse,
)
from app.services.diplotype_caller import call_diplotype

router = APIRouter()


@router.post(
    "/diplotype",
    summary="Resolve genotype to star-allele diplotype and genetic phenotype",
    response_model=DiplotypeResponse,
    responses={
        200: {"model": DiplotypeResponse},
        404: {"model": UnsupportedDiplotypeResponse},
        422: {"model": AmbiguousDiplotypeResponse},
        400: {"model": GenericErrorResponse},
    },
)
async def resolve_diplotype(request: DiplotypeRequest) -> JSONResponse:
    """
    Resolve a gene + diplotype string to the genetic (base) metabolizer
    phenotype.

    - Returns 200 with confidence='high' and is_ambiguous=false when the
      diplotype resolves unambiguously against the seed reference table.
    - Returns 422 with is_ambiguous=true and the full ambiguous_alternatives
      list when the input cannot be resolved with confidence.
    - Returns 404 with error='unsupported_combination' when the gene or
      diplotype is not present in the seed reference table.

    The response always includes a non-empty reasoning_path referencing the
    specific seed-data row that produced the result (AGENTS.md Rule #3).
    The returned genetic_phenotype reflects the genotype alone and is never
    merged with any medication-adjusted value (AGENTS.md Rule #4).
    """
    try:
        result = call_diplotype(
            gene=request.gene,
            genotype_input=request.genotype_input,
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

    # --- Gene or diplotype not in reference ---
    if not result.found:
        return JSONResponse(
            status_code=404,
            content=UnsupportedDiplotypeResponse(
                gene=request.gene,
                genotype_input=request.genotype_input,
                message=(
                    f"Gene '{request.gene}' or diplotype '{request.genotype_input}' "
                    f"is not present in the star-allele reference table. "
                    f"No result can be returned without a sourced reference row."
                ),
            ).model_dump(),
        )

    # --- Ambiguous diplotype ---
    if result.is_ambiguous:
        return JSONResponse(
            status_code=422,
            content=AmbiguousDiplotypeResponse(
                gene=request.gene,
                is_ambiguous=True,
                ambiguous_alternatives=result.ambiguous_alternatives,
                message=(
                    "Diplotype phase could not be resolved with available input. "
                    "Clinical confirmation required."
                ),
            ).model_dump(),
        )

    # --- Unambiguous resolution ---
    return JSONResponse(
        status_code=200,
        content=DiplotypeResponse(
            gene=request.gene,
            diplotype=result.diplotype,
            genetic_phenotype=result.genetic_phenotype,
            confidence=result.confidence,
            is_ambiguous=False,
            ambiguous_alternatives=[],
            reasoning_path=result.reasoning_path,
        ).model_dump(),
    )
