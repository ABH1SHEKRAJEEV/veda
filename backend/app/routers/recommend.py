"""
FastAPI router for POST /api/v1/recommend.

Full pipeline: genotype + medications → dosing recommendation.

    diplotype_caller (numeric activity score, structured ambiguity)
      → phenoconversion_engine (CYP2D6 activity-score arithmetic)
        → recommendation_composer (guideline lookup from effective_phenotype)

Hard blocks enforced here (API_SPEC.md error handling + GOLDEN_CASES.md):
  - 404 unsupported_combination — gene/diplotype/guideline has no sourced row
  - 409 conflicting_source_data — BLOCKED-CONFLICTING interaction (G12),
    raised BEFORE any phenotype computation
  - 422 ambiguous — indeterminate diplotype (G5): recommendation absent
    entirely, genetic_phenotype null, never a guessed standard phenotype
No stack traces or internal details are ever returned to the client.
"""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.schemas.recommend import (
    AmbiguousRecommendationResponse,
    AncestryCoverage,
    ConflictingSourceDataResponse,
    GenericErrorResponse,
    RecommendRequest,
    RecommendationResponse,
    UnsupportedRecommendationResponse,
)
from app.services.ancestry_coverage import (
    AncestryInputError,
    evaluate_ancestry_coverage,
    validate_ancestry_input,
)
from app.services.diplotype_caller import call_diplotype
from app.services.phenoconversion_engine import (
    ConflictingSourceDataError,
    apply_phenoconversion,
)
from app.services.recommendation_composer import compose_recommendation

router = APIRouter()


@router.post(
    "/recommend",
    summary="Genotype + medications → guideline-traceable dosing recommendation",
    response_model=RecommendationResponse,
    responses={
        200: {"model": RecommendationResponse},
        404: {"model": UnsupportedRecommendationResponse},
        409: {"model": ConflictingSourceDataResponse},
        422: {"model": AmbiguousRecommendationResponse},
        400: {"model": GenericErrorResponse},
    },
)
async def recommend(request: RecommendRequest) -> JSONResponse:
    """Run the full diplotype → phenoconversion → recommendation pipeline."""
    try:
        # --- Layer 4: server-side ancestry input validation (addendum §6.3,
        # --- AGENTS.md Rule #8) — BEFORE any business logic. Anything outside
        # --- the canonical vocabulary is rejected, never coerced. ---
        ancestry_label = None
        if request.self_reported_ancestry is not None:
            try:
                ancestry_label = validate_ancestry_input(
                    request.self_reported_ancestry
                )
            except AncestryInputError:
                return JSONResponse(
                    status_code=400,
                    content=GenericErrorResponse(
                        error="invalid_input",
                        message=(
                            "self_reported_ancestry must be one of the "
                            "supported ancestry labels (see the canonical "
                            "vocabulary in DATA_MODEL_ADDENDUM.md §6.3)."
                        ),
                    ).model_dump(),
                )

        diplotype = call_diplotype(
            gene=request.gene,
            genotype_input=request.genotype_input,
        )

        # --- Gene or diplotype not in reference ---
        if not diplotype.found:
            return JSONResponse(
                status_code=404,
                content=UnsupportedRecommendationResponse(
                    gene=request.gene,
                    target_drug=request.target_drug,
                    genotype_input=request.genotype_input,
                    message=(
                        f"Gene '{request.gene}' or diplotype "
                        f"'{request.genotype_input}' is not present in the "
                        f"star-allele reference table. No result can be "
                        f"returned without a sourced reference row."
                    ),
                ).model_dump(),
            )

        # --- Indeterminate ambiguity → hard block (G5) ---
        if diplotype.is_ambiguous and diplotype.ambiguity is not None:
            amb = diplotype.ambiguity
            if amb.recommendation_action == "no_recommendation":
                return JSONResponse(
                    status_code=422,
                    content=AmbiguousRecommendationResponse(
                        gene=request.gene,
                        target_drug=request.target_drug,
                        is_ambiguous=True,
                        ambiguity_type=amb.ambiguity_type,
                        candidate_diplotypes=amb.candidate_diplotypes,
                        candidate_phenotypes=amb.candidate_phenotypes,
                        recommendation_action=amb.recommendation_action,
                        genetic_phenotype=None,
                        effective_phenotype=None,
                        recommendation=None,
                        evidence_level=None,
                        message=(
                            "Diplotype does not map to a defined phenotype "
                            "category. No recommendation can be provided; "
                            "clinical review required."
                        ),
                    ).model_dump(),
                )

        # --- Medication interactions: BLOCKED-CONFLICTING raises BEFORE any
        # --- phenotype computation (G12) ---
        pheno = apply_phenoconversion(
            gene=diplotype.gene,
            genetic_phenotype=diplotype.genetic_phenotype,
            genetic_activity_score=diplotype.activity_score,
            active_medications=request.active_medications,
        )

        composed = compose_recommendation(
            gene=diplotype.gene,
            target_drug=request.target_drug,
            genetic_phenotype=diplotype.genetic_phenotype,
            pheno=pheno,
            ambiguity=diplotype.ambiguity,
            diplotype_reasoning=diplotype.reasoning_path,
        )

        # --- No sourced guideline row for this gene/drug/phenotype ---
        if composed.unsupported:
            return JSONResponse(
                status_code=404,
                content=UnsupportedRecommendationResponse(
                    gene=request.gene,
                    target_drug=request.target_drug,
                    genotype_input=request.genotype_input,
                    message=(
                        f"No sourced guideline row for gene "
                        f"'{request.gene}', drug '{request.target_drug}', "
                        f"phenotype '{composed.effective_phenotype}'. "
                        f"No recommendation can be composed without one."
                    ),
                ).model_dump(),
            )

        # --- Layer 4: additive, disclosure-only ancestry evidence-coverage
        # --- (addendum §6.2). Computed AFTER all clinical fields are final;
        # --- it never modifies them and never hard-blocks. Omitted entirely
        # --- when self_reported_ancestry was not supplied. ---
        ancestry_coverage_payload = None
        ancestry_reasoning: list = []
        if ancestry_label is not None:
            coverage = evaluate_ancestry_coverage(
                gene=diplotype.gene,
                diplotype_str=diplotype.diplotype,
                ancestry_input=ancestry_label,
            )
            ancestry_reasoning = coverage.reasoning_entries
            ancestry_coverage_payload = AncestryCoverage(
                self_reported_ancestry=coverage.self_reported_ancestry,
                status=coverage.status,
                detail=coverage.detail,
            ).model_dump()

        response = RecommendationResponse(
            gene=diplotype.gene,
            target_drug=request.target_drug,
            diplotype=diplotype.diplotype,
            genetic_phenotype=diplotype.genetic_phenotype,
            genetic_activity_score=diplotype.activity_score,
            effective_phenotype=pheno.effective_phenotype,
            effective_activity_score=pheno.effective_activity_score,
            phenoconversion_applied=pheno.phenoconversion_applied,
            contributing_edges=[
                e.to_dict() for e in pheno.contributing_edges
            ],
            interaction_warnings=composed.interaction_warnings,
            recommendation=composed.recommendation or "",
            evidence_level=composed.evidence_level or "",
            recommendation_action=composed.recommendation_action,
            is_ambiguous=False,
            reasoning_path=composed.reasoning_path + ancestry_reasoning,
            ancestry_coverage=ancestry_coverage_payload,
        )
        payload = response.model_dump()
        # §6.2: ancestry_coverage is OMITTED ENTIRELY (not null) when ancestry
        # was not supplied. Other nullable fields keep their existing presence
        # semantics (e.g. range-score activity scores serialize as null).
        if ancestry_coverage_payload is None:
            payload.pop("ancestry_coverage", None)

        return JSONResponse(
            status_code=200,
            content=payload,
        )

    except ConflictingSourceDataError as exc:
        # G12: explicit conflict-disclosure — no phenotype, no recommendation.
        # Sentence-case the drug name for the clinician-facing message.
        drug_display = exc.drug_name[:1].upper() + exc.drug_name[1:]
        return JSONResponse(
            status_code=409,
            content=ConflictingSourceDataResponse(
                error="conflicting_source_data",
                message=(
                    f"{drug_display}'s CYP2D6 inhibition strength is "
                    f"disputed across sources and has not been adjudicated. "
                    f"This interaction cannot be scored until resolved."
                ),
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
