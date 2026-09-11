"""
Pydantic schemas for the /recommend endpoint.

All request and response fields are defined here. The schemas enforce strict
input validation before any business logic runs (AGENTS.md Rule #8): gene and
drug names are validated against whitelists derived from the reference tables,
not accepted as arbitrary strings.
"""
from __future__ import annotations

from typing import List, Optional
from pydantic import BaseModel, field_validator


# ---------------------------------------------------------------------------
# Ancestry evidence-coverage disclosure (Layer 4)
# ---------------------------------------------------------------------------


class AncestryCoverage(BaseModel):
    """
    Additive, disclosure-only ancestry evidence-coverage object
    (DATA_MODEL_ADDENDUM.md §6.2).

    This is a SEPARATE disclosure category from `interaction_warnings`.
    Present only when `self_reported_ancestry` is supplied to /recommend;
    omitted entirely otherwise. It never alters any clinical field and never
    hard-blocks a recommendation.
    """

    self_reported_ancestry: str
    status: str  # 'covered' | 'sparse' | 'no_data' (§6.5)
    detail: List[str]  # sanctioned API_SPEC.md wording(s) for the status


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------

class RecommendRequest(BaseModel):
    """Request body for POST /api/v1/recommend (API_SPEC.md)."""

    gene: str
    genotype_input: str
    target_drug: str
    active_medications: List[str] = []
    self_reported_ancestry: Optional[str] = None

    @field_validator("gene", "target_drug")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be empty")
        return v

    @field_validator("genotype_input")
    @classmethod
    def _genotype_non_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("genotype_input must not be empty")
        return v

    @field_validator("active_medications")
    @classmethod
    def _meds_non_empty_items(cls, v: List[str]) -> List[str]:
        cleaned = [m.strip() for m in v]
        if any(not m for m in cleaned):
            raise ValueError("active_medications entries must not be empty")
        return cleaned


# ---------------------------------------------------------------------------
# Responses
# ---------------------------------------------------------------------------

class RecommendationResponse(BaseModel):
    """
    Successful recommendation (HTTP 200).

    genetic_phenotype and effective_phenotype are separate, separately-labeled
    fields at every layer (AGENTS.md Rule #4). The recommendation is composed
    from effective_phenotype, never genetic_phenotype (G2).
    """

    gene: str
    target_drug: str
    diplotype: str
    genetic_phenotype: str
    genetic_activity_score: Optional[float]
    effective_phenotype: str
    effective_activity_score: Optional[float]
    phenoconversion_applied: bool
    contributing_edges: List[dict]
    # Structured interaction disclosures from the phenoconversion engine
    # (same shape as the /phenoconvert response). Warnings only — never
    # phenotype or activity-score adjustments.
    interaction_warnings: List[str] = []
    recommendation: str
    evidence_level: str
    recommendation_action: str = "recommendation_provided"
    is_ambiguous: bool = False
    reasoning_path: List[str]
    # Layer 4 additive disclosure (DATA_MODEL_ADDENDUM.md §6.2): present only
    # when self_reported_ancestry is supplied; omitted entirely otherwise.
    # Separate disclosure category — never merged into interaction_warnings.
    ancestry_coverage: Optional[AncestryCoverage] = None


class AmbiguousRecommendationResponse(BaseModel):
    """
    Hard-blocked / ambiguous response (HTTP 422).

    Used for ambiguity_type='indeterminate' (e.g. CYP2D6 *1/*22, G5): there
    must be NO dosing text returned under any circumstances — recommendation
    is absent entirely, and genetic_phenotype is null, never a guessed
    standard phenotype.
    """

    gene: str
    target_drug: str
    is_ambiguous: bool = True
    ambiguity_type: str
    candidate_diplotypes: List[str]
    candidate_phenotypes: List[str]
    recommendation_action: str
    genetic_phenotype: Optional[str] = None
    effective_phenotype: Optional[str] = None
    recommendation: None = None
    evidence_level: Optional[str] = None
    message: str


class UnsupportedRecommendationResponse(BaseModel):
    """
    Unsupported gene/diplotype/drug combination (HTTP 404).

    Never a fabricated recommendation (API_SPEC.md error handling rules).
    """

    gene: str
    target_drug: str
    genotype_input: str
    error: str = "unsupported_combination"
    message: str


class ConflictingSourceDataResponse(BaseModel):
    """
    Explicit conflict-disclosure (HTTP 409) for drugs whose interaction
    strength is disputed across sources and not yet adjudicated
    (enzyme_interactions.csv BLOCKED-CONFLICTING rows; G12).
    """

    error: str = "conflicting_source_data"
    message: str


class GenericErrorResponse(BaseModel):
    """Generic 4xx/5xx error (no stack traces, no internal paths)."""

    error: str
    message: str
