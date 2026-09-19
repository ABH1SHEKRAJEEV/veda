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

The response also carries a typed `effective_state`. When an interaction is
identified but its effect cannot be resolved with the sourced rules, the state
is 'insufficient_data' and `effective_phenotype` is the canonical
'indeterminate' term rather than the unadjusted genetic phenotype — this
endpoint reports the engine faithfully (it is the phenoconversion probe); the
/recommend pipeline is the one that hard-blocks a dosing action from such a
state.
"""
from __future__ import annotations

import logging
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.schemas.errors import (
    ConflictingSourceDataResponse,
    GenericErrorResponse,
    UnsupportedGeneResponse,
)
from app.schemas.phenoconvert import PhenoconvertRequest, PhenoconvertResponse
from app.services.phenoconversion_engine import (
    ConflictingSourceDataError,
    apply_phenoconversion,
    known_enzymes,
    known_medications_for_enzyme,
    score_to_band,
)

# Sourced phenotype vocabulary (star_alleles.csv metabolizer_phenotype
# values; 'indeterminate' included so engine-level disclosure stays possible).
_ALLOWED_PHENOTYPES = {
    "poor",
    "intermediate",
    "normal",
    "rapid",
    "ultrarapid",
    "indeterminate",
}

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post(
    "/phenoconvert",
    summary="Apply active medications to a genetic phenotype",
    response_model=PhenoconvertResponse,
    responses={
        200: {"model": PhenoconvertResponse},
        400: {"model": GenericErrorResponse},
        # Declared explicitly so the generated schema matches runtime behaviour:
        # main.py overrides FastAPI's default 422 handler to the generic
        # {error, message} body, so advertising `HTTPValidationError` would be
        # wrong, and 404/500 were previously undocumented entirely.
        404: {"model": UnsupportedGeneResponse},
        409: {"model": ConflictingSourceDataResponse},
        422: {"model": GenericErrorResponse},
        500: {"model": GenericErrorResponse},
    },
)
async def phenoconvert(request: PhenoconvertRequest) -> JSONResponse:
    """Compute the medication-adjusted effective phenotype."""
    try:
        gene_upper = request.gene.strip().upper()
        score = request.genetic_activity_score

        # --- Server-side whitelists (AGENTS.md Rule #8): gene and phenotype
        # --- against the reference vocabulary, medications against the
        # --- enzyme-interaction reference. Unknown values are rejected —
        # --- never silently treated as 'no interaction'. ---
        # An unknown gene means there is no sourced resource to answer about,
        # so it is a 404 `unsupported_combination` — consistent with
        # /diplotype and /recommend (API_SPEC.md: "Unsupported gene/drug
        # combinations return an explicit unsupported_combination response").
        # A *value* outside the vocabulary (phenotype, medication) stays a 400.
        if gene_upper not in known_enzymes():
            return JSONResponse(
                status_code=404,
                content=UnsupportedGeneResponse(
                    gene=request.gene,
                    message=(
                        f"Gene '{request.gene}' is not present in the "
                        f"enzyme-interaction reference table. No phenotype "
                        f"adjustment can be computed without a sourced "
                        f"reference row."
                    ),
                ).model_dump(),
            )
        if request.genetic_phenotype.strip().lower() not in _ALLOWED_PHENOTYPES:
            return JSONResponse(
                status_code=400,
                content=GenericErrorResponse(
                    error="invalid_input",
                    message=(
                        "genetic_phenotype must be one of the supported "
                        "phenotype categories"
                    ),
                ).model_dump(),
            )
        known_meds = known_medications_for_enzyme(gene_upper)
        for med in request.active_medications:
            if med.strip().lower() not in known_meds:
                return JSONResponse(
                    status_code=400,
                    content=GenericErrorResponse(
                        error="invalid_input",
                        message=(
                            f"medication '{med}' is not in the "
                            f"enzyme-interaction reference whitelist for "
                            f"gene '{request.gene}'."
                        ),
                    ).model_dump(),
                )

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
                effective_state=result.effective_state,
                genetic_activity_score=result.genetic_activity_score,
                effective_activity_score=result.effective_activity_score,
                phenoconversion_applied=result.phenoconversion_applied,
                contributing_edges=[e.to_dict() for e in result.contributing_edges],
                interaction_warnings=result.interaction_warnings,
                unresolved_reasons=result.unresolved_reasons,
                reasoning_path=result.reasoning_path,
            ).model_dump(),
        )

    except Exception:
        # Generic to the client (API_SPEC.md error handling: no stack traces,
        # paths or internal detail) but diagnosable server-side (Prompt 7 §4).
        logger.exception("Unhandled error in /phenoconvert")
        return JSONResponse(
            status_code=500,
            content=GenericErrorResponse(
                error="internal_error",
                message="An internal error occurred. Please try again.",
            ).model_dump(),
        )
