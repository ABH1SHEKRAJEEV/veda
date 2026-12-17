"""
FastAPI router for POST /api/v1/recommend.

Full pipeline: genotype + medications → dosing recommendation.

    diplotype_caller (numeric activity score, structured ambiguity)
      → phenoconversion_engine (CYP2D6 activity-score arithmetic)
        → recommendation_composer (guideline lookup from effective_phenotype)

Hard blocks enforced here (API_SPEC.md error handling + GOLDEN_CASES.md):
  - 404 unsupported_combination — gene/diplotype/guideline has no sourced row
  - 409 conflicting_source_data — BLOCKED-CONFLICTING interaction (G12),
    known_conflicts table lookup (generic conflict detection), or divergent
    duplicate guideline rows — all raised BEFORE any phenotype computation
  - 422 ambiguous — indeterminate diplotype (G5): recommendation absent
    entirely, genetic_phenotype null, never a guessed standard phenotype
No stack traces or internal details are ever returned to the client.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from app.schemas.errors import ConflictDetectedResponse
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
from app.services.diplotype_caller import call_diplotype, known_genes
from app.services.fhir_formatter import build_fhir_bundle
from app.services.known_conflicts import (
    check_diplotype_conflict,
    check_medication_conflict,
)
from app.services.phenoconversion_engine import (
    ConflictingSourceDataError,
    apply_phenoconversion,
    known_enzymes,
    known_medications_for_enzyme,
)
from app.services.recommendation_composer import (
    ConflictingGuidelineDataError,
    compose_recommendation,
    indication_required,
)

# Error codes per API_SPEC.md error-handling rules
_INDICATION_REQUIRED_ERROR = "indication_required"
_UNSUPPORTED_COMBINATION_ERROR = "unsupported_combination"
_INVALID_INPUT_ERROR = "invalid_input"

logger = logging.getLogger(__name__)


def _generic_400(message: str) -> JSONResponse:
    """Generic non-leaking 400 body (API_SPEC.md error handling)."""
    return JSONResponse(
        status_code=400,
        content=GenericErrorResponse(
            error=_INVALID_INPUT_ERROR, message=message
        ).model_dump(),
    )

router = APIRouter()


@router.post(
    "/recommend",
    summary="Genotype + medications → guideline-traceable dosing recommendation",
    response_model=RecommendationResponse,
    responses={
        200: {"model": RecommendationResponse},
        400: {"model": GenericErrorResponse},
        404: {"model": UnsupportedRecommendationResponse},
        409: {"model": ConflictDetectedResponse},
        # 422 is overloaded on this endpoint and both shapes are real, so both
        # are declared. The generic {error, message} variants are
        # `indication_required` and `insufficient_data`; the structured variant
        # is the ambiguity hard-block (never a dosing recommendation).
        422: {
            "model": AmbiguousRecommendationResponse,
            "description": (
                "Structured ambiguity hard-block. The generic "
                "{error, message} body is also returned here with "
                "error='indication_required' or error='insufficient_data'."
            ),
        },
        500: {"model": GenericErrorResponse},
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

        # --- Server-side whitelists (AGENTS.md Rule #8): gene against the
        # --- star-allele reference, medications against the enzyme-
        # --- interaction reference. Unknown values are rejected before any
        # --- business logic, never silently treated as 'no interaction'. ---
        # An unknown gene means there is no sourced resource to answer about,
        # so it is a 404 `unsupported_combination` — the same status
        # /diplotype returns for an unknown gene and the same status this
        # endpoint already returns for a gene/diplotype/drug with no sourced
        # row (API_SPEC.md error handling). A *value* outside the vocabulary
        # (medication, ancestry) stays a 400.
        if request.gene.strip().upper() not in known_genes():
            return JSONResponse(
                status_code=404,
                content=UnsupportedRecommendationResponse(
                    gene=request.gene,
                    target_drug=request.target_drug,
                    genotype_input=request.genotype_input,
                    message=(
                        f"Gene '{request.gene}' is not present in the "
                        f"star-allele reference table. No result can be "
                        f"returned without a sourced reference row."
                    ),
                ).model_dump(),
            )
        known_meds = known_medications_for_enzyme(request.gene)
        for med in request.active_medications:
            if med.strip().lower() not in known_meds:
                return _generic_400(
                    f"medication '{med}' is not in the enzyme-interaction "
                    f"reference whitelist for gene '{request.gene}'."
                )

        # --- Indication (addendum §3): required for pairs with indication-
        # --- specific branches; a required-but-missing indication is an
        # --- explicit 422 error, never a silent default branch. ---
        if indication_required(request.gene, request.target_drug) and not (
            request.indication and request.indication.strip()
        ):
            return JSONResponse(
                status_code=422,
                content=GenericErrorResponse(
                    error=_INDICATION_REQUIRED_ERROR,
                    message=(
                        f"indication is required for gene '{request.gene}' "
                        f"with drug '{request.target_drug}' because the CPIC "
                        f"guideline has indication-specific branches. Supply "
                        f"one of the sourced indication values."
                    ),
                ).model_dump(),
            )

        # --- known_conflicts: diplotype conflict check. Checked BEFORE the
        # --- diplotype call so a disputed genotype_input is hard-blocked
        # --- without any phenotype being computed. E.g. CYP2C19 *2/*17 →
        # --- 409 with both source positions shown side-by-side (no phenotype,
        # --- no recommendation). Future conflicts are added as CSV data rows,
        # --- never as code changes. ---
        dipl_conflict = check_diplotype_conflict(request.gene, request.genotype_input)
        if dipl_conflict is not None:
            return JSONResponse(
                status_code=409,
                content=ConflictDetectedResponse(
                    gene=request.gene,
                    entity=dipl_conflict.entity,
                    conflict_description=dipl_conflict.conflict_description,
                    source_a=dipl_conflict.source_a,
                    source_a_position=dipl_conflict.source_a_position,
                    source_b=dipl_conflict.source_b,
                    source_b_position=dipl_conflict.source_b_position,
                    message=(
                        f"The {request.gene} diplotype '{dipl_conflict.entity}' "
                        f"has an unresolved evidence conflict in the reference "
                        f"data. No phenotype or recommendation can be computed "
                        f"until the conflict is adjudicated. See source_a and "
                        f"source_b for the conflicting positions."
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
            if amb.recommendation_action == "no_recommendation":  # noqa: SIM102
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

        # --- known_conflicts: medication conflict check. Checked BEFORE
        # --- phenoconversion so a disputed medication interaction is hard-blocked
        # --- without any phenotype computation. E.g. CYP2D6 terbinafine →
        # --- 409 with both source positions shown side-by-side (no phenotype,
        # --- no recommendation). Generic lookup table replaces hardcoded rules. ---
        for med in request.active_medications:
            med_conflict = check_medication_conflict(request.gene, med)
            if med_conflict is not None:
                drug_display = med_conflict.entity[:1].upper() + med_conflict.entity[1:]
                return JSONResponse(
                    status_code=409,
                    content=ConflictDetectedResponse(
                        gene=request.gene,
                        entity=med_conflict.entity,
                        conflict_description=med_conflict.conflict_description,
                        source_a=med_conflict.source_a,
                        source_a_position=med_conflict.source_a_position,
                        source_b=med_conflict.source_b,
                        source_b_position=med_conflict.source_b_position,
                        message=(
                            f"{drug_display}'s {request.gene} inhibition strength is "
                            f"disputed across sources and has not been adjudicated. "
                            f"This interaction cannot be scored until resolved."
                        ),
                    ).model_dump(),
                )

        # --- Medication interactions: BLOCKED-CONFLICTING raises BEFORE any
        # --- phenotype computation (G12 fallback) ---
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
            indication=request.indication,
        )

        # --- Divergent candidate set (addendum §1) → present the candidates,
        # --- withhold the dosing text. A single-band recommendation may only be
        # --- composed when the candidates converge on the selected band.
        if composed.candidate_set_unresolved and composed.ambiguity is not None:
            amb = composed.ambiguity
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
                    # No phenotype is asserted: the candidates disagree, so
                    # echoing the provisional row band would anchor the reader
                    # on an answer the candidate set contradicts (Prompt 5 §4).
                    genetic_phenotype=None,
                    effective_phenotype=None,
                    recommendation=None,
                    evidence_level=None,
                    message=(
                        "Diplotype candidates do not resolve to a single "
                        "phenotype category, so no single dosing recommendation "
                        "can be provided. The candidate set is listed for "
                        "clinical review."
                    ),
                ).model_dump(),
            )

        # --- Unresolved interaction (typed state) → never a confident dosing
        # --- output. The engine identified an interaction it could not resolve,
        # --- so there is no definite effective phenotype; the composer has
        # --- hard-blocked. Degrade to the PRD's explicit 'insufficient data'
        # --- state instead of guessing (AGENTS.md Rules #2/#15).
        if composed.insufficient_data:
            # The evidence gap is named explicitly (the medication and enzyme the
            # caller supplied) — it is the caller's own input, not internal
            # detail, and §9 of the cascade audit requires it be exposed rather
            # than hidden behind a generic message.
            gap = "; ".join(pheno.unresolved_reasons) or "interaction unresolved"
            return JSONResponse(
                status_code=422,
                content=GenericErrorResponse(
                    error="insufficient_data",
                    message=(
                        "An active medication interacts with the queried gene, "
                        "but its effect cannot be resolved with the sourced "
                        f"reference rules: {gap}. No definite effective "
                        "phenotype and no dosing recommendation can be "
                        "provided. Clinical review required."
                    ),
                ).model_dump(),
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

        # candidate_set ambiguity (addendum §1) travels with the 200: structured
        # candidates + action, never a single confident look. Computed once and
        # shared by the JSON body and the FHIR bundle so the two cannot disagree.
        ambiguity_payload = (
            {
                "ambiguity_type": composed.ambiguity.ambiguity_type,
                "candidate_diplotypes": composed.ambiguity.candidate_diplotypes,
                "candidate_phenotypes": composed.ambiguity.candidate_phenotypes,
                "recommendation_action": composed.ambiguity.recommendation_action,
            }
            if composed.is_ambiguous and composed.ambiguity is not None
            else None
        )
        contributing_edges_payload = [e.to_dict() for e in pheno.contributing_edges]
        reasoning_path = composed.reasoning_path + ancestry_reasoning

        # --- FHIR R4 output (ARCHITECTURE.md: "FHIR Formatter — pure data
        # --- transformation, no clinical logic"). A pure function of the
        # --- clinical fields assembled above, run only once every one of them
        # --- is final, so the bundle cannot contradict the JSON it ships
        # --- beside. It fabricates no terminology and no patient identity.
        fhir_resource = build_fhir_bundle(
            gene=diplotype.gene,
            target_drug=request.target_drug,
            diplotype=diplotype.diplotype,
            genetic_phenotype=diplotype.genetic_phenotype,
            genetic_activity_score=diplotype.activity_score,
            effective_phenotype=pheno.effective_phenotype,
            effective_activity_score=pheno.effective_activity_score,
            effective_state=pheno.effective_state,
            phenoconversion_applied=pheno.phenoconversion_applied,
            contributing_edges=contributing_edges_payload,
            interaction_warnings=composed.interaction_warnings,
            recommendation=composed.recommendation,
            evidence_level=composed.evidence_level or "",
            recommendation_action=composed.recommendation_action,
            is_ambiguous=composed.is_ambiguous,
            ambiguity=ambiguity_payload,
            evidence_sources=composed.evidence_sources,
            reasoning_path=reasoning_path,
            ancestry_coverage=ancestry_coverage_payload,
        )

        response = RecommendationResponse(
            gene=diplotype.gene,
            target_drug=request.target_drug,
            diplotype=diplotype.diplotype,
            genetic_phenotype=diplotype.genetic_phenotype,
            genetic_activity_score=diplotype.activity_score,
            effective_phenotype=pheno.effective_phenotype,
            effective_activity_score=pheno.effective_activity_score,
            phenoconversion_applied=pheno.phenoconversion_applied,
            effective_state=pheno.effective_state,
            contributing_edges=contributing_edges_payload,
            interaction_warnings=composed.interaction_warnings,
            recommendation=composed.recommendation or "",
            evidence_level=composed.evidence_level or "",
            recommendation_action=composed.recommendation_action,
            is_ambiguous=composed.is_ambiguous,
            evidence_sources=composed.evidence_sources,
            ambiguity=ambiguity_payload,
            reasoning_path=reasoning_path,
            ancestry_coverage=ancestry_coverage_payload,
            fhir_resource=fhir_resource,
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

    except ConflictingGuidelineDataError as exc:
        # Prompt 5 §2: divergent duplicate guideline rows are refused, never
        # resolved by dictionary overwrite.
        return JSONResponse(
            status_code=409,
            content=ConflictingSourceDataResponse(
                error="conflicting_source_data",
                message=(
                    "The CPIC guideline reference carries divergent rows for "
                    "this branch and cannot be resolved without adjudication. "
                    f"{exc}"
                ),
            ).model_dump(),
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
    except HTTPException:
        raise  # FastAPI's own validation errors keep the generic 422 contract
    except Exception:
        # Generic to the client (API_SPEC.md error handling: no stack traces,
        # paths or internal detail) but diagnosable server-side (Prompt 7 §4).
        logger.exception("Unhandled error in /recommend")
        return JSONResponse(
            status_code=500,
            content=GenericErrorResponse(
                error="internal_error",
                message="An internal error occurred. Please try again.",
            ).model_dump(),
        )
