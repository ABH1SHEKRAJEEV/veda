"""
FHIR R4 output: structure, clinical traceability and uncertainty preservation
.

What this module is the executable form of
------------------------------------------
`ARCHITECTURE.md` ("FHIR Formatter — pure data transformation, no clinical
logic" → "Structured MedicationRequest/Observation JSON"), the `PRD.md` goal
"Emit at least one FHIR-shaped output resource", and the `API_SPEC.md`
`fhir_resource` contract amendment (a FHIR R4 4.0.1 `Bundle` of type
`collection`).

Every expected *clinical* value below is read from the live pipeline output —
the same values `test_golden_cases.py` pins — not invented here. The FHIR layer
is asserted to be a faithful transformation of that output, never a source of
new clinical meaning.

Design decisions pinned here
----------------------------
**D1 — a `Bundle`, not a bare `MedicationRequest`.** R4 requires
`MedicationRequest.subject` (1..1) but VEDA collects no patient identifiers
(`PRIVACY.md`), so the bundle carries one anonymous placeholder `Patient`. A
single MedicationRequest could not also carry both phenotypes, the sourced
provenance and the uncertainty text, and dropping them would lose clinical
meaning in the interoperability layer (`docs/ENGINEERING_RULES.md` Rule #4).

**D2 — a hard-blocked case emits no FHIR at all.** A 404/409/422 response is
not a clinical result, so VEDA does not synthesise a resource describing the
absence of one. This is the strongest possible form of the rule: an
unsupported, conflicting or indeterminate case cannot become a valid-looking
definitive recommendation because it has no FHIR representation to become one
from. Asserted in `TestNonSuccessCasesCarryNoFhir`.

**D3 — ambiguity that IS a result keeps its ambiguity.** A resolvable candidate
set (CYP2C19 *2/*17 → 200 with `ambiguity_type='candidate_set'`) does emit a
bundle, and that bundle marks the Observation `preliminary`, carries the
candidate list, and repeats the candidate-set note on the MedicationRequest.

**D4 — no fabricated terminology.** VEDA's reference data holds no
LOINC/SNOMED/RxNorm codes, so clinical concepts travel as `text` and only HL7's
own required value sets are coded. A test asserts no `system`/`code` pair from
a clinical terminology system appears.

**D5 — no patient identity.** VEDA collects none; the placeholder must carry
none.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SEED_DIR = _REPO_ROOT / "supabase" / "seed-data"

for _env_var, _csv_name in [
    ("VEDA_STAR_ALLELES_CSV", "star_alleles.csv"),
    ("VEDA_ENZYME_INTERACTIONS_CSV", "enzyme_interactions.csv"),
    ("VEDA_CPIC_GUIDELINES_CSV", "cpic_guidelines.csv"),
    ("VEDA_ANCESTRY_FREQUENCIES_CSV", "ancestry_frequencies.csv"),
]:
    os.environ.setdefault(_env_var, str(_SEED_DIR / _csv_name))

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.fhir_formatter import build_fhir_bundle
from app.services.fhir_validation import (
    assert_valid_fhir_bundle,
    resource_of_type,
    validate_fhir_bundle,
)

RECOMMEND = "/api/v1/recommend"

#: Request bodies used throughout, all taken from GOLDEN_CASES.md (or a seed row
#: explicitly named in the test that uses it). Never invented here.
G1_POOR_NO_MEDS = {
    "gene": "CYP2D6",
    "genotype_input": "*4/*4",
    "target_drug": "codeine",
    "active_medications": [],
}
G2_NORMAL_STRONG_INHIBITOR = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*2",
    "target_drug": "codeine",
    "active_medications": ["bupropion"],
}
G3_NORMAL_MODERATE_INHIBITOR = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*10",
    "target_drug": "codeine",
    "active_medications": ["duloxetine"],
}
G5_INDETERMINATE = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*22",
    "target_drug": "codeine",
    "active_medications": [],
}
G12_CONFLICTING = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*1",
    "target_drug": "codeine",
    "active_medications": ["terbinafine"],
}
#: star_alleles.csv (CYP2C19, *2/*17, is_ambiguous=true) — the resolvable
#: candidate set that still returns 200.
CANDIDATE_SET_200 = {
    "gene": "CYP2C19",
    "genotype_input": "*2/*17",
    "target_drug": "clopidogrel",
    "active_medications": [],
    "indication": "ACS/PCI",
}
#: cpic_guidelines.csv (CYP2C19, clopidogrel, ultrarapid, 'non-ACS/non-PCI') —
#: a 200 whose own sourced row declines to recommend a dose.
NO_RECOMMENDATION_200 = {
    "gene": "CYP2C19",
    "genotype_input": "*17/*17",
    "target_drug": "clopidogrel",
    "active_medications": [],
    "indication": "non-ACS/non-PCI",
}
#: star_alleles.csv (CYP2D6, *1/*1xN) — activity_score is the range '>2.25',
#: i.e. genuinely absent as a single number.
RANGE_SCORE = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*1xN",
    "target_drug": "codeine",
    "active_medications": [],
}
G4_WEAK_INHIBITOR = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*1",
    "target_drug": "codeine",
    "active_medications": ["amiodarone"],
}
#: ancestry_frequencies.csv (CYP2D6, *4, East Asian, is_data_sparse=true).
SPARSE_ANCESTRY = {
    "gene": "CYP2D6",
    "genotype_input": "*4/*4",
    "target_drug": "codeine",
    "active_medications": [],
    "self_reported_ancestry": "East Asian",
}
#: ancestry_frequencies.csv (CYP2D6, *4, European, is_data_sparse=false).
COVERED_ANCESTRY = {**SPARSE_ANCESTRY, "self_reported_ancestry": "European"}
#: No ancestry row exists for any *1/*2 allele in any group at all.
NO_DATA_ANCESTRY = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*2",
    "target_drug": "codeine",
    "active_medications": [],
    "self_reported_ancestry": "South Asian",
}
UNSUPPORTED_DRUG = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*1",
    "target_drug": "warfarin",
    "active_medications": [],
}


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


def _post(client: TestClient, body: dict) -> tuple:
    """Return (status_code, json_body) for a /recommend call."""
    resp = client.post(RECOMMEND, json=body)
    return resp.status_code, resp.json()


def _bundle(client: TestClient, body: dict) -> dict:
    """The FHIR bundle from a 200 /recommend response (validated structurally)."""
    status, payload = _post(client, body)
    assert status == 200, f"expected 200, got {status}: {json.dumps(payload)[:300]}"
    bundle = payload.get("fhir_resource")
    assert isinstance(bundle, dict), "the 200 response must carry fhir_resource"
    assert_valid_fhir_bundle(bundle)
    return bundle


def _component_names(observation: dict) -> list:
    return [c["code"]["text"] for c in observation.get("component", [])]


def _component_text(observation: dict, name: str):
    """The value of the component named `name` (as it serialises), or None."""
    for component in observation.get("component", []):
        if component["code"]["text"] == name:
            for key in (
                "valueString",
                "valueDecimal",
                "valueBoolean",
                "valueInteger",
            ):
                if key in component:
                    return component[key]
    return None


def _genetic_observation(bundle: dict) -> dict:
    observations = resource_of_type(bundle, "Observation")
    assert len(observations) == 2, "the bundle carries the genetic and effective Observations"
    for observation in observations:
        if "effective" not in observation["code"]["text"].lower():
            return observation
    raise AssertionError("no genetic-layer Observation found")


def _effective_observation(bundle: dict) -> dict:
    for observation in resource_of_type(bundle, "Observation"):
        if "effective" in observation["code"]["text"].lower():
            return observation
    raise AssertionError("no effective-phenotype Observation found")


def _medication_request(bundle: dict) -> dict:
    requests = resource_of_type(bundle, "MedicationRequest")
    assert len(requests) == 1
    return requests[0]


def _all_notes(bundle: dict) -> str:
    text = []
    for entry in bundle["entry"]:
        for note in entry["resource"].get("note", []):
            text.append(note["text"])
    return "\n".join(text)


# ===========================================================================
# §2/§6 — the output is a structurally valid R4 bundle
# ===========================================================================


class TestStructuralValidity:
    """The emitted bundle satisfies the R4 subset VEDA can actually violate."""

    @pytest.mark.parametrize(
        "body",
        [
            G1_POOR_NO_MEDS,
            G2_NORMAL_STRONG_INHIBITOR,
            G3_NORMAL_MODERATE_INHIBITOR,
            CANDIDATE_SET_200,
            NO_RECOMMENDATION_200,
            RANGE_SCORE,
            G4_WEAK_INHIBITOR,
            SPARSE_ANCESTRY,
        ],
        ids=[
            "G1-poor-no-meds",
            "G2-phenoconverted",
            "G3-moderate-inhibitor",
            "candidate-set-200",
            "no-recommendation-200",
            "range-score",
            "weak-inhibitor",
            "sparse-ancestry",
        ],
    )
    def test_bundle_is_structurally_valid(self, client, body):
        _bundle(client, body)

    def test_bundle_is_json_round_trippable(self, client):
        bundle = _bundle(client, G2_NORMAL_STRONG_INHIBITOR)
        assert json.loads(json.dumps(bundle)) == bundle

    def test_bundle_is_deterministic(self, client):
        """Same clinical input → byte-identical bundle (no clock, no ordering)."""
        first = _bundle(client, G2_NORMAL_STRONG_INHIBITOR)
        second = _bundle(client, G2_NORMAL_STRONG_INHIBITOR)
        assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)

    def test_different_clinical_content_cannot_collide_on_ids(self, client):
        """Resource ids derive from clinical content, so two results differ."""
        poor = _bundle(client, G1_POOR_NO_MEDS)
        normal = _bundle(
            client,
            {**G1_POOR_NO_MEDS, "genotype_input": "*1/*1"},
        )
        assert poor["id"] != normal["id"]
        assert _genetic_observation(poor)["id"] != _genetic_observation(normal)["id"]

    def test_no_null_values_anywhere(self, client):
        """FHIR JSON omits empty elements; a null would be a schema violation."""
        for body in (G1_POOR_NO_MEDS, G2_NORMAL_STRONG_INHIBITOR, NO_RECOMMENDATION_200):
            blob = json.dumps(_bundle(client, body))
            assert "null" not in blob

    def test_every_reference_resolves_inside_the_bundle(self, client):
        bundle = _bundle(client, G2_NORMAL_STRONG_INHIBITOR)
        full_urls = {entry["fullUrl"] for entry in bundle["entry"]}

        def walk(node):
            if isinstance(node, dict):
                for key, value in node.items():
                    if key == "reference":
                        assert value in full_urls, f"dangling reference {value!r}"
                    walk(value)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        walk(bundle)
        assert _medication_request(bundle)["subject"]["reference"] in full_urls

    def test_bundle_carries_exactly_the_documented_resource_kinds(self, client):
        bundle = _bundle(client, G2_NORMAL_STRONG_INHIBITOR)
        kinds = [entry["resource"]["resourceType"] for entry in bundle["entry"]]
        assert kinds == ["Patient", "Observation", "Observation", "MedicationRequest"]
        assert bundle["type"] == "collection"
        assert bundle["resourceType"] == "Bundle"


# ===========================================================================
# §3 — clinical traceability survives the transformation
# ===========================================================================


class TestClinicalTraceability:
    """Every clinically meaningful field from the JSON appears in the FHIR output."""

    def test_normal_recommendation(self, client):
        """Normal case: diplotype, genetic phenotype, effective phenotype, dose."""
        status, payload = _post(client, G1_POOR_NO_MEDS)
        assert status == 200
        bundle = payload["fhir_resource"]
        assert_valid_fhir_bundle(bundle)

        genetic = _genetic_observation(bundle)
        effective = _effective_observation(bundle)

        # The diplotype call itself.
        assert genetic["valueString"] == payload["diplotype"] == "*4/*4"
        assert genetic["status"] == "final"
        # The genetic phenotype is the genotype-only value.
        assert _component_text(genetic, "Genetic phenotype (genotype only)") == payload[
            "genetic_phenotype"
        ] == "poor"
        # The effective phenotype is a separate resource entirely.
        assert effective["valueString"] == payload["effective_phenotype"] == "poor"
        assert effective["derivedFrom"] == [{"reference": f"urn:uuid:{genetic['id']}"}]
        # The genetic value is repeated on the effective observation, labelled.
        assert (
            _component_text(effective, "Genetic phenotype (preserved separately)") == "poor"
        )

        request = _medication_request(bundle)
        assert request["medicationCodeableConcept"]["text"] == "codeine"
        assert request["dosageInstruction"][0]["text"] == payload["recommendation"]
        assert "doNotPerform" not in request
        # R4 requires subject; VEDA supplies the anonymous placeholder.
        assert request["subject"]["reference"] in {
            entry["fullUrl"] for entry in bundle["entry"]
        }

    def test_phenoconverted_case(self, client):
        """G2: the two phenotypes differ and the cause must be readable in FHIR."""
        status, payload = _post(client, G2_NORMAL_STRONG_INHIBITOR)
        assert status == 200
        assert payload["genetic_phenotype"] == "normal"
        assert payload["effective_phenotype"] == "poor"
        assert payload["phenoconversion_applied"] is True

        bundle = payload["fhir_resource"]
        assert_valid_fhir_bundle(bundle)
        genetic = _genetic_observation(bundle)
        effective = _effective_observation(bundle)

        # The distinction cannot be lost: two different values, two resources.
        assert _component_text(genetic, "Genetic phenotype (genotype only)") == "normal"
        assert (
            _component_text(effective, "Genetic phenotype (preserved separately)")
            == "normal"
        )
        assert effective["valueString"] == "poor"
        assert _component_text(effective, "Phenoconversion applied") is True
        assert _component_text(effective, "Phenoconversion state") == payload[
            "effective_state"
        ]
        # The perpetrator is named, from the API's own contributing_edges.
        assert (
            _component_text(
                effective, "Contributing medication (changed the activity score)"
            )
            == "bupropion (strong inhibitor)"
        )

        # The recommendation is composed from the EFFECTIVE phenotype, and the
        # effective phenotype is stated on the MedicationRequest too.
        request = _medication_request(bundle)
        assert request["dosageInstruction"][0]["text"] == payload["recommendation"]
        assert "effective phenotype" in request["note"][-1]["text"].lower() or any(
            "Effective phenotype used for this recommendation: poor" in n["text"]
            for n in request["note"]
        )
        # The genetic value is preserved separately and labelled as such.
        assert any(
            "Genetic phenotype, preserved separately: normal" in n["text"]
            for n in request["note"]
        )

    def test_recommendation_action_and_source_attribution_present(self, client):
        status, payload = _post(client, G2_NORMAL_STRONG_INHIBITOR)
        bundle = payload["fhir_resource"]
        request = _medication_request(bundle)
        notes = " ".join(n["text"] for n in request["note"])

        assert f"recommendation_action: {payload['recommendation_action']}" in notes
        assert payload["recommendation_action"] == "recommendation_provided"
        # The statement time is the only clinical action available; VEDA's
        # recommendation is a proposal, never an order.
        assert request["status"] == "draft"
        assert request["intent"] == "proposal"

        # Sourced provenance: every evidence_source row the JSON reports has a
        # note naming its kind, row id and citation.
        for source in payload["evidence_sources"]:
            assert f"row_id={source['row_id']}" in notes
            assert source["citation"] in notes

        # The row's own evidence classification, labelled as not-a-probability.
        assert f"{payload['evidence_level']}." in notes
        assert "not a probability and not a confidence score" in notes

    def test_reasoning_path_is_preserved_as_annotations(self, client):
        status, payload = _post(client, G2_NORMAL_STRONG_INHIBITOR)
        bundle = payload["fhir_resource"]
        genetic_notes = [n["text"] for n in _genetic_observation(bundle)["note"]]
        assert genetic_notes == payload["reasoning_path"]

    @pytest.mark.parametrize(
        "body,expected_status",
        [
            (SPARSE_ANCESTRY, "sparse"),
            (COVERED_ANCESTRY, "covered"),
            (NO_DATA_ANCESTRY, "no_data"),
        ],
        ids=["sparse", "covered", "no-data"],
    )
    def test_ancestry_disclosure_is_carried_and_not_merged_into_interactions(
        self, client, body, expected_status
    ):
        status, payload = _post(client, body)
        assert status == 200
        # The status is the reference table's own flag, read from the live API.
        assert payload["ancestry_coverage"]["status"] == expected_status
        bundle = payload["fhir_resource"]
        request = _medication_request(bundle)
        notes = [n["text"] for n in request["note"]]

        ancestry_notes = [n for n in notes if "Ancestry evidence coverage" in n]
        assert len(ancestry_notes) == 1
        assert f"status={expected_status}" in ancestry_notes[0]
        for wording in payload["ancestry_coverage"]["detail"]:
            assert wording in ancestry_notes[0]
        # The disclosure is explicitly non-clinical...
        assert "never alters the phenotype" in ancestry_notes[0]
        # ...and never rendered as an interaction disclosure.
        interaction_notes = [n for n in notes if n.startswith("Interaction disclosure:")]
        assert not any("ancestry" in n.lower() for n in interaction_notes)
        # No population frequency travels with the individual's genotype.
        assert "%" not in ancestry_notes[0]

    def test_ancestry_absent_when_not_supplied(self, client):
        status, payload = _post(client, G1_POOR_NO_MEDS)
        assert "ancestry_coverage" not in payload
        assert "Ancestry evidence coverage" not in _all_notes(payload["fhir_resource"])

    def test_weak_inhibitor_disclosure_travels_without_a_phenotype_change(self, client):
        """G4: disclosed, but no adjustment — FHIR must show exactly that."""
        status, payload = _post(client, G4_WEAK_INHIBITOR)
        assert status == 200
        assert payload["phenoconversion_applied"] is False
        assert payload["contributing_edges"] == []
        bundle = payload["fhir_resource"]
        effective = _effective_observation(bundle)
        assert _component_text(effective, "Phenoconversion applied") is False
        assert (
            _component_text(effective, "Contributing medication (changed the activity score)")
            is None
        )
        warnings = payload["interaction_warnings"]
        assert warnings, "the weak interaction is disclosed as a warning"
        notes = [n["text"] for n in _effective_observation(bundle)["note"]]
        assert notes == warnings
        request_notes = [n["text"] for n in _medication_request(bundle)["note"]]
        assert any(w in n for n in request_notes for w in warnings)


# ===========================================================================
# §4 — ambiguity is preserved, never resolved by serialization
# ===========================================================================


class TestAmbiguityPreservation:
    def test_candidate_set_stays_a_candidate_set(self, client):
        status, payload = _post(client, CANDIDATE_SET_200)
        assert status == 200
        assert payload["is_ambiguous"] is True
        assert payload["ambiguity"]["ambiguity_type"] == "candidate_set"
        assert payload["recommendation_action"] == "present_candidates_for_clinical_review"

        bundle = payload["fhir_resource"]
        assert_valid_fhir_bundle(bundle)
        genetic = _genetic_observation(bundle)
        request = _medication_request(bundle)

        # A flagged candidate set is not a settled result, so the Observation
        # cannot claim 'final'.
        assert genetic["status"] == "preliminary"
        assert _component_text(genetic, "Ambiguous diplotype call") is True
        # The candidates are carried explicitly, not collapsed to one answer.
        assert (
            _component_text(genetic, "Candidate diplotypes (clinical review required)")
            == ", ".join(payload["ambiguity"]["candidate_diplotypes"])
        )
        assert (
            _component_text(genetic, "Candidate phenotypes (clinical review required)")
            == ", ".join(payload["ambiguity"]["candidate_phenotypes"])
        )
        assert (
            _component_text(genetic, "Ambiguity type")
            == payload["ambiguity"]["ambiguity_type"]
        )

        notes = " ".join(n["text"] for n in request["note"])
        assert payload["recommendation_action"] in notes
        assert "Candidate set — clinical review required" in notes
        assert "not collapsed to a single confident answer" in notes
        for candidate in payload["ambiguity"]["candidate_phenotypes"]:
            assert candidate in notes

    def test_clean_call_is_not_marked_ambiguous(self, client):
        status, payload = _post(client, G1_POOR_NO_MEDS)
        assert payload["is_ambiguous"] is False
        genetic = _genetic_observation(payload["fhir_resource"])
        assert genetic["status"] == "final"
        assert _component_text(genetic, "Ambiguous diplotype call") is False
        assert (
            _component_text(genetic, "Candidate diplotypes (clinical review required)")
            is None
        )


# ===========================================================================
# §5 — unsupported / declined / unresolved cannot look like a definitive order
# ===========================================================================


class TestNonSuccessCasesCarryNoFhir:
    """
    D2: an error response has no FHIR representation at all, so no unsupported,
    conflicting or indeterminate case can be turned into a definitive resource.
    """

    @pytest.mark.parametrize(
        "body,expected_status,expected_error",
        [
            (G5_INDETERMINATE, 422, None),
            (G12_CONFLICTING, 409, "conflicting_source_data"),
            (UNSUPPORTED_DRUG, 404, "unsupported_combination"),
            ({**G1_POOR_NO_MEDS, "gene": "CYP3A4"}, 404, "unsupported_combination"),
            ({**G1_POOR_NO_MEDS, "genotype_input": "*9/*9"}, 404, "unsupported_combination"),
            (
                {**G2_NORMAL_STRONG_INHIBITOR, "active_medications": ["not-a-drug"]},
                400,
                "invalid_input",
            ),
        ],
        ids=[
            "G5-indeterminate",
            "G12-conflicting-strength",
            "unsupported-drug",
            "unsupported-gene",
            "unsupported-diplotype",
            "unsupported-medication",
        ],
    )
    def test_no_fhir_resource_is_emitted(
        self, client, body, expected_status, expected_error
    ):
        status, payload = _post(client, body)
        assert status == expected_status
        assert "fhir_resource" not in payload
        assert not any(
            isinstance(value, dict) and value.get("resourceType")
            for value in payload.values()
        ), "an error body must not smuggle a FHIR resource"
        if expected_error:
            assert payload.get("error") == expected_error
        # No dosing text may appear for the hard-blocked cases.
        if expected_status in (404, 409, 422):
            assert "recommendation" not in payload or payload.get("recommendation") is None

    def test_declined_recommendation_cannot_be_read_as_a_dose(self, client):
        """
        A 200 whose own sourced row declines to recommend a dose: FHIR's
        doNotPerform is set, and there is NO dosage anywhere in the bundle.
        """
        status, payload = _post(client, NO_RECOMMENDATION_200)
        assert status == 200
        assert payload["recommendation_action"] == "no_recommendation"
        assert payload["evidence_level"] == "No recommendation"

        bundle = payload["fhir_resource"]
        assert_valid_fhir_bundle(bundle)
        request = _medication_request(bundle)
        assert request["doNotPerform"] is True
        assert "dosageInstruction" not in request
        blob = json.dumps(bundle)
        assert "dosageInstruction" not in blob
        # The row's own text is preserved verbatim, but labelled as not a dose.
        notes = [n["text"] for n in request["note"]]
        assert any("does NOT recommend a dose" in n for n in notes)
        assert any(payload["recommendation"] in n for n in notes)

    def test_dosing_action_does_carry_a_dosage_instruction(self, client):
        status, payload = _post(client, G1_POOR_NO_MEDS)
        request = _medication_request(payload["fhir_resource"])
        assert payload["recommendation_action"] == "recommendation_provided"
        assert request.get("dosageInstruction")


# ===========================================================================
# §9 — the missing-data case
# ===========================================================================


class TestMissingData:
    def test_range_activity_score_is_reported_absent_not_flattened(self, client):
        """'*1/*1xN' has activity_score '>2.25' — not a number VEDA has."""
        status, payload = _post(client, RANGE_SCORE)
        assert status == 200
        assert payload["genetic_activity_score"] is None
        bundle = payload["fhir_resource"]
        assert_valid_fhir_bundle(bundle)
        genetic = _genetic_observation(bundle)

        # No quantity is invented...
        assert not any("valueDecimal" in c for c in genetic["component"])
        # ...and the absence is stated rather than left blank.
        score = _component_text(genetic, "Genetic activity score")
        assert score == (
            "not reported as a single numeric value (range or undefined for this diplotype)"
        )
        # The seed's range expression ('>2.25') never reaches the wire.
        assert ">2.25" not in json.dumps(bundle)
        assert ">" not in score

    def test_unresolved_effective_state_emits_data_absent_reason_not_a_phenotype(self):
        """
        Unit-level: the API's 200 responses are always `resolved` (an unresolved
        interaction hard-blocks as 422), so this branch is driven directly. It
        exists so that a future caller cannot serialise a non-resolved state as
        a settled phenotype.
        """
        bundle = build_fhir_bundle(
            gene="CYP2D6",
            target_drug="codeine",
            diplotype="*1/*2",
            genetic_phenotype="normal",
            genetic_activity_score=2.0,
            effective_phenotype=None,
            effective_activity_score=None,
            effective_state="insufficient_evidence",
            phenoconversion_applied=False,
            recommendation_action="no_recommendation",
        )
        assert_valid_fhir_bundle(bundle)
        effective = _effective_observation(bundle)
        assert "valueString" not in effective
        assert effective["dataAbsentReason"]["coding"][0]["code"] == "unknown"
        assert "insufficient_evidence" in effective["dataAbsentReason"]["text"]
        # The genotype-derived value is still there: only the effective layer is absent.
        assert (
            _component_text(effective, "Genetic phenotype (preserved separately)") == "normal"
        )

    def test_formatter_is_total_over_empty_optionals(self):
        """An absent field is reported absent; the formatter raises on nothing."""
        bundle = build_fhir_bundle(
            gene="",
            target_drug="",
            diplotype="",
            genetic_phenotype="",
            genetic_activity_score=None,
            effective_phenotype=None,
            effective_activity_score=None,
            effective_state="unresolved",
            phenoconversion_applied=False,
            recommendation=None,
            evidence_level="",
            recommendation_action="no_recommendation",
        )
        assert_valid_fhir_bundle(bundle)
        request = _medication_request(bundle)
        assert request["medicationCodeableConcept"]["text"] == "unknown drug"
        assert request["doNotPerform"] is True
        # A missing recommendation text is stated, not silently omitted.
        assert any(
            "no text was returned" in n["text"] for n in request["note"]
        )


# ===========================================================================
# §7 — round trip: VEDA clinical object → FHIR → parse → same clinical meaning
# ===========================================================================


class TestRoundTrip:
    """
    The bundle is re-parsed as a transport would parse it and the clinical
    meaning is reconstructed from the FHIR resources alone, then compared to the
    JSON the bundle travelled with. Nothing is allowed to be lost or changed.
    """

    @staticmethod
    def reconstruct(bundle: dict) -> dict:
        genetic = _genetic_observation(bundle)
        effective = _effective_observation(bundle)
        request = _medication_request(bundle)
        return {
            "diplotype": genetic["valueString"],
            "genetic_phenotype": _component_text(
                genetic, "Genetic phenotype (genotype only)"
            ),
            "effective_phenotype": effective.get("valueString"),
            "phenoconversion_applied": _component_text(effective, "Phenoconversion applied"),
            "recommendation_action": next(
                n["text"].split("recommendation_action: ")[1].rstrip(".")
                for n in request["note"]
                if n["text"].startswith("VEDA recommendation_action:")
            ),
            "dosing_text": (request.get("dosageInstruction") or [{}])[0].get("text"),
            "do_not_perform": request.get("doNotPerform", False),
            "target_drug": request["medicationCodeableConcept"]["text"],
        }

    @pytest.mark.parametrize(
        "body",
        [G1_POOR_NO_MEDS, G2_NORMAL_STRONG_INHIBITOR, NO_RECOMMENDATION_200, RANGE_SCORE],
        ids=["G1", "G2-phenoconverted", "no-recommendation", "range-score"],
    )
    def test_clinical_meaning_survives_a_fhir_round_trip(self, client, body):
        status, payload = _post(client, body)
        assert status == 200

        # Serialise exactly as the API does, then parse it as a consumer would.
        wire = json.dumps(payload["fhir_resource"])
        parsed = json.loads(wire)
        assert_valid_fhir_bundle(parsed)

        rebuilt = self.reconstruct(parsed)
        assert rebuilt["diplotype"] == payload["diplotype"]
        assert rebuilt["genetic_phenotype"] == payload["genetic_phenotype"]
        assert rebuilt["effective_phenotype"] == payload["effective_phenotype"]
        assert rebuilt["phenoconversion_applied"] == payload["phenoconversion_applied"]
        assert rebuilt["recommendation_action"] == payload["recommendation_action"]
        assert rebuilt["target_drug"] == payload["target_drug"]

        if payload["recommendation_action"] == "no_recommendation":
            assert rebuilt["do_not_perform"] is True
            assert rebuilt["dosing_text"] is None
        else:
            assert rebuilt["dosing_text"] == payload["recommendation"]
            assert rebuilt["do_not_perform"] is False

    def test_phenoconverted_pair_survives_the_round_trip_distinctly(self, client):
        status, payload = _post(client, G2_NORMAL_STRONG_INHIBITOR)
        rebuilt = self.reconstruct(json.loads(json.dumps(payload["fhir_resource"])))
        assert rebuilt["genetic_phenotype"] != rebuilt["effective_phenotype"]
        assert rebuilt["genetic_phenotype"] == "normal"
        assert rebuilt["effective_phenotype"] == "poor"

    def test_uncertainty_survives_the_round_trip(self, client):
        status, payload = _post(client, CANDIDATE_SET_200)
        rebuilt = self.reconstruct(json.loads(json.dumps(payload["fhir_resource"])))
        assert rebuilt["recommendation_action"] == "present_candidates_for_clinical_review"
        parsed = json.loads(json.dumps(payload["fhir_resource"]))
        genetic = _genetic_observation(parsed)
        assert genetic["status"] == "preliminary"
        assert (
            _component_text(genetic, "Candidate phenotypes (clinical review required)")
            == "intermediate (provisional)"
        )


# ===========================================================================
# §8 — security / privacy hygiene of the serialized output
# ===========================================================================


class TestOutputHygiene:
    def test_placeholder_patient_carries_no_identity(self, client):
        bundle = _bundle(client, G2_NORMAL_STRONG_INHIBITOR)
        patients = resource_of_type(bundle, "Patient")
        assert len(patients) == 1
        patient = patients[0]
        for forbidden in ("identifier", "name", "telecom", "address", "birthDate"):
            assert forbidden not in patient, f"placeholder Patient must not carry {forbidden}"
        assert "placeholder" in patient["text"]["div"]

    def test_no_secret_or_credential_shaped_content(self, client):
        for body in (G2_NORMAL_STRONG_INHIBITOR, SPARSE_ANCESTRY, NO_RECOMMENDATION_200):
            blob = json.dumps(_bundle(client, body)).lower()
            for token in (
                "service_role",
                "service-role",
                "supabase",
                "password",
                "api_key",
                "apikey",
                "bearer ",
                "sk-",
            ):
                assert token not in blob, f"FHIR output leaked {token!r}"

    def test_no_internal_implementation_noise(self, client):
        blob = json.dumps(_bundle(client, G2_NORMAL_STRONG_INHIBITOR))
        for token in (
            "Traceback",
            "app.services",
            "app.routers",
            "site-packages",
            "pydantic",
            ".py",
            "csv",
            str(_REPO_ROOT),
        ):
            assert token not in blob, f"FHIR output exposes {token!r}"

    def test_token_only_coding_uses_no_fabricated_clinical_terminology(self, client):
        """
        VEDA's reference data holds no LOINC/SNOMED/RxNorm codes, so no clinical
        concept may be emitted as a coded value. Only HL7's own required value
        sets (status/intent/dataAbsentReason) may appear as `coding`.
        """
        allowed_systems = {
            "http://terminology.hl7.org/CodeSystem/data-absent-reason",
            "http://hl7.org/fhir/observation-status",
            "http://hl7.org/fhir/medicationrequest-status",
            "http://hl7.org/fhir/medicationrequest-intent",
        }
        for body in (
            G1_POOR_NO_MEDS,
            G2_NORMAL_STRONG_INHIBITOR,
            CANDIDATE_SET_200,
            NO_RECOMMENDATION_200,
            RANGE_SCORE,
        ):
            bundle = _bundle(client, body)

            def walk(node):
                if isinstance(node, dict):
                    if "coding" in node:
                        for coding in node["coding"]:
                            assert coding["system"] in allowed_systems, (
                                f"unexpected terminology system {coding['system']}"
                            )
                    for value in node.values():
                        walk(value)
                elif isinstance(node, list):
                    for item in node:
                        walk(item)

            walk(bundle)
            assert "snomed" not in json.dumps(bundle).lower()
            assert "loinc" not in json.dumps(bundle).lower()
            assert "rxnorm" not in json.dumps(bundle).lower()

    @pytest.mark.parametrize(
        "body", [SPARSE_ANCESTRY, COVERED_ANCESTRY, NO_DATA_ANCESTRY]
    )
    def test_no_population_frequency_value_is_emitted(self, client, body):
        """
        Ancestry is a data-availability flag only. The reference table DOES
        carry population frequencies (HEREDITY: 18-22%), and those are public
        literature — but placing one next to an individual's genotype invites
        exactly the population→individual inference PRIVACY.md forbids, so no
        frequency value may be serialized.
        """
        bundle = _bundle(client, body)
        blob = json.dumps(bundle)
        # No percentage and no numeric frequency value anywhere.
        assert "%" not in blob
        assert "frequency_percent" not in blob
        # The table is only ever named as a source, never quoted for its value.
        assert "18-22" not in blob and "22%, " not in blob


# ===========================================================================
# §6 — the validator itself actually rejects invalid input
# ===========================================================================


class TestValidatorRejectsInvalidInput:
    """
    A validator that accepts everything is worthless, so it is mutation-tested:
    each case below is a real R4 rule, and the validator must catch it.
    """

    def _base(self, client) -> dict:
        return _bundle(client, G2_NORMAL_STRONG_INHIBITOR)

    def _problems(self, bundle) -> list:
        problems = validate_fhir_bundle(bundle)
        assert problems, "the validator accepted an invalid bundle"
        return problems

    def test_accepts_the_real_bundle(self, client):
        assert validate_fhir_bundle(self._base(client)) == []

    def test_rejects_non_object(self):
        self._problems("not a bundle")
        self._problems([])
        self._problems(None)

    def test_rejects_wrong_bundle_type(self, client):
        bundle = self._base(client)
        bundle["resourceType"] = "Observation"
        self._problems(bundle)

    def test_rejects_invalid_bundle_type_value(self, client):
        bundle = self._base(client)
        bundle["type"] = "episode"
        self._problems(bundle)

    def test_rejects_empty_entries(self, client):
        bundle = self._base(client)
        bundle["entry"] = []
        self._problems(bundle)

    def test_rejects_a_non_urn_full_url(self, client):
        bundle = self._base(client)
        bundle["entry"][0]["fullUrl"] = "Patient/placeholder"
        self._problems(bundle)

    def test_rejects_duplicate_full_urls(self, client):
        bundle = self._base(client)
        bundle["entry"][1]["fullUrl"] = bundle["entry"][0]["fullUrl"]
        self._problems(bundle)

    def test_rejects_a_full_url_that_disagrees_with_the_resource_id(self, client):
        bundle = self._base(client)
        bundle["entry"][0]["fullUrl"] = "urn:uuid:00000000-0000-0000-0000-000000000000"
        self._problems(bundle)

    def test_rejects_a_null_value(self, client):
        bundle = self._base(client)
        bundle["entry"][3]["resource"]["note"].append({"text": None})
        self._problems(bundle)

    def test_rejects_a_dangling_reference(self, client):
        bundle = self._base(client)
        bundle["entry"][3]["resource"]["supportingInformation"] = [
            {"reference": "urn:uuid:11111111-1111-1111-1111-111111111111"}
        ]
        self._problems(bundle)

    def test_rejects_an_invalid_observation_status(self, client):
        bundle = self._base(client)
        bundle["entry"][1]["resource"]["status"] = "definitive"
        self._problems(bundle)

    def test_rejects_a_value_and_a_data_absent_reason_together(self, client):
        bundle = self._base(client)
        bundle["entry"][2]["resource"]["dataAbsentReason"] = {"text": "absent"}
        self._problems(bundle)

    def test_rejects_an_observation_with_neither_value_nor_data_absent_reason(self, client):
        bundle = self._base(client)
        bundle["entry"][2]["resource"].pop("valueString")
        self._problems(bundle)

    def test_rejects_two_value_x_elements(self, client):
        bundle = self._base(client)
        bundle["entry"][1]["resource"]["valueQuantity"] = {"value": 1}
        self._problems(bundle)

    def test_rejects_an_invalid_medication_request_status_or_intent(self, client):
        bundle = self._base(client)
        bundle["entry"][3]["resource"]["status"] = "prescribed"
        self._problems(bundle)

        bundle = self._base(client)
        bundle["entry"][3]["resource"]["intent"] = "prescription"
        self._problems(bundle)

    def test_rejects_a_medication_request_without_a_medication(self, client):
        bundle = self._base(client)
        bundle["entry"][3]["resource"].pop("medicationCodeableConcept")
        self._problems(bundle)

    def test_rejects_a_declination_that_also_carries_a_dose(self, client):
        bundle = self._base(client)
        request = bundle["entry"][3]["resource"]
        request["doNotPerform"] = True  # the dose is still present
        self._problems(bundle)

    def test_rejects_an_empty_note(self, client):
        bundle = self._base(client)
        bundle["entry"][3]["resource"]["note"].append({})
        self._problems(bundle)

    def test_rejects_patient_identity_on_the_placeholder(self, client):
        bundle = self._base(client)
        bundle["entry"][0]["resource"]["name"] = [{"family": "Doe"}]
        self._problems(bundle)

    def test_rejects_a_secret_shaped_string(self, client):
        bundle = self._base(client)
        bundle["entry"][3]["resource"]["note"].append(
            {"text": "SUPABASE_SERVICE_ROLE_KEY=abc"}
        )
        self._problems(bundle)

    def test_rejects_a_missing_resource(self, client):
        bundle = self._base(client)
        del bundle["entry"][1]["resource"]
        self._problems(bundle)


# ===========================================================================
# The formatter is pure: it adds no clinical logic of its own
# ===========================================================================


class TestFormatterPurity:
    def test_formatter_does_not_mutate_its_inputs(self):
        edges = [{"drug": "bupropion", "strength": "strong", "interaction_type": "inhibitor"}]
        warnings = ["some disclosure"]
        sources = [{"kind": "cpic_guideline", "row_id": 4, "citation": "x"}]
        path = ["a reasoning entry"]
        snapshot = json.dumps([edges, warnings, sources, path], sort_keys=True)

        build_fhir_bundle(
            gene="CYP2D6",
            target_drug="codeine",
            diplotype="*1/*2",
            genetic_phenotype="normal",
            genetic_activity_score=2.0,
            effective_phenotype="poor",
            effective_activity_score=0.0,
            effective_state="resolved",
            phenoconversion_applied=True,
            contributing_edges=edges,
            interaction_warnings=warnings,
            recommendation="text",
            evidence_level="Strong",
            recommendation_action="recommendation_provided",
            evidence_sources=sources,
            reasoning_path=path,
        )
        assert json.dumps([edges, warnings, sources, path], sort_keys=True) == snapshot

    def test_formatter_reproduces_its_inputs_verbatim(self):
        """No rounding, reformatting or rewriting of a clinical string."""
        bundle = build_fhir_bundle(
            gene="CYP2D6",
            target_drug="codeine",
            diplotype="*1/*2",
            genetic_phenotype="normal",
            genetic_activity_score=2.0,
            effective_phenotype="poor",
            effective_activity_score=0.0,
            effective_state="resolved",
            phenoconversion_applied=True,
            recommendation="AVOID — verbatim  text with  spacing.",
            evidence_level="Strong",
            recommendation_action="recommendation_provided",
        )
        assert (
            _medication_request(bundle)["dosageInstruction"][0]["text"]
            == "AVOID — verbatim  text with  spacing."
        )

    def test_no_clock_and_no_randomness(self):
        kwargs = dict(
            gene="CYP2D6",
            target_drug="codeine",
            diplotype="*1/*2",
            genetic_phenotype="normal",
            genetic_activity_score=2.0,
            effective_phenotype="poor",
            effective_activity_score=0.0,
            effective_state="resolved",
            phenoconversion_applied=True,
            recommendation="text",
            evidence_level="Strong",
            recommendation_action="recommendation_provided",
        )
        assert build_fhir_bundle(**kwargs) == build_fhir_bundle(**kwargs)
