"""
Pydantic schemas for the /recommend endpoint.

All request and response fields are defined here. The schemas enforce strict
input validation before any business logic runs (AGENTS.md Rule #8): gene and
drug names are validated against whitelists derived from the reference tables,
not accepted as arbitrary strings.
"""
from __future__ import annotations

from typing import List, Optional
from pydantic import BaseModel, ConfigDict, field_validator

# Shared error contracts live in one place (schemas/errors.py) so the OpenAPI
# document exposes exactly one component per error shape. Re-exported here for
# backward compatibility with existing importers.
from app.schemas.errors import (  # noqa: F401
    ConflictingSourceDataResponse,
    GenericErrorResponse,
)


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

class AmbiguityObject(BaseModel):
    """
    Structured ambiguity object (DATA_MODEL_ADDENDUM.md §1), embedded in the
    200 /recommend response when the resolved diplotype is flagged but still
    resolvable (ambiguity_type='candidate_set'). A 'no_recommendation'
    ambiguity never reaches a 200 — it hard-blocks as a 422 (G5).
    """

    ambiguity_type: str  # 'indeterminate' | 'candidate_set'
    candidate_diplotypes: List[str]
    candidate_phenotypes: List[str]
    recommendation_action: str


class RecommendRequest(BaseModel):
    """
    Request body for POST /api/v1/recommend (API_SPEC.md).

    `extra="forbid"` (AGENTS.md Rule #8, SECURITY.md "strict validation"): an
    unrecognised field is rejected rather than silently ignored. This endpoint
    is where silent dropping is most dangerous — a caller who writes
    `active_medication` instead of `active_medications` would otherwise get a
    200 whose `effective_phenotype` silently ignores their entire medication
    list, i.e. a confident recommendation computed from the wrong clinical
    state.
    """

    model_config = ConfigDict(extra="forbid")

    gene: str
    genotype_input: str
    target_drug: str
    active_medications: List[str] = []
    # Indication branch (DATA_MODEL_ADDENDUM.md §3). REQUIRED (upstream)
    # for pairs with indication-specific CPIC branches (CYP2C19 +
    # clopidogrel); if required and not supplied, the endpoint returns 422
    # with error='indication_required' — never a silent default branch.
    indication: Optional[str] = None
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
    # Typed clinical state from the phenoconversion engine (EFFECTIVE_STATES).
    # On a 200 response this is always 'resolved': any non-resolved state
    # hard-blocks as 422 insufficient_data, because a dosing recommendation
    # must never be composed from an unresolved interaction (Prompt 4 safety
    # boundary). Exposed here so the contract is explicit rather than implied.
    effective_state: str = "resolved"
    contributing_edges: List[dict]
    # Structured interaction disclosures from the phenoconversion engine
    # (same shape as the /phenoconvert response). Warnings only — never
    # phenotype or activity-score adjustments.
    interaction_warnings: List[str] = []
    recommendation: str
    evidence_level: str
    recommendation_action: str = "recommendation_provided"
    is_ambiguous: bool = False
    # Structured ambiguity object (addendum §1) — present when the resolved
    # diplotype carries a resolvable candidate_set flag. Never present for a
    # confident call; a 'no_recommendation' ambiguity hard-blocks as 422.
    ambiguity: Optional[AmbiguityObject] = None
    # Structured provenance for the evidence the composer actually used
    # (addendum §4: source_class travels with the citation). Additive —
    # `contributing_edges` keeps its GOLDEN_CASES-contract shape. Each entry is
    # {kind, row_id, source_class, citation, fields}; `fields` holds the
    # structured row content (gene/drug/phenotype/indication/evidence_level for
    # a guideline row; drug/enzyme/interaction_type/strength for an interaction
    # row). `source_class` is null for enzyme-interaction rows because that
    # table has no source_class column in the reference data — reported as
    # unknown rather than guessed.
    evidence_sources: List[dict] = []
    reasoning_path: List[str]
    # Layer 4 additive disclosure (DATA_MODEL_ADDENDUM.md §6.2): present only
    # when self_reported_ancestry is supplied; omitted entirely otherwise.
    # Separate disclosure category — never merged into interaction_warnings.
    ancestry_coverage: Optional[AncestryCoverage] = None
    # FHIR R4 (4.0.1) output (ARCHITECTURE.md "FHIR Formatter"; PRD goal "Emit
    # at least one FHIR-shaped output resource"). A `Bundle` of type
    # `collection` containing: an anonymous placeholder Patient (VEDA collects
    # no identifiers, but R4 requires MedicationRequest.subject 1..1), an
    # Observation for the diplotype call (genetic phenotype), an Observation
    # for the medication-adjusted effective phenotype derivedFrom the first,
    # and a MedicationRequest carrying the recommendation consequence.
    #
    # A Bundle rather than a bare MedicationRequest because a single resource
    # cannot carry both phenotypes, the sourced provenance and the uncertainty
    # text without loss — and losing the genetic/effective distinction in the
    # interoperability layer would violate AGENTS.md Rule #4. The bundle is a
    # PURE transformation of the fields above: it adds no clinical logic, no
    # terminology code that VEDA's reference data does not contain, and no
    # patient identity. It is deterministic (uuid5 resource ids derived from
    # the clinical content) and self-contained (every reference resolves
    # inside the bundle).
    fhir_resource: Optional[dict] = None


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
    Covers three distinct 404 causes, all of which mean "no sourced reference
    row exists for what you asked for": an unknown gene, a diplotype absent
    from the star-allele table, and a gene/drug pair with no guideline row.
    """

    gene: str
    target_drug: str
    genotype_input: str
    error: str = "unsupported_combination"
    message: str
