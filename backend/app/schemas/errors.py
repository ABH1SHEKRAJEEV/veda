"""
Shared error-response schemas for every VEDA endpoint.

Why this module exists (Prompt 7 §5 / §11)
------------------------------------------
`GenericErrorResponse` was previously declared three times (in
`schemas/diplotype.py`, `schemas/recommend.py` and inside
`routers/phenoconvert.py`) and `ConflictingSourceDataResponse` twice. The
copies were structurally identical so the wire format never diverged — but
FastAPI names OpenAPI components after the Python class, so the duplicates
surfaced as *different* component names in the generated schema
(`app__routers__phenoconvert__ConflictingSourceDataResponse` versus
`app__schemas__recommend__ConflictingSourceDataResponse`) for one and the same
contract. A client generating types from the OpenAPI document therefore got
two distinct types for one error shape.

One class per contract, imported by every router, keeps the generated document
and the runtime behaviour in agreement.

Error taxonomy (documented in API_SPEC.md)
------------------------------------------
* **422 `invalid_input`** — the request is structurally wrong: missing, null,
  wrong-typed, empty/whitespace, or carrying a field the schema does not
  define (`extra="forbid"`, so a misspelled clinical field is rejected rather
  than silently dropped).
* **400 `invalid_input`** — a well-formed request carrying a *value* outside
  the reference vocabulary (phenotype category, medication name, ancestry
  label, or a CYP2D6 phenoconversion request with no activity score).
* **404 `unsupported_combination`** — a recognised request whose referenced
  resource has no sourced reference row (unknown gene, unseeded diplotype,
  gene/drug pair with no guideline row). Never a fabricated answer.
* **409 `conflicting_source_data`** — the reference data itself is disputed
  (`BLOCKED-CONFLICTING` interaction rows; divergent duplicate guideline rows).
* **422 (ambiguous)** — ambiguity responses, which carry their own
  endpoint-specific schemas (never a dosing recommendation).
* **500 `internal_error`** — unexpected failure. Generic to the client; the
  detail is logged server-side only.
"""
from __future__ import annotations

from pydantic import BaseModel


class GenericErrorResponse(BaseModel):
    """
    Generic 4xx error (400/422) and the generic 500 body.

    Never carries stack traces, filesystem paths, database text, environment
    values or internal object representations (API_SPEC.md error handling).
    """

    error: str
    message: str


class ConflictingSourceDataResponse(BaseModel):
    """
    Explicit conflict-disclosure (HTTP 409).

    Raised when the *reference data* cannot be resolved rather than the
    request: a `BLOCKED-CONFLICTING` interaction row (G12), or divergent
    duplicate guideline rows for the same branch.
    """

    error: str = "conflicting_source_data"
    message: str


class ConflictDetectedResponse(BaseModel):
    """
    Known-conflict hard-block (HTTP 409).

    Returned when a /recommend query touches a (gene, entity) pair that is
    present in the known_conflicts table with status='unresolved'. No phenotype
    and no recommendation is computed — both conflicting source positions are
    shown side-by-side for clinical review.

    This extends the existing G12 terbinafine pattern generically: future
    conflicts are added as known_conflicts.csv data rows, never as code changes.
    """

    error: str = "conflicting_source_data"
    conflict_detected: bool = True
    gene: str
    entity: str
    conflict_description: str
    source_a: str
    source_a_position: str
    source_b: str
    source_b_position: str
    recommendation: None = None
    message: str


class UnsupportedGeneResponse(BaseModel):
    """
    Unknown gene for a phenotype-based endpoint (HTTP 404).

    `/recommend` and `/diplotype` carry gene/genotype/drug context, so they use
    their own endpoint-specific unsupported schemas; `/phenoconvert` is
    phenotype-based and has no other context to echo.
    """

    gene: str
    error: str = "unsupported_combination"
    message: str
