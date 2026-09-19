"""
FHIR Formatter (ARCHITECTURE.md: "Pure data transformation, no clinical logic").

Emits a **FHIR R4 (4.0.1) `Bundle`** (type `collection`) for a composed
/recommend result. R4 is the target version because it is the most widely
supported by production EHRs; nothing here depends on R5-only elements.

Why a Bundle of two resource kinds (ARCHITECTURE.md: "Structured
MedicationRequest/Observation JSON"; PRD goal: "Emit at least one FHIR-shaped
output resource"):

    Patient (anonymous placeholder — see below)
    Observation  #1  the DIPLOTYPE CALL: diplotype + genetic phenotype
    Observation  #2  the EFFECTIVE PHENOTYPE: medication-adjusted, derivedFrom #1
    MedicationRequest the dosing recommendation, supportingInformation -> #2

Design rules this module obeys:

1. NO clinical logic. Every value is copied from the composed result. The
   formatter never defaults, infers, or reconstructs a clinical field.

2. NO invented codes or terminology. VEDA's reference data carries no
   LOINC/SNOMED/RxNorm codes, so no coding is fabricated: clinical concepts are
   carried as `text` (which FHIR permits) and the few coded values used are from
   HL7's OWN required value sets (`Observation.status`, `MedicationRequest.status`
   /`intent`, `dataAbsentReason`). A made-up code would be a fabricated
   clinical fact.

3. NO ambiguous value is serialized as a settled one (Prompt 12 §4).
   - A non-'resolved' phenoconversion state emits NO `value[x]` and sets
     `dataAbsentReason=unknown`; the candidate/uncertainty text travels in notes.
   - A candidate-set ambiguity is disclosed on the Observation
     (`status=preliminary`) and in the MedicationRequest notes, and the
     candidate list is carried explicitly.

4. A declination can never read as a dose (Prompt 12 §5). When
   `recommendation_action = no_recommendation`, the MedicationRequest is emitted
   with the standard FHIR `doNotPerform = true` and NO `dosageInstruction`, and
   the sourced text travels as a note. There is no dosing text anywhere in the
   resource.

5. NO patient identity is invented. VEDA collects no identifiers (PRIVACY.md),
   but R4 requires `MedicationRequest.subject` (1..1). The bundle therefore
   carries a single anonymous placeholder `Patient` with no identifier, name,
   telecom, address or birthDate, and a Narrative that states exactly what it is.
   A real integration MUST replace this with the real subject.

6. Deterministic. No clock, no randomness, no dict ordering: resource ids are
   uuid5 values derived from the clinical content, so identical input yields a
   byte-identical bundle (and there is no timestamp to vary).

7. No secrets and no internal implementation fields (Prompt 12 §8): only
   clinical content, sourced provenance and disclosure text are emitted.
"""
from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Mapping, Optional, Sequence

#: The FHIR version this output targets. Emitted versions are R4-valid.
FHIR_VERSION = "4.0.1"

#: Namespace for deterministic (uuid5) resource ids. A namespace UUID is not a
#: secret; it only needs to be stable so ids are reproducible.
_ID_NAMESPACE = uuid.UUID("6f9619ff-8b86-d011-b42d-00c04fc964ff")

#: Hooks for a real implementation to supply identity/context. Deliberately
#: unpopulated: VEDA has none, and fabricating one would be worse than omitting.
ANONYMOUS_SUBJECT_NOTE = (
    "Synthetic placeholder subject created by VEDA. VEDA collects no patient "
    "identifiers. This resource carries no identifier, name, contact, address or "
    "birth date, and does not describe a real person. A production integration "
    "must replace this subject with the real patient reference."
)

_FHIR_NULLABLE_ABSENT = "unknown"


# ---------------------------------------------------------------------------
# Deterministic identifiers
# ---------------------------------------------------------------------------


def _stable_id(*parts: str) -> str:
    """A reproducible UUID derived from the semantic content it identifies."""
    return str(uuid.uuid5(_ID_NAMESPACE, "|".join(parts)))


def _reference(resource_id: str) -> Dict[str, str]:
    return {"reference": f"urn:uuid:{resource_id}"}


def _annotation(text: str) -> Dict[str, str]:
    return {"text": text}


def _text_code(display: str) -> Dict[str, str]:
    """
    A text-only CodeableConcept.

    VEDA's reference data carries no terminology codes, so nothing is coded
    here. `text` is a legal CodeableConcept in R4 and is what a reader sees.
    """
    return {"text": display}


def _quantity_component(name: str, value: float) -> Dict[str, Any]:
    return {"code": _text_code(name), "valueDecimal": value}


def _string_component(name: str, value: str) -> Dict[str, Any]:
    return {"code": _text_code(name), "valueString": value}


def _boolean_component(name: str, value: bool) -> Dict[str, Any]:
    return {"code": _text_code(name), "valueBoolean": value}


def _as_float(value: Any) -> Optional[float]:
    """Return a plain float for a numeric score, or None when it is not numeric.

    A range score (e.g. '>2.25' on the seed row) arrives as None and is reported
    as absent rather than collapsed to a number.
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _non_empty(value: Any) -> Optional[str]:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _edge_label(edge: Mapping[str, Any]) -> str:
    drug = _non_empty(edge.get("drug")) or "unnamed medication"
    strength = _non_empty(edge.get("strength")) or "unknown strength"
    interaction_type = _non_empty(edge.get("interaction_type")) or "unknown interaction"
    return f"{drug} ({strength} {interaction_type})"


# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------


def build_fhir_bundle(
    *,
    gene: str,
    target_drug: str,
    diplotype: str,
    genetic_phenotype: str,
    genetic_activity_score: Any,
    effective_phenotype: Optional[str],
    effective_activity_score: Any,
    effective_state: str,
    phenoconversion_applied: bool,
    contributing_edges: Sequence[Mapping[str, Any]] = (),
    interaction_warnings: Sequence[str] = (),
    recommendation: Optional[str] = None,
    evidence_level: str = "",
    recommendation_action: str,
    is_ambiguous: bool = False,
    ambiguity: Optional[Mapping[str, Any]] = None,
    evidence_sources: Sequence[Mapping[str, Any]] = (),
    reasoning_path: Sequence[str] = (),
    ancestry_coverage: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Transform a composed VEDA result into a FHIR R4 Bundle.

    Pure: returns a new dict, mutates nothing, performs no I/O, consults no
    clock and raises on no clinical state — an absent field is reported as
    absent (Prompt 12 §5/§9 "missing-data" case).
    """
    gene_display = (gene or "").strip() or "unknown gene"
    drug_display = (target_drug or "").strip() or "unknown drug"

    # --- Deterministic identity for this clinical result -------------------
    # Derived from the clinical content, so the same result always yields the
    # same ids and a different result cannot collide with it.
    content_key = json.dumps(
        {
            "gene": gene_display,
            "drug": drug_display,
            "diplotype": diplotype,
            "genetic_phenotype": genetic_phenotype,
            "effective_phenotype": effective_phenotype,
            "effective_state": effective_state,
            "action": recommendation_action,
            "edges": sorted(_edge_label(e) for e in contributing_edges),
            "evidence": sorted(
                f"{s.get('kind')}:{s.get('row_id')}" for s in evidence_sources
            ),
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    result_id = _stable_id("result", content_key)
    subject_id = _stable_id("subject", "anonymous")
    genetic_observation_id = _stable_id("observation", "diplotype", result_id)
    effective_observation_id = _stable_id("observation", "effective", result_id)
    medication_request_id = _stable_id("medicationrequest", result_id)

    # --- Observation 1: the diplotype call (genetic layer) -----------------
    genetic_components: List[Dict[str, Any]] = [
        _string_component("Genetic phenotype (genotype only)", genetic_phenotype),
        _boolean_component("Ambiguous diplotype call", bool(is_ambiguous)),
    ]
    genetic_score = _as_float(genetic_activity_score)
    if genetic_score is not None:
        genetic_components.append(
            _quantity_component("Genetic activity score", genetic_score)
        )
    else:
        # A range score ('>2.25') has no single numeric value: reported absent
        # rather than flattened into a number VEDA does not have.
        genetic_components.append(
            _string_component(
                "Genetic activity score",
                "not reported as a single numeric value (range or undefined for this diplotype)",
            )
        )

    if is_ambiguous and ambiguity:
        candidates_diplotype = ambiguity.get("candidate_diplotypes") or []
        candidates_phenotype = ambiguity.get("candidate_phenotypes") or []
        if candidates_diplotype:
            genetic_components.append(
                _string_component(
                    "Candidate diplotypes (clinical review required)",
                    ", ".join(str(c) for c in candidates_diplotype),
                )
            )
        if candidates_phenotype:
            genetic_components.append(
                _string_component(
                    "Candidate phenotypes (clinical review required)",
                    ", ".join(str(c) for c in candidates_phenotype),
                )
            )
        genetic_components.append(
            _string_component(
                "Ambiguity type",
                str(ambiguity.get("ambiguity_type") or "reported without a type"),
            )
        )

    genetic_observation: Dict[str, Any] = {
        "resourceType": "Observation",
        "id": genetic_observation_id,
        # A flagged candidate set is by definition not a settled result, so the
        # observation is preliminary; a clean call is final (R4 `status` value set).
        "status": "preliminary" if is_ambiguous else "final",
        "code": _text_code(f"{gene_display} diplotype call"),
        "subject": _reference(subject_id),
        "valueString": diplotype,
        "component": genetic_components,
        "note": [_annotation(entry) for entry in reasoning_path if entry.strip()],
    }

    # --- Observation 2: the effective (medication-adjusted) phenotype ------
    effective_components: List[Dict[str, Any]] = [
        _string_component("Genetic phenotype (preserved separately)", genetic_phenotype),
        _string_component("Phenoconversion state", effective_state),
        _boolean_component("Phenoconversion applied", bool(phenoconversion_applied)),
    ]
    effective_score = _as_float(effective_activity_score)
    if effective_score is not None:
        effective_components.append(
            _quantity_component("Effective activity score", effective_score)
        )

    for edge in contributing_edges:
        effective_components.append(
            _string_component("Contributing medication (changed the activity score)", _edge_label(edge))
        )

    effective_observation: Dict[str, Any] = {
        "resourceType": "Observation",
        "id": effective_observation_id,
        "status": "final",
        "code": _text_code(
            f"{gene_display} effective phenotype (medication-adjusted)"
        ),
        "subject": _reference(subject_id),
        # Written as the genotype-derived value, transformed by the medications
        # the caller supplied; the two are never merged into one field.
        "derivedFrom": [_reference(genetic_observation_id)],
        "component": effective_components,
        "note": [_annotation(entry) for entry in interaction_warnings if entry.strip()],
    }

    # A non-'resolved' state has NO definite phenotype: emit no value at all and
    # say why, instead of serializing whatever string happens to be present.
    if effective_state != "resolved" or not effective_phenotype:
        effective_observation["dataAbsentReason"] = {
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/data-absent-reason",
                    "code": _FHIR_NULLABLE_ABSENT,
                }
            ],
            "text": "No definite effective phenotype: the phenoconversion state is "
            f"'{effective_state}'. No definitive phenotype is asserted.",
        }
    else:
        effective_observation["valueString"] = effective_phenotype

    # --- MedicationRequest: the recommendation consequence ------------------
    dosing_permitted = recommendation_action != "no_recommendation"
    recommendation_text = _non_empty(recommendation)

    request_notes: List[str] = [
        f"VEDA recommendation_action: {recommendation_action}.",
        "Decision-support output from a research prototype. Not clinically "
        "validated; a qualified prescriber must review it.",
    ]

    if evidence_level:
        request_notes.append(
            "Evidence classification of the selected sourced row: "
            f"{evidence_level}. This is the row's own classification, not a "
            "probability and not a confidence score."
        )

    request_notes.append(
        "Effective phenotype used for this recommendation: "
        f"{effective_phenotype or 'not resolved'} "
        f"(effective activity score: {effective_score if effective_score is not None else 'not reported as a single numeric value'}). "
        f"Genetic phenotype, preserved separately: {genetic_phenotype}."
    )

    for source in evidence_sources:
        kind = _non_empty(source.get("kind")) or "unreported source kind"
        row_id = source.get("row_id")
        source_class = source.get("source_class")
        citation = _non_empty(source.get("citation")) or "no citation returned"
        fields = source.get("fields") or {}
        branch = ""
        if isinstance(fields, Mapping):
            branch_bits = [
                f"{key}={fields[key]}"
                for key in ("indication", "phenotype", "strength", "interaction_type")
                if fields.get(key) is not None
            ]
            if branch_bits:
                branch = f"; row content: {', '.join(branch_bits)}"
        request_notes.append(
            f"Evidence: {kind} row_id={row_id} "
            f"(source_class={source_class if source_class is not None else 'not reported by this table'})"
            f" — {citation}{branch}"
        )

    if is_ambiguous and ambiguity:
        request_notes.append(
            "Candidate set — clinical review required. Candidate diplotypes: "
            f"{', '.join(str(c) for c in (ambiguity.get('candidate_diplotypes') or [])) or 'none reported'}; "
            f"candidate phenotypes: "
            f"{', '.join(str(c) for c in (ambiguity.get('candidate_phenotypes') or [])) or 'none reported'}. "
            "The candidate set is not collapsed to a single confident answer."
        )

    if not dosing_permitted:
        request_notes.append(
            "This response does NOT recommend a dose. doNotPerform is set to true and no "
            "dosage instruction is present. Sourced text (verbatim): "
            f"{recommendation_text or 'no text was returned'}"
        )
    elif recommendation_text:
        request_notes.append(f"Sourced recommendation text (verbatim): {recommendation_text}")

    for warning in interaction_warnings:
        if warning.strip():
            request_notes.append(f"Interaction disclosure: {warning}")

    if ancestry_coverage:
        status = _non_empty(ancestry_coverage.get("status")) or "unreported"
        detail = ancestry_coverage.get("detail") or []
        wording = "; ".join(str(d) for d in detail) if detail else "no wording returned"
        request_notes.append(
            "Ancestry evidence coverage (data-availability disclosure only; it never "
            f"alters the phenotype or this recommendation): status={status} — {wording}"
        )

    medication_request: Dict[str, Any] = {
        "resourceType": "MedicationRequest",
        "id": medication_request_id,
        # `draft` + `proposal`: FHIR's own semantics for "a suggestion that the
        # receiver is not obliged to act on". VEDA never asserts an order.
        "status": "draft",
        "intent": "proposal",
        "medicationCodeableConcept": _text_code(drug_display),
        "subject": _reference(subject_id),
        "supportingInformation": [_reference(effective_observation_id)],
        "reasonReference": [_reference(effective_observation_id)],
        "note": [_annotation(text) for text in request_notes],
    }

    if dosing_permitted:
        # The recommendation text is the sourced row's own words, verbatim.
        if recommendation_text:
            medication_request["dosageInstruction"] = [{"text": recommendation_text}]
    else:
        # Standard R4 element: the request is prohibiting the action.
        medication_request["doNotPerform"] = True

    # --- Anonymous placeholder subject -------------------------------------
    subject: Dict[str, Any] = {
        "resourceType": "Patient",
        "id": subject_id,
        "text": {
            "status": "generated",
            "div": f'<div xmlns="http://www.w3.org/1999/xhtml">{ANONYMOUS_SUBJECT_NOTE}</div>',
        },
    }

    bundle: Dict[str, Any] = {
        "resourceType": "Bundle",
        # `collection`: a set of resources that have meaning as a set (R4
        # Bundle.type value set). No transaction/batch semantics are implied.
        "id": result_id,
        "type": "collection",
        "entry": [
            {"fullUrl": f"urn:uuid:{subject_id}", "resource": subject},
            {
                "fullUrl": f"urn:uuid:{genetic_observation_id}",
                "resource": genetic_observation,
            },
            {
                "fullUrl": f"urn:uuid:{effective_observation_id}",
                "resource": effective_observation,
            },
            {
                "fullUrl": f"urn:uuid:{medication_request_id}",
                "resource": medication_request,
            },
        ],
    }
    return bundle
