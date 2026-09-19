"""
Pydantic schemas for the /phenoconvert endpoint.

Moved out of `routers/phenoconvert.py` (Prompt 7 §5): `/diplotype` and
`/recommend` keep their request/response models in this package, and a schema
defined inside a router is defined exactly once in the OpenAPI document only by
accident. One location per endpoint keeps the contract discoverable and the
generated component names stable.
"""
from __future__ import annotations

from typing import List, Optional
from pydantic import BaseModel, ConfigDict, field_validator


class PhenoconvertRequest(BaseModel):
    """
    Request body for POST /api/v1/phenoconvert (API_SPEC.md).

    `extra="forbid"` (AGENTS.md Rule #8, SECURITY.md "strict validation"): an
    unrecognised field is rejected rather than silently ignored, so a
    misspelled clinical field cannot change the computed phenotype without the
    caller being told.
    """

    model_config = ConfigDict(extra="forbid")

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
    """Successful phenoconversion (HTTP 200).

    `effective_state` is the typed clinical state (EFFECTIVE_STATES in
    phenoconversion_engine): 'resolved' means `effective_phenotype` is a
    definite sourced band; any other value means it is not, and
    `effective_phenotype` carries the canonical 'indeterminate' term instead
    (never the unadjusted genetic value). Callers must gate any dosing action on
    `effective_state == 'resolved'` rather than parsing warning prose.
    """

    gene: str
    genetic_phenotype: str
    effective_phenotype: str
    effective_state: str
    genetic_activity_score: Optional[float]
    effective_activity_score: Optional[float]
    phenoconversion_applied: bool
    contributing_edges: List[dict]
    interaction_warnings: List[str]
    unresolved_reasons: List[str]
    reasoning_path: List[str]
