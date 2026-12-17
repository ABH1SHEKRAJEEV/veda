"""
Pydantic schemas for the /diplotype endpoint.

All request and response fields are defined here. The schemas enforce strict
input validation before any business logic runs (engineering rule 8).
"""
from __future__ import annotations

from typing import List, Optional
from pydantic import BaseModel, ConfigDict, field_validator

# Shared error contracts live in one place (schemas/errors.py) so the OpenAPI
# document exposes exactly one component per error shape. Re-exported here for
# backward compatibility with existing importers.
from app.schemas.errors import GenericErrorResponse  # noqa: F401


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------

class DiplotypeRequest(BaseModel):
    """
    Request body for POST /api/v1/diplotype.

    `extra="forbid"` (engineering rule 8, SECURITY.md "strict validation"): an
    unrecognised field is rejected rather than silently ignored. Pydantic's
    default would accept a misspelled clinical field and drop it, letting a
    request proceed with a *different* clinical meaning than the caller
    intended — for `active_medications` that silently removes every medication
    from the phenoconversion input.
    """

    model_config = ConfigDict(extra="forbid")

    gene: str
    genotype_input: str

    @field_validator("gene")
    @classmethod
    def gene_must_be_non_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("gene must not be empty")
        return v

    @field_validator("genotype_input")
    @classmethod
    def genotype_must_be_non_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("genotype_input must not be empty")
        return v


# ---------------------------------------------------------------------------
# Responses
# ---------------------------------------------------------------------------

class DiplotypeResponse(BaseModel):
    """
    Successful diplotype resolution (HTTP 200).

    Fields:
      - genetic_phenotype: derived purely from genotype; never merged with
        medication-adjusted phenotype (engineering rule 4).
      - confidence: 'high' when the diplotype resolves unambiguously.
      - is_ambiguous: true when phase/diplotype cannot be resolved with
        confidence — in that case ambiguous_alternatives carries the full
        candidate set and genetic_phenotype MUST NOT be acted upon.
      - reasoning_path: non-empty list referencing specific seed-data row(s)
        used; required by engineering rule 3.
    """

    gene: str
    diplotype: str
    genetic_phenotype: str
    confidence: str
    is_ambiguous: bool
    ambiguous_alternatives: List[str]
    reasoning_path: List[str]


class AmbiguousDiplotypeResponse(BaseModel):
    """
    Ambiguous / unresolvable diplotype (HTTP 422).

    Returned when the supplied genotype maps to multiple possible diplotypes
    and no single confident answer can be given (engineering rule 2).

    The structured ambiguity object (DATA_MODEL_ADDENDUM.md §1) is exposed here
    additively: `ambiguous_alternatives` is retained unchanged for existing
    API_SPEC consumers, while `ambiguity_type` / `candidate_diplotypes` /
    `candidate_phenotypes` / `recommendation_action` let a client tell a
    hard-blocked `indeterminate` call apart from a `candidate_set` that is
    flagged but resolvable — and read the sourced candidate phenotypes instead
    of prose alone.
    """

    gene: str
    is_ambiguous: bool = True
    ambiguous_alternatives: List[str]
    message: str
    ambiguity_type: Optional[str] = None
    candidate_diplotypes: List[str] = []
    candidate_phenotypes: List[str] = []
    recommendation_action: Optional[str] = None


class UnsupportedDiplotypeResponse(BaseModel):
    """
    Gene or diplotype not present in seed data (HTTP 404).

    Never returns a fabricated result for an unsupported gene/diplotype
    (API_SPEC.md error handling rules).
    """

    gene: str
    genotype_input: str
    error: str = "unsupported_combination"
    message: str
