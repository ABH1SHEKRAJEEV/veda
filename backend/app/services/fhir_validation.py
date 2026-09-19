"""
Structural validation for VEDA's FHIR output (Prompt 12 §6).

WHY THIS EXISTS, AND WHAT IT IS NOT
-----------------------------------
The project's approved dependency list (TECH_STACK.md) does not include a FHIR
library, and API_SPEC.md names no validator, so no third-party package was added
(AGENTS.md: do not add dependencies without documenting the reason). The HL7
official validator CLI is not installed in this environment either.

This module therefore implements the SUBSET of R4 rules that VEDA's output can
actually violate: resource/field presence and cardinality, the required HL7 value
sets it uses, value[x] exclusivity, reference resolution inside the bundle,
identifier format, JSON null handling and JSON round-trippability. It is a real
check (it rejects malformed output and is exercised by tests), but it is NOT a
substitute for the official validator and must never be described as one.

`validate_fhir_bundle` returns a list of human-readable problems; an empty list
means "no problem found by THIS validator".
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Mapping, Sequence

FHIR_VERSION = "4.0.1"

# --- Required value sets actually used by VEDA's output (HL7 R4) ------------
_OBSERVATION_STATUS = {
    "registered",
    "preliminary",
    "final",
    "amended",
    "corrected",
    "cancelled",
    "entered-in-error",
    "unknown",
}
_MEDICATION_REQUEST_STATUS = {
    "active",
    "on-hold",
    "cancelled",
    "completed",
    "entered-in-error",
    "stopped",
    "draft",
    "unknown",
}
_MEDICATION_REQUEST_INTENT = {
    "proposal",
    "plan",
    "order",
    "original-order",
    "reflex-order",
    "filler-order",
    "instance-order",
    "option",
}
_BUNDLE_TYPE = {
    "document",
    "message",
    "transaction",
    "transaction-response",
    "batch",
    "batch-response",
    "history",
    "searchset",
    "collection",
}

_ALLOWED_RESOURCE_TYPES = {"Bundle", "Patient", "Observation", "MedicationRequest"}

_VALUE_TYPES = (
    "valueQuantity",
    "valueCodeableConcept",
    "valueString",
    "valueBoolean",
    "valueInteger",
    "valueRange",
    "valueRatio",
    "valueSampledData",
    "valueTime",
    "valueDateTime",
    "valuePeriod",
    "valueDecimal",
)

#: FHIR `id` type: [A-Za-z0-9\-\.]{1,64}
_ID_RE = re.compile(r"^[A-Za-z0-9\-.]{1,64}$")
#: A bundle-local absolute reference VEDA emits.
_URN_RE = re.compile(r"^urn:uuid:[0-9a-fA-F-]{36}$")

#: Strings that must never appear in serialized output (Prompt 12 §8).
_SECRET_MARKERS = (
    "service_role",
    "service-role",
    "SUPABASE_SERVICE",
    "sk-",
    "Bearer ",
    "BEGIN PRIVATE KEY",
    "password",
    "api_key",
    "apikey",
)


def _is_mapping(value: Any) -> bool:
    return isinstance(value, Mapping)


def _walk(node: Any, path: str = "$"):
    """Yield (path, value) for every node in the structure."""
    yield path, node
    if _is_mapping(node):
        for key, value in node.items():
            yield from _walk(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _walk(value, f"{path}[{index}]")


def _check_value_x(holder: Mapping[str, Any], path: str, problems: List[str]) -> None:
    present = [name for name in _VALUE_TYPES if name in holder]
    if len(present) > 1:
        problems.append(
            f"{path}: more than one value[x] element is present ({', '.join(present)}); "
            "a FHIR choice element may carry at most one."
        )


def validate_fhir_bundle(bundle: Any) -> List[str]:
    """Return the list of structural problems found in `bundle` (empty = ok)."""
    problems: List[str] = []

    if not _is_mapping(bundle):
        return ["$: the FHIR output is not a JSON object."]

    if bundle.get("resourceType") != "Bundle":
        problems.append(
            "$.resourceType: expected 'Bundle' (the documented VEDA FHIR output), "
            f"found {bundle.get('resourceType')!r}."
        )

    bundle_type = bundle.get("type")
    if bundle_type not in _BUNDLE_TYPE:
        problems.append(
            f"$.type: {bundle_type!r} is not in the R4 Bundle.type value set."
        )

    bundle_id = bundle.get("id")
    if not isinstance(bundle_id, str) or not _ID_RE.match(bundle_id):
        problems.append(f"$.id: {bundle_id!r} is not a valid FHIR id.")

    # --- No null values anywhere (FHIR JSON omits empty elements) ----------
    for path, value in _walk(bundle):
        if value is None:
            problems.append(
                f"{path}: null value present. FHIR JSON must omit empty elements "
                "rather than serialize null."
            )

    # --- No secrets / no credential-shaped strings -------------------------
    blob = json.dumps(bundle, ensure_ascii=False)
    for marker in _SECRET_MARKERS:
        if marker in blob:
            problems.append(
                f"$: the serialized output contains the sensitive-looking token {marker!r}."
            )

    # --- Entries ------------------------------------------------------------
    entries = bundle.get("entry")
    if not isinstance(entries, list) or not entries:
        return problems + ["$.entry: a Bundle emitted by VEDA must carry at least one entry."]

    full_urls: List[str] = []
    resources: Dict[str, Mapping[str, Any]] = {}

    for index, entry in enumerate(entries):
        entry_path = f"$.entry[{index}]"
        if not _is_mapping(entry):
            problems.append(f"{entry_path}: entry is not an object.")
            continue
        full_url = entry.get("fullUrl")
        if not isinstance(full_url, str) or not _URN_RE.match(full_url):
            problems.append(
                f"{entry_path}.fullUrl: {full_url!r} must be a bundle-local "
                "'urn:uuid:<uuid>' reference."
            )
        else:
            if full_url in full_urls:
                problems.append(f"{entry_path}.fullUrl: duplicate fullUrl {full_url!r}.")
            full_urls.append(full_url)

        resource = entry.get("resource")
        if not _is_mapping(resource):
            problems.append(f"{entry_path}.resource: missing resource object.")
            continue

        resource_type = resource.get("resourceType")
        if resource_type not in _ALLOWED_RESOURCE_TYPES:
            problems.append(
                f"{entry_path}.resource.resourceType: {resource_type!r} is not a "
                "resource type VEDA emits."
            )
            continue

        resource_id = resource.get("id")
        if not isinstance(resource_id, str) or not _ID_RE.match(resource_id):
            problems.append(
                f"{entry_path}.resource.id: {resource_id!r} is not a valid FHIR id."
            )
        if isinstance(full_url, str) and isinstance(resource_id, str) and full_url != f"urn:uuid:{resource_id}":
            problems.append(
                f"{entry_path}: fullUrl {full_url!r} does not match resource.id {resource_id!r}."
            )
        resources[resource.get("id", f"<entry {index}>")] = resource

        # --- Per-resource rules --------------------------------------------
        if resource_type == "Patient":
            for forbidden in ("identifier", "name", "telecom", "address", "birthDate"):
                if forbidden in resource:
                    problems.append(
                        f"{entry_path}.resource.{forbidden}: VEDA has no patient "
                        "identity; the placeholder subject must carry no personal data."
                    )

        if resource_type == "Observation":
            if resource.get("status") not in _OBSERVATION_STATUS:
                problems.append(
                    f"{entry_path}.resource.status: {resource.get('status')!r} is not in "
                    "the R4 Observation.status value set."
                )
            if not _is_mapping(resource.get("code")):
                problems.append(f"{entry_path}.resource.code: required (1..1).")
            _check_value_x(resource, f"{entry_path}.resource", problems)
            has_value = any(name in resource for name in _VALUE_TYPES)
            if not has_value and "dataAbsentReason" not in resource:
                problems.append(
                    f"{entry_path}.resource: neither a value[x] nor a dataAbsentReason "
                    "is present, so the observation says nothing."
                )
            if has_value and "dataAbsentReason" in resource:
                problems.append(
                    f"{entry_path}.resource: a value[x] and a dataAbsentReason are both "
                    "present; a value that exists cannot also be absent."
                )
            for comp_index, component in enumerate(resource.get("component") or []):
                comp_path = f"{entry_path}.resource.component[{comp_index}]"
                if not _is_mapping(component):
                    problems.append(f"{comp_path}: component is not an object.")
                    continue
                if not _is_mapping(component.get("code")):
                    problems.append(f"{comp_path}.code: required (1..1).")
                _check_value_x(component, comp_path, problems)
                if not any(name in component for name in _VALUE_TYPES):
                    problems.append(f"{comp_path}: component carries no value[x].")

        if resource_type == "MedicationRequest":
            if resource.get("status") not in _MEDICATION_REQUEST_STATUS:
                problems.append(
                    f"{entry_path}.resource.status: {resource.get('status')!r} is not in "
                    "the R4 MedicationRequest.status value set."
                )
            if resource.get("intent") not in _MEDICATION_REQUEST_INTENT:
                problems.append(
                    f"{entry_path}.resource.intent: {resource.get('intent')!r} is not in "
                    "the R4 MedicationRequest.intent value set."
                )
            if not (
                _is_mapping(resource.get("medicationCodeableConcept"))
                or _is_mapping(resource.get("medicationReference"))
            ):
                problems.append(
                    f"{entry_path}.resource.medication[x]: required (1..1)."
                )
            if "doNotPerform" in resource and not isinstance(resource["doNotPerform"], bool):
                problems.append(
                    f"{entry_path}.resource.doNotPerform: must be a boolean."
                )
            # A declination must never carry a dose.
            if resource.get("doNotPerform") is True and resource.get("dosageInstruction"):
                problems.append(
                    f"{entry_path}.resource: doNotPerform is true but a "
                    "dosageInstruction is present — a declination would read as a dose."
                )
            for note_index, note in enumerate(resource.get("note") or []):
                if not _is_mapping(note) or not isinstance(note.get("text"), str):
                    problems.append(
                        f"{entry_path}.resource.note[{note_index}].text: required (1..1)."
                    )

    # --- References resolve inside the bundle ------------------------------
    for path, value in _walk(bundle):
        if path.endswith(".reference") and isinstance(value, str):
            if not value.startswith("urn:uuid:"):
                problems.append(
                    f"{path}: {value!r} is not a bundle-local 'urn:uuid:' reference."
                )
            elif value not in full_urls:
                problems.append(
                    f"{path}: reference {value!r} does not resolve to any entry "
                    "in this bundle."
                )

    # --- JSON round-trip ----------------------------------------------------
    try:
        reparsed = json.loads(json.dumps(bundle, ensure_ascii=False))
    except (TypeError, ValueError) as exc:  # pragma: no cover - defensive
        problems.append(f"$: the output is not JSON-serializable ({exc}).")
    else:
        if reparsed != bundle:
            problems.append("$: the output does not survive a JSON round trip unchanged.")

    return problems


def assert_valid_fhir_bundle(bundle: Any) -> None:
    """Raise AssertionError with every problem when the bundle is not valid."""
    problems = validate_fhir_bundle(bundle)
    if problems:
        joined = "\n  - ".join(problems)
        raise AssertionError(f"FHIR bundle failed structural validation:\n  - {joined}")


def resource_of_type(bundle: Mapping[str, Any], resource_type: str) -> Sequence[Mapping[str, Any]]:
    """All resources of `resource_type` in a bundle (test/reporting helper)."""
    return [
        entry["resource"]
        for entry in bundle.get("entry", [])
        if _is_mapping(entry)
        and _is_mapping(entry.get("resource"))
        and entry["resource"].get("resourceType") == resource_type
    ]
