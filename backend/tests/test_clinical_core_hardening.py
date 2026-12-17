"""
Clinical-core hardening tests: genotype → diplotype → genetic phenotype →
active medications → phenoconversion → effective phenotype → recommendation.

Defects found and fixed in this phase are pinned here as regression coverage,
in the same defect-documenting convention as test_foundation_regression.py:

  D7 — duplicate `active_medications` entries were applied once PER ENTRY.
       A moderate CYP2D6 inhibitor listed twice halved the activity score twice
       (*1/*2: 2.0 → 0.5 instead of 2.0 → 1.0), double-counted the contributing
       edge, and duplicated the reasoning line. The medication list is a set of
       concurrent exposures, not a sequence of doses; re-applying the sourced
       rule invented an arithmetic step no source defines (AGENTS.md Rule #1).
       Fix: case-insensitive de-duplication before any rule runs.

  D8 — contributing_edges / disclosure_only_edges / interaction_warnings /
       reasoning_path were emitted in caller-supplied order, so permuting the
       same medication list changed the response body (not the clinical result).
       Fix: canonical ordering by the reference row's own drug_name.

Everything else here verifies behaviour the prompt asked for that previously
had no coverage: no-interaction baseline equality, add/remove/re-add sequences,
polypharmacy combinations, medication order permutation, determinism of
repeated identical requests, the recommendation boundary (genetic phenotype
must NOT drive the guideline lookup when it differs from the effective one),
reasoning-trace specificity, diplotype normalization (and its limits), and the
safety/uncertainty states.

No new clinical rules are introduced: every expected value below is derived
from the canonical CSV seed rows plus the activity-score arithmetic specified
in DATA_MODEL_ADDENDUM.md §2. All tests run offline against those CSVs.
"""
from __future__ import annotations

import itertools
import json
import os
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Path setup + canonical CSV env (same convention as the other test modules)
# ---------------------------------------------------------------------------
_TESTS_DIR = Path(__file__).resolve().parent
_BACKEND_DIR = _TESTS_DIR.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

_REPO_ROOT = _BACKEND_DIR.parent
for _env_var, _csv_name in [
    ("VEDA_STAR_ALLELES_CSV", "star_alleles.csv"),
    ("VEDA_ENZYME_INTERACTIONS_CSV", "enzyme_interactions.csv"),
    ("VEDA_CPIC_GUIDELINES_CSV", "cpic_guidelines.csv"),
    ("VEDA_ANCESTRY_FREQUENCIES_CSV", "ancestry_frequencies.csv"),
]:
    os.environ.setdefault(
        _env_var, str(_REPO_ROOT / "supabase" / "seed-data" / _csv_name)
    )

import pytest
from fastapi.testclient import TestClient

import app.services.diplotype_caller as _diplotype_svc
import app.services.phenoconversion_engine as _pheno_svc
import app.services.recommendation_composer as _composer_svc

_diplotype_svc._REFERENCE_CACHE = None
_pheno_svc.reset_caches()
_composer_svc.reset_guideline_cache()

from app.main import app  # noqa: E402
from app.services.diplotype_caller import call_diplotype  # noqa: E402
from app.services.phenoconversion_engine import apply_phenoconversion  # noqa: E402


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


# ---------------------------------------------------------------------------
# Expected values, quoted verbatim from supabase/seed-data/cpic_guidelines.csv
# (CYP2D6 + codeine, indication 'analgesia').
# ---------------------------------------------------------------------------
CODEINE_POOR_TEXT = (
    "Avoid codeine use because of possibility of diminished analgesia. "
    "If opioid use is warranted, consider a non-tramadol option."
)
CODEINE_NORMAL_TEXT = "Use codeine label-recommended age- or weight-specific dosing."
CODEINE_INTERMEDIATE_TEXT = (
    "Use codeine label-recommended age- or weight-specific dosing. "
    "If no response, and opioid use is warranted, consider a "
    "non-tramadol opioid."
)


def _recommend(client: TestClient, genotype: str, meds: list) -> dict:
    resp = client.post(
        "/api/v1/recommend",
        json={
            "gene": "CYP2D6",
            "genotype_input": genotype,
            "target_drug": "codeine",
            "active_medications": meds,
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _pheno(genotype: str, meds: list):
    """Run diplotype call + phenoconversion for CYP2D6 (no HTTP)."""
    diplotype = call_diplotype("CYP2D6", genotype)
    pheno = apply_phenoconversion(
        gene=diplotype.gene,
        genetic_phenotype=diplotype.genetic_phenotype,
        genetic_activity_score=diplotype.activity_score,
        active_medications=meds,
    )
    return diplotype, pheno


# ===========================================================================
# D7 — a repeated medication is ONE exposure, not two
# ===========================================================================

class TestDuplicateMedicationExposure:
    """D7: de-duplication is case-insensitive and applies to every strength."""

    def test_duplicate_moderate_applied_once_only(self):
        _, p = _pheno("*1/*2", ["duloxetine", "duloxetine"])
        assert p.genetic_activity_score == 2.0
        # ×0.5 exactly once — never 2.0 × 0.5 × 0.5 = 0.5
        assert p.effective_activity_score == pytest.approx(1.0)
        assert p.effective_phenotype == "intermediate"
        assert [e.drug for e in p.contributing_edges] == ["duloxetine"]
        assert sum("rule applied" in line for line in p.reasoning_path) == 1

    def test_duplicate_strong_edge_listed_once(self):
        _, p = _pheno("*1/*2", ["bupropion", "bupropion", "bupropion"])
        assert p.effective_activity_score == 0
        assert p.effective_phenotype == "poor"
        assert [e.drug for e in p.contributing_edges] == ["bupropion"]

    def test_duplicate_weak_disclosed_once(self):
        _, p = _pheno("*1/*1", ["amiodarone", "amiodarone"])
        assert p.effective_activity_score == 2.0
        assert p.effective_phenotype == "normal"
        assert p.phenoconversion_applied is False
        assert [e.drug for e in p.disclosure_only_edges] == ["amiodarone"]
        assert len(p.interaction_warnings) == 1

    def test_deduplication_is_case_insensitive(self):
        _, p = _pheno("*1/*2", ["Duloxetine", "duloxetine", "DULOXETINE"])
        assert p.effective_activity_score == pytest.approx(1.0)
        assert [e.drug for e in p.contributing_edges] == ["duloxetine"]

    def test_repeated_medication_differs_from_two_distinct_inhibitors(self):
        """
        Guards the failure mode directly: one drug listed once must NOT behave
        like two drugs. 'duloxetine' twice → AS 1.0; 'duloxetine'+'sertraline'
        (two genuinely distinct moderate inhibitors) → AS 0.5 is NOT what the
        addendum's arithmetic gives either (each ×0.5 in sequence), so we assert
        the single-exposure value and that the two-drug case lists two edges.
        """
        _, dup = _pheno("*1/*2", ["duloxetine", "duloxetine"])
        _, two = _pheno("*1/*2", ["duloxetine", "sertraline"])
        assert dup.effective_activity_score == pytest.approx(1.0)
        assert [e.drug for e in dup.contributing_edges] == ["duloxetine"]
        assert [e.drug for e in two.contributing_edges] == ["duloxetine", "sertraline"]

    def test_duplicate_medication_via_http(self, client):
        body = _recommend(client, "*1/*2", ["duloxetine"] * 3)
        assert body["genetic_phenotype"] == "normal"
        assert body["effective_phenotype"] == "intermediate"
        assert body["effective_activity_score"] == pytest.approx(1.0)
        assert len(body["contributing_edges"]) == 1
        assert body["evidence_level"] == "Moderate"  # intermediate band row


# ===========================================================================
# D8 — medication input order must not change the output body
# ===========================================================================

class TestMedicationOrderIndependence:
    """D8: every downstream list has a deterministic canonical order."""

    MEDS = ["bupropion", "duloxetine", "sertraline", "amiodarone"]

    def test_all_24_permutations_agree_on_clinical_result(self):
        perms = list(itertools.permutations(self.MEDS))
        assert len(perms) == 24
        results = [_pheno("*1/*2", list(perm))[1] for perm in perms]
        first = results[0]
        assert first.effective_phenotype == "poor"
        assert first.effective_activity_score == 0
        for other in results[1:]:
            assert other.genetic_phenotype == first.genetic_phenotype
            assert other.genetic_activity_score == first.genetic_activity_score
            assert other.effective_phenotype == first.effective_phenotype
            assert other.effective_activity_score == first.effective_activity_score

    def test_all_permutations_agree_on_edges_warnings_and_reasoning(self):
        results = [
            _pheno("*1/*2", list(perm))[1]
            for perm in itertools.permutations(self.MEDS)
        ]
        first = results[0]
        # strong + 2 moderate contribute; weak is disclosure-only.
        assert [e.drug for e in first.contributing_edges] == [
            "bupropion",
            "duloxetine",
            "sertraline",
        ]
        assert [e.drug for e in first.disclosure_only_edges] == ["amiodarone"]
        for other in results[1:]:
            assert [e.to_dict() for e in other.contributing_edges] == [
                e.to_dict() for e in first.contributing_edges
            ]
            assert [e.to_dict() for e in other.disclosure_only_edges] == [
                e.to_dict() for e in first.disclosure_only_edges
            ]
            assert other.interaction_warnings == first.interaction_warnings
            assert other.reasoning_path == first.reasoning_path

    def test_permuted_http_requests_return_identical_bodies(self, client):
        forward = client.post(
            "/api/v1/recommend",
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*2",
                "target_drug": "codeine",
                "active_medications": self.MEDS,
            },
        )
        backward = client.post(
            "/api/v1/recommend",
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*2",
                "target_drug": "codeine",
                "active_medications": list(reversed(self.MEDS)),
            },
        )
        assert forward.status_code == backward.status_code == 200
        assert forward.json() == backward.json()

    def test_permuted_phenoconvert_requests_return_identical_bodies(self, client):
        payload = {
            "gene": "CYP2D6",
            "genetic_phenotype": "normal",
            "genetic_activity_score": 2.0,
        }
        a = client.post(
            "/api/v1/phenoconvert",
            json={**payload, "active_medications": ["duloxetine", "bupropion"]},
        )
        b = client.post(
            "/api/v1/phenoconvert",
            json={**payload, "active_medications": ["bupropion", "duloxetine"]},
        )
        assert a.status_code == b.status_code == 200
        assert a.json() == b.json()
        assert [e["drug"] for e in a.json()["contributing_edges"]] == [
            "bupropion",
            "duloxetine",
        ]


# ===========================================================================
# Baseline invariance: no interacting medication ⇒ effective == genetic
# ===========================================================================

class TestNoInteractionBaseline:
    """ACCEPTANCE_CRITERIA: effective_phenotype equals genetic_phenotype
    exactly when no interacting drug is present."""

    @pytest.mark.parametrize(
        "genotype,expected_phenotype",
        [
            ("*4/*4", "poor"),
            ("*1/*2", "normal"),
            ("*2x2/*10", "normal"),
            ("*1/*1xN", "ultrarapid"),
        ],
    )
    def test_empty_medication_list_is_exact_baseline(
        self, genotype, expected_phenotype
    ):
        diplotype, pheno = _pheno(genotype, [])
        assert diplotype.genetic_phenotype == expected_phenotype
        assert pheno.genetic_phenotype == expected_phenotype
        assert pheno.effective_phenotype == expected_phenotype
        assert pheno.effective_activity_score == diplotype.activity_score
        assert pheno.phenoconversion_applied is False
        assert pheno.contributing_edges == []
        assert pheno.disclosure_only_edges == []
        assert pheno.interaction_warnings == []

    def test_empty_medication_list_via_http(self, client):
        body = _recommend(client, "*4/*4", [])
        assert body["genetic_phenotype"] == "poor"
        assert body["effective_phenotype"] == "poor"
        assert body["effective_activity_score"] == 0
        assert body["phenoconversion_applied"] is False
        assert body["contributing_edges"] == []
        assert body["recommendation"] == CODEINE_POOR_TEXT


# ===========================================================================
# Add / remove / re-add medication (no hidden state)
# ===========================================================================

class TestAddRemoveMedicationSequences:
    """ACCEPTANCE_CRITERIA: ≥2 add/remove sequences with known outcomes, and
    the backend must hold no state between calls."""

    def _post(self, client, genotype, meds):
        return client.post(
            "/api/v1/recommend",
            json={
                "gene": "CYP2D6",
                "genotype_input": genotype,
                "target_drug": "codeine",
                "active_medications": meds,
            },
        )

    def test_sequence_strong_inhibitor_add_remove_readd(self, client):
        baseline = self._post(client, "*1/*1", [])
        added = self._post(client, "*1/*1", ["bupropion"])
        removed = self._post(client, "*1/*1", [])
        readded = self._post(client, "*1/*1", ["bupropion"])

        assert baseline.status_code == added.status_code == 200
        # genetic phenotype identical in every step; only effective moves.
        assert {
            r.json()["genetic_phenotype"]
            for r in (baseline, added, removed, readded)
        } == {"normal"}
        assert baseline.json()["effective_phenotype"] == "normal"
        assert added.json()["effective_phenotype"] == "poor"
        assert removed.json()["effective_phenotype"] == "normal"
        assert readded.json()["effective_phenotype"] == "poor"
        # No leftover state: the same input yields the same body.
        assert added.text == readded.text
        assert baseline.text == removed.text

    def test_sequence_moderate_accumulation_and_reversal(self, client):
        step_a = self._post(client, "*1/*10", ["duloxetine"])
        step_b = self._post(client, "*1/*10", ["duloxetine", "bupropion"])
        step_c = self._post(client, "*1/*10", ["bupropion"])
        back_to_a = self._post(client, "*1/*10", ["duloxetine"])

        # *1/*10 activity score 1.25 (normal) → ×0.5 → 0.625 (intermediate)
        assert step_a.json()["genetic_activity_score"] == 1.25
        assert step_a.json()["effective_activity_score"] == pytest.approx(0.625)
        assert step_a.json()["effective_phenotype"] == "intermediate"
        # adding a strong inhibitor drives it to 0 → poor
        assert step_b.json()["effective_activity_score"] == 0
        assert step_b.json()["effective_phenotype"] == "poor"
        assert step_c.json()["effective_activity_score"] == 0
        assert step_c.json()["effective_phenotype"] == "poor"
        # removing the strong inhibitor restores exactly the earlier state
        assert back_to_a.json()["effective_activity_score"] == pytest.approx(0.625)
        assert back_to_a.json()["effective_phenotype"] == "intermediate"
        assert back_to_a.text == step_a.text


# ===========================================================================
# Recommendation boundary: guideline lookup follows the EFFECTIVE phenotype
# ===========================================================================

class TestRecommendationBoundaryUsesEffectivePhenotype:
    """GOLDEN_CASES G2's rule, exercised where the two phenotypes actually
    differ in both directions."""

    def test_genetic_normal_effective_intermediate_uses_intermediate_row(
        self, client
    ):
        body = _recommend(client, "*1/*2", ["duloxetine"])
        assert body["genetic_phenotype"] == "normal"
        assert body["effective_phenotype"] == "intermediate"
        assert body["phenoconversion_applied"] is True
        assert body["recommendation"] == CODEINE_INTERMEDIATE_TEXT
        assert body["recommendation"] != CODEINE_NORMAL_TEXT
        assert body["evidence_level"] == "Moderate"  # intermediate row, not normal's Strong

    def test_genetic_intermediate_effective_poor_uses_poor_row(self, client):
        body = _recommend(client, "*4/*10", ["bupropion"])
        assert body["genetic_phenotype"] == "intermediate"
        assert body["effective_activity_score"] == 0
        assert body["effective_phenotype"] == "poor"
        assert body["recommendation"] == CODEINE_POOR_TEXT
        assert body["evidence_level"] == "Strong"
        # The genetic phenotype is still reported, unchanged (Rule #4).
        # CPIC activity values: *4 = 0, *10 = 0.25, so *4/*10 = 0.25.
        assert body["genetic_activity_score"] == 0.25

    def test_genetic_phenotype_survives_phenoconversion_unchanged(self, client):
        for genotype, expected_genetic in [
            ("*1/*2", "normal"),
            ("*4/*10", "intermediate"),
            ("*4/*4", "poor"),
        ]:
            with_med = _recommend(client, genotype, ["bupropion"])
            without_med = _recommend(client, genotype, [])
            assert with_med["genetic_phenotype"] == expected_genetic
            assert without_med["genetic_phenotype"] == expected_genetic
            assert with_med["genetic_activity_score"] == (
                without_med["genetic_activity_score"]
            )


# ===========================================================================
# Determinism
# ===========================================================================

class TestDeterminism:
    """Repeated identical requests must produce identical, deterministic
    output — phenotype, scores, confidence-bearing fields, reasoning, JSON."""

    def test_repeated_recommend_byte_identical(self, client):
        payload = {
            "gene": "CYP2D6",
            "genotype_input": "*1/*2",
            "target_drug": "codeine",
            "active_medications": ["bupropion", "duloxetine"],
        }
        responses = [client.post("/api/v1/recommend", json=payload) for _ in range(3)]
        assert {r.status_code for r in responses} == {200}
        assert len({r.text for r in responses}) == 1

    def test_repeated_phenoconvert_byte_identical(self, client):
        payload = {
            "gene": "CYP2D6",
            "genetic_phenotype": "normal",
            "genetic_activity_score": 2.0,
            "active_medications": ["bupropion", "duloxetine", "amiodarone"],
        }
        responses = [client.post("/api/v1/phenoconvert", json=payload) for _ in range(3)]
        assert len({r.text for r in responses}) == 1

    def test_repeated_diplotype_byte_identical(self, client):
        payload = {"gene": "CYP2D6", "genotype_input": "*10/*4"}
        responses = [client.post("/api/v1/diplotype", json=payload) for _ in range(3)]
        assert len({r.text for r in responses}) == 1

    def test_json_key_structure_is_stable(self, client):
        a = _recommend(client, "*1/*2", ["bupropion"])
        b = _recommend(client, "*1/*2", ["bupropion"])
        assert list(a.keys()) == list(b.keys())
        assert a == b


# ===========================================================================
# Safety / uncertainty states never leak a normal dosing recommendation
# ===========================================================================

_DOSING_FRAGMENTS = (
    "Avoid codeine",
    "Use codeine",
    "Use standard dose",
    "Avoid standard-dose",
    "Avoid clopidogrel",
    "No recommendation.",
)


def _assert_no_dosing_output(body: dict) -> None:
    """No error/uncertainty state may carry dosing text or clinical fields."""
    serialized = json.dumps(body)
    for fragment in _DOSING_FRAGMENTS:
        assert fragment not in serialized, f"dosing text leaked: {fragment!r}"
    assert not body.get("recommendation")
    assert not body.get("effective_phenotype")
    assert not body.get("evidence_level")


class TestSafetyStatesNeverLeakDosingOutput:
    CASES = [
        (
            # Unknown gene = no sourced resource, so `unsupported_combination`
            # (404) — unified with /diplotype (Prompt 7 §8).
            "unsupported_gene",
            {"gene": "CYP3A4", "genotype_input": "*1/*1",
             "target_drug": "codeine", "active_medications": []},
            404,
            "unsupported_combination",
        ),
        (
            "unsupported_diplotype",
            {"gene": "CYP2D6", "genotype_input": "*99/*99",
             "target_drug": "codeine", "active_medications": []},
            404,
            "unsupported_combination",
        ),
        (
            "unsupported_gene_drug_pair",
            {"gene": "CYP2D6", "genotype_input": "*1/*1",
             "target_drug": "clopidogrel", "active_medications": []},
            404,
            "unsupported_combination",
        ),
        (
            "unsupported_medication",
            {"gene": "CYP2D6", "genotype_input": "*1/*1",
             "target_drug": "codeine", "active_medications": ["wonderdrug"]},
            400,
            "invalid_input",
        ),
        (
            "missing_required_indication",
            {"gene": "CYP2C19", "genotype_input": "*1/*2",
             "target_drug": "clopidogrel", "active_medications": []},
            422,
            "indication_required",
        ),
        (
            "indeterminate_diplotype",
            {"gene": "CYP2D6", "genotype_input": "*1/*22",
             "target_drug": "codeine", "active_medications": []},
            422,
            None,
        ),
        (
            "conflicting_source_data",
            {"gene": "CYP2D6", "genotype_input": "*1/*10",
             "target_drug": "codeine", "active_medications": ["terbinafine"]},
            409,
            "conflicting_source_data",
        ),
        (
            "malformed_body",
            {"gene": 1},
            422,
            "invalid_input",
        ),
    ]

    @pytest.mark.parametrize(
        "name,payload,expected_status,expected_error",
        CASES,
        ids=[case[0] for case in CASES],
    )
    def test_state_is_explicit_and_never_dosing(
        self, client, name, payload, expected_status, expected_error
    ):
        resp = client.post("/api/v1/recommend", json=payload)
        assert resp.status_code == expected_status
        body = resp.json()
        if expected_error is None:
            assert body.get("error") is None
        else:
            assert body.get("error") == expected_error
        _assert_no_dosing_output(body)

    def test_indeterminate_state_is_structured(self, client):
        resp = client.post(
            "/api/v1/recommend",
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*22",
                "target_drug": "codeine",
                "active_medications": [],
            },
        )
        body = resp.json()
        assert body["ambiguity_type"] == "indeterminate"
        assert body["recommendation_action"] == "no_recommendation"
        assert body["candidate_diplotypes"] == ["*1/*22"]
        assert body["candidate_phenotypes"] == ["indeterminate"]

    def test_confidence_conflict_state_carries_its_source_note(self, client):
        resp = client.post(
            "/api/v1/recommend",
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*10",
                "target_drug": "codeine",
                "active_medications": ["terbinafine"],
            },
        )
        assert resp.status_code == 409
        assert "disputed" in resp.json()["message"]

    def test_range_activity_score_blocks_silent_adjustment(self, client):
        """*1/*1xN carries '>2.25' — never coerced to a number. A moderate
        inhibitor whose effect depends on that unknown value therefore cannot be
        resolved, so the pipeline degrades to the explicit 'insufficient_data'
        state (Prompt 4) and emits NO dosing output at all — rather than
        reporting the unadjusted genetic band as if it were the effective one."""
        resp = client.post(
            "/api/v1/recommend",
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*1xN",
                "target_drug": "codeine",
                "active_medications": ["duloxetine"],
            },
        )
        assert resp.status_code == 422
        body = resp.json()
        assert body["error"] == "insufficient_data"
        # The evidence gap is named (caller's own input), the dosing output is not.
        assert "duloxetine" in body["message"]
        _assert_no_dosing_output(body)

    def test_range_activity_score_state_is_explicit_on_phenoconvert(self, client):
        """The /phenoconvert probe cannot reach this state without a score (the
        router requires one unless the phenotype is poor), so the request is
        rejected explicitly rather than silently answered."""
        resp = client.post(
            "/api/v1/phenoconvert",
            json={
                "gene": "CYP2D6",
                "genetic_phenotype": "ultrarapid",
                "genetic_activity_score": None,
                "active_medications": ["duloxetine"],
            },
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_input"

    def test_cyp2c19_never_gets_cyp2d6_arithmetic(self, client):
        """All CYP2C19 interaction rows say NO PHENOTYPE SHIFT — warning only."""
        resp = client.post(
            "/api/v1/recommend",
            json={
                "gene": "CYP2C19",
                "genotype_input": "*1/*1",
                "target_drug": "clopidogrel",
                "indication": "ACS/PCI",
                "active_medications": ["omeprazole", "esomeprazole"],
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["genetic_phenotype"] == "normal"
        assert body["effective_phenotype"] == "normal"
        assert body["phenoconversion_applied"] is False
        assert body["contributing_edges"] == []
        assert len(body["interaction_warnings"]) == 2
        assert "NO PHENOTYPE SHIFT for CYP2C19" in "\n".join(body["reasoning_path"])

    def test_unsupported_medication_on_phenoconvert_is_rejected(self, client):
        resp = client.post(
            "/api/v1/phenoconvert",
            json={
                "gene": "CYP2D6",
                "genetic_phenotype": "normal",
                "genetic_activity_score": 2.0,
                "active_medications": ["wonderdrug"],
            },
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_input"

    def test_unsupported_diplotype_on_diplotype_endpoint(self, client):
        resp = client.post(
            "/api/v1/diplotype",
            json={"gene": "CYP2D6", "genotype_input": "*99/*99"},
        )
        assert resp.status_code == 404
        assert resp.json()["error"] == "unsupported_combination"


# ===========================================================================
# Reasoning trace: specific, row-level, end-to-end
# ===========================================================================

class TestReasoningTraceSpecificity:
    """AGENTS.md Rule #3: the trace must identify the actual evidence — the
    diplotype row, the genetic phenotype, the interaction row(s), the
    transformation, the effective phenotype, and the guideline row."""

    PAYLOAD = {
        "gene": "CYP2D6",
        "genotype_input": "*1/*2",
        "target_drug": "codeine",
        "active_medications": ["bupropion"],
    }

    def test_trace_names_every_step_of_the_pipeline(self, client):
        body = client.post("/api/v1/recommend", json=self.PAYLOAD).json()
        joined = "\n".join(body["reasoning_path"])
        # 1. genotype/diplotype evidence
        assert "star_allele_reference" in joined
        # 2. genetic phenotype evidence (the transformation summary)
        assert "genetic_phenotype=normal (preserved unchanged)" in joined
        # 3. medication interaction evidence, by row id
        assert "enzyme_interaction_reference row id: 1" in joined
        # 4. the phenoconversion transformation actually applied
        assert "activity_score = 0 (strong CYP2D6 inhibitor rule, CPIC 2021)" in joined
        # 5. the effective phenotype
        assert "effective_phenotype=poor" in joined
        # 6. recommendation evidence, with provenance class
        assert "cpic_guideline row id: 4" in joined
        assert "source_class=cpic_guideline" in joined
        assert "recommendation selected from effective_phenotype='poor'" in joined

    def test_transformation_summary_records_the_arithmetic(self, client):
        body = client.post("/api/v1/recommend", json=self.PAYLOAD).json()
        summary = [r for r in body["reasoning_path"] if r.startswith("phenoconversion result:")]
        assert len(summary) == 1
        line = summary[0]
        assert "genetic_activity_score=2" in line
        assert "effective_activity_score=0," in line
        assert "effective_phenotype=poor," in line
        assert "phenoconversion_applied=true" in line

    def test_trace_does_not_claim_an_adjustment_that_did_not_happen(self, client):
        """Weak inhibitor: the trace must say disclosure-only and the summary
        must report no adjustment (guards audit finding E)."""
        body = client.post(
            "/api/v1/recommend",
            json={**self.PAYLOAD, "active_medications": ["amiodarone"]},
        ).json()
        joined = "\n".join(body["reasoning_path"])
        assert "weak inhibitor: disclosure only" in joined
        assert "effective_activity_score=2," in joined
        assert "phenoconversion_applied=false" in joined

    def test_no_interaction_trace_still_records_the_baseline(self, client):
        body = client.post(
            "/api/v1/recommend", json={**self.PAYLOAD, "active_medications": []}
        ).json()
        joined = "\n".join(body["reasoning_path"])
        assert "phenoconversion result:" in joined
        assert "effective_activity_score=2," in joined
        assert "phenoconversion_applied=false" in joined

    def test_phenoconvert_trace_is_row_specific(self, client):
        resp = client.post(
            "/api/v1/phenoconvert",
            json={
                "gene": "CYP2D6",
                "genetic_phenotype": "normal",
                "genetic_activity_score": 2.0,
                "active_medications": ["duloxetine"],
            },
        )
        joined = "\n".join(resp.json()["reasoning_path"])
        assert "enzyme_interaction_reference row id: 6" in joined
        assert "activity_score = activity_score × 0.5" in joined
        assert "effective_activity_score=1," in joined
        assert "effective_phenotype=intermediate," in joined

    def test_diplotype_trace_names_the_reference_row(self, client):
        body = client.post(
            "/api/v1/diplotype",
            json={"gene": "CYP2D6", "genotype_input": "*1/*2"},
        ).json()
        joined = "\n".join(body["reasoning_path"])
        assert "star_allele_reference" in joined
        assert "diplotype=*1/*2" in joined


# ===========================================================================
# Diplotype normalization
# ===========================================================================

class TestDiplotypeNormalization:
    """Normalization is deterministic and narrow: it tolerates allele order
    and whitespace, and does NOT broaden the accepted input syntax."""

    def test_allele_order_is_order_independent_and_canonical(self):
        forward = call_diplotype("CYP2D6", "*4/*10")
        reversed_ = call_diplotype("CYP2D6", "*10/*4")
        assert forward.found and reversed_.found
        assert forward.genetic_phenotype == "intermediate"
        assert reversed_.genetic_phenotype == "intermediate"
        assert forward.activity_score == reversed_.activity_score == 0.25
        # Both resolve to the reference table's own canonical spelling.
        assert forward.diplotype == reversed_.diplotype == "*4/*10"

    def test_allele_order_normalization_survives_http(self, client):
        resp = client.post(
            "/api/v1/diplotype",
            json={"gene": "CYP2D6", "genotype_input": "*10/*4"},
        )
        assert resp.status_code == 200
        assert resp.json()["diplotype"] == "*4/*10"
        assert resp.json()["genetic_phenotype"] == "intermediate"

    @pytest.mark.parametrize(
        "raw", ["*4/*10", " *4/*10 ", "*4 / *10", "*4/ *10"]
    )
    def test_whitespace_tolerated_deterministically(self, raw):
        result = call_diplotype("CYP2D6", raw)
        assert result.found is True
        assert result.diplotype == "*4/*10"
        assert result.genetic_phenotype == "intermediate"

    def test_gene_symbol_case_insensitive_but_diplotype_returned_canonically(self):
        lower = call_diplotype("cyp2d6", "*4/*10")
        upper = call_diplotype("CYP2D6", "*4/*10")
        assert lower.found is upper.found is True
        assert lower.diplotype == upper.diplotype == "*4/*10"
        assert lower.genetic_phenotype == upper.genetic_phenotype

    def test_normalization_is_deterministic_across_repeats(self):
        observed = {call_diplotype("CYP2D6", "*10/*4").diplotype for _ in range(5)}
        assert observed == {"*4/*10"}

    @pytest.mark.parametrize(
        "raw", ["*4*10", "*4//*10", "*4", "4/*10", "*4/*10/*41", "*40/*10"]
    )
    def test_normalization_does_not_broaden_accepted_formats(self, raw):
        """Malformed or unknown diplotype strings fall through to the explicit
        unsupported state — they are never partially parsed or guessed."""
        result = call_diplotype("CYP2D6", raw)
        assert result.found is False
        assert not result.genetic_phenotype


# ===========================================================================
# Ambiguity is explicit and structured at the caller boundary too
# ===========================================================================

class TestDiplotypeAmbiguityStructurallyExposed:
    """DATA_MODEL_ADDENDUM.md §1: the structured ambiguity object must be
    visible, and the two ambiguity types must be distinguishable."""

    def test_indeterminate_422_carries_structured_object(self, client):
        resp = client.post(
            "/api/v1/diplotype",
            json={"gene": "CYP2D6", "genotype_input": "*1/*22"},
        )
        assert resp.status_code == 422
        body = resp.json()
        assert body["is_ambiguous"] is True
        assert body["ambiguity_type"] == "indeterminate"
        assert body["candidate_diplotypes"] == ["*1/*22"]
        assert body["candidate_phenotypes"] == ["indeterminate"]
        assert body["recommendation_action"] == "no_recommendation"
        # API_SPEC's pre-existing field is retained (additive change).
        assert body["ambiguous_alternatives"] == ["*1/*22"]
        assert body["message"]
        _assert_no_dosing_output(body)

    def test_candidate_set_422_is_distinguishable_from_indeterminate(self, client):
        resp = client.post(
            "/api/v1/diplotype",
            json={"gene": "CYP2C19", "genotype_input": "*2/*17"},
        )
        assert resp.status_code == 422
        body = resp.json()
        assert body["is_ambiguous"] is True
        assert body["ambiguity_type"] == "candidate_set"
        assert body["recommendation_action"] == "present_candidates_for_clinical_review"
        assert body["candidate_diplotypes"] == ["*2/*17"]
        assert body["candidate_phenotypes"]
        assert body["candidate_phenotypes"][0].startswith("intermediate")

    def test_ambiguous_never_returns_a_confident_single_answer(self, client):
        resp = client.post(
            "/api/v1/diplotype",
            json={"gene": "CYP2D6", "genotype_input": "*1/*22"},
        )
        assert resp.status_code != 200
        assert "genetic_phenotype" not in resp.json()
