"""
Pytest tests for GOLDEN_CASES.md — reference test cases for the VEDA
Diplotype Caller + Phenoconversion Engine.

Scope (GOLDEN_CASES.md header): G1-G5 and G10, G12 are in scope for this
phase. G6, G7, G11 involve CYP2C19 or warfarin and are NOT in scope. G8, G9
(warfarin) are NOT in scope.

Every case uses the exact request payload and asserts the exact expected
fields from GOLDEN_CASES.md. No additional cases with different expected
outputs are invented here (per the header instruction: new scenarios must be
added to GOLDEN_CASES.md first with a cited source).

All cases run offline against the canonical CSV seed files — no live Supabase.
"""
from __future__ import annotations

import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Path setup — ensure 'backend' is on sys.path so 'app.*' imports resolve
# regardless of where pytest is invoked from.
# ---------------------------------------------------------------------------
_TESTS_DIR = Path(__file__).resolve().parent          # backend/tests/
_BACKEND_DIR = _TESTS_DIR.parent                       # backend/
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

_REPO_ROOT = _BACKEND_DIR.parent
for _env_var, _csv_name in [
    ("VEDA_STAR_ALLELES_CSV", "star_alleles.csv"),
    ("VEDA_ENZYME_INTERACTIONS_CSV", "enzyme_interactions.csv"),
    ("VEDA_CPIC_GUIDELINES_CSV", "cpic_guidelines.csv"),
]:
    import os
    os.environ.setdefault(
        _env_var, str(_REPO_ROOT / "supabase" / "seed-data" / _csv_name)
    )

import pytest
from fastapi.testclient import TestClient

from app.main import app

# Reset service caches so tests always load fresh from the canonical CSVs.
import app.services.diplotype_caller as _diplotype_svc
import app.services.phenoconversion_engine as _pheno_svc
import app.services.recommendation_composer as _composer_svc

_diplotype_svc._REFERENCE_CACHE = None
_pheno_svc.reset_caches()
_composer_svc.reset_guideline_cache()

from app.services.diplotype_caller import call_diplotype  # noqa: E402
from app.services.phenoconversion_engine import (  # noqa: E402
    ConflictingSourceDataError,
    apply_phenoconversion,
    score_to_band,
)
from app.services.recommendation_composer import compose_recommendation  # noqa: E402


@pytest.fixture(scope="module")
def client() -> TestClient:
    """HTTP test client for the FastAPI app."""
    return TestClient(app)


# ===========================================================================
# G1 — CYP2D6 Poor Metabolizer, No Medications
# ===========================================================================

G1_INPUT = {
    "gene": "CYP2D6",
    "genotype_input": "*4/*4",
    "target_drug": "codeine",
    "active_medications": [],
}


class TestG1CYP2D6PoorNoMedications:
    """GOLDEN_CASES.md G1."""

    def test_g1_service_pipeline(self):
        diplotype = call_diplotype(G1_INPUT["gene"], G1_INPUT["genotype_input"])
        assert diplotype.found is True
        assert diplotype.is_ambiguous is False
        assert diplotype.genetic_phenotype == "poor"
        assert diplotype.activity_score == 0  # activity_score: 0

        pheno = apply_phenoconversion(
            gene=diplotype.gene,
            genetic_phenotype=diplotype.genetic_phenotype,
            genetic_activity_score=diplotype.activity_score,
            active_medications=G1_INPUT["active_medications"],
        )
        assert pheno.effective_phenotype == "poor"  # identical to genetic
        assert pheno.phenoconversion_applied is False

        composed = compose_recommendation(
            gene=diplotype.gene,
            target_drug=G1_INPUT["target_drug"],
            genetic_phenotype=diplotype.genetic_phenotype,
            pheno=pheno,
            ambiguity=diplotype.ambiguity,
            diplotype_reasoning=diplotype.reasoning_path,
        )
        assert composed.recommendation == (
            "Avoid codeine use because of possibility of diminished analgesia. "
            "If opioid use is warranted, consider a non-tramadol option."
        )
        assert composed.evidence_level == "Strong"
        assert composed.is_ambiguous is False

    def test_g1_http(self, client: TestClient):
        resp = client.post("/api/v1/recommend", json=G1_INPUT)
        assert resp.status_code == 200
        body = resp.json()
        assert body["genetic_phenotype"] == "poor"
        assert body["effective_phenotype"] == "poor"
        assert body["genetic_activity_score"] == 0
        assert body["effective_activity_score"] == 0
        assert body["phenoconversion_applied"] is False
        assert body["recommendation"] == (
            "Avoid codeine use because of possibility of diminished analgesia. "
            "If opioid use is warranted, consider a non-tramadol option."
        )
        assert body["evidence_level"] == "Strong"
        assert body["is_ambiguous"] is False


# ===========================================================================
# G2 — CYP2D6 Normal Metabolizer, Strong Inhibitor Present
#      (Phenoconversion to Poor) — the single most important test case
# ===========================================================================

G2_INPUT = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*2",
    "target_drug": "codeine",
    "active_medications": ["bupropion"],
}


class TestG2StrongInhibitorPhenoconversion:
    """GOLDEN_CASES.md G2."""

    def test_g2_service_pipeline(self):
        diplotype = call_diplotype(G2_INPUT["gene"], G2_INPUT["genotype_input"])
        assert diplotype.genetic_phenotype == "normal"
        assert diplotype.activity_score == 2.0

        pheno = apply_phenoconversion(
            gene=diplotype.gene,
            genetic_phenotype=diplotype.genetic_phenotype,
            genetic_activity_score=diplotype.activity_score,
            active_medications=G2_INPUT["active_medications"],
        )
        assert pheno.genetic_activity_score == 2.0
        assert pheno.effective_activity_score == 0  # strong inhibitor → AS = 0
        assert pheno.effective_phenotype == "poor"
        assert pheno.phenoconversion_applied is True
        assert [e.to_dict() for e in pheno.contributing_edges] == [
            {"drug": "bupropion", "interaction_type": "inhibitor", "strength": "strong"}
        ]

        composed = compose_recommendation(
            gene=diplotype.gene,
            target_drug=G2_INPUT["target_drug"],
            genetic_phenotype=diplotype.genetic_phenotype,
            pheno=pheno,
            ambiguity=diplotype.ambiguity,
            diplotype_reasoning=diplotype.reasoning_path,
        )
        # Recommendation must reflect POOR, not NORMAL — composed from
        # effective_phenotype, never genetic_phenotype.
        assert composed.recommendation == (
            "Avoid codeine use because of possibility of diminished analgesia. "
            "If opioid use is warranted, consider a non-tramadol option."
        )
        assert composed.effective_phenotype == "poor"

    def test_g2_http(self, client: TestClient):
        resp = client.post("/api/v1/recommend", json=G2_INPUT)
        assert resp.status_code == 200
        body = resp.json()
        assert body["genetic_phenotype"] == "normal"
        assert body["genetic_activity_score"] == 2.0
        assert body["effective_activity_score"] == 0
        assert body["effective_phenotype"] == "poor"
        assert body["phenoconversion_applied"] is True
        assert body["contributing_edges"] == [
            {"drug": "bupropion", "interaction_type": "inhibitor", "strength": "strong"}
        ]
        assert body["recommendation"] == (
            "Avoid codeine use because of possibility of diminished analgesia. "
            "If opioid use is warranted, consider a non-tramadol option."
        )
        assert body["is_ambiguous"] is False
        # The POOR recommendation — never the NORMAL one.
        assert "Use codeine label-recommended" not in body["recommendation"]

    def test_g2_full_pipeline_rule_trace(self, client: TestClient):
        """Rule #3: every clinically relevant output has a reasoning path."""
        resp = client.post("/api/v1/recommend", json=G2_INPUT)
        body = resp.json()
        joined = "\n".join(body["reasoning_path"])
        assert "star_allele_reference" in joined
        assert "enzyme_interaction_reference" in joined
        assert "cpic_guideline" in joined
        assert "source_class=cpic_guideline" in joined  # addendum §4


# ===========================================================================
# G3 — CYP2D6 Normal (Reduced) Metabolizer, Moderate Inhibitor Present
# ===========================================================================

G3_INPUT = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*10",
    "target_drug": "codeine",
    "active_medications": ["duloxetine"],
}


class TestG3ModerateInhibitor:
    """GOLDEN_CASES.md G3."""

    def test_g3_service_pipeline(self):
        diplotype = call_diplotype(G3_INPUT["gene"], G3_INPUT["genotype_input"])
        assert diplotype.genetic_phenotype == "normal"
        assert diplotype.activity_score == 1.25

        pheno = apply_phenoconversion(
            gene=diplotype.gene,
            genetic_phenotype=diplotype.genetic_phenotype,
            genetic_activity_score=diplotype.activity_score,
            active_medications=G3_INPUT["active_medications"],
        )
        assert pheno.effective_activity_score == pytest.approx(0.625)  # 1.25 × 0.5
        assert pheno.effective_phenotype == "intermediate"  # 0 < 0.625 < 1.25
        assert pheno.phenoconversion_applied is True
        assert [e.to_dict() for e in pheno.contributing_edges] == [
            {"drug": "duloxetine", "interaction_type": "inhibitor", "strength": "moderate"}
        ]

        composed = compose_recommendation(
            gene=diplotype.gene,
            target_drug=G3_INPUT["target_drug"],
            genetic_phenotype=diplotype.genetic_phenotype,
            pheno=pheno,
            ambiguity=diplotype.ambiguity,
            diplotype_reasoning=diplotype.reasoning_path,
        )
        # Intermediate-band recommendation, evidence_level Moderate.
        assert composed.recommendation == (
            "Use codeine label-recommended age- or weight-specific dosing. "
            "If no response, and opioid use is warranted, consider a "
            "non-tramadol opioid."
        )
        assert composed.evidence_level == "Moderate"

    def test_g3_http(self, client: TestClient):
        resp = client.post("/api/v1/recommend", json=G3_INPUT)
        assert resp.status_code == 200
        body = resp.json()
        assert body["genetic_phenotype"] == "normal"
        assert body["genetic_activity_score"] == 1.25
        assert body["effective_activity_score"] == pytest.approx(0.625)
        assert body["effective_phenotype"] == "intermediate"
        assert body["phenoconversion_applied"] is True
        assert body["contributing_edges"] == [
            {"drug": "duloxetine", "interaction_type": "inhibitor", "strength": "moderate"}
        ]
        assert body["evidence_level"] == "Moderate"
        assert "If no response" in body["recommendation"]  # intermediate text
        assert body["is_ambiguous"] is False


# ===========================================================================
# G4 — CYP2D6 Normal Metabolizer, Weak Inhibitor Present (No Phenotype Change)
#      Guards the exact bug the audit flagged (audit finding E)
# ===========================================================================

G4_INPUT = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*1",
    "target_drug": "codeine",
    "active_medications": ["amiodarone"],
}


class TestG4WeakInhibitorNoShift:
    """GOLDEN_CASES.md G4."""

    def test_g4_service_pipeline(self):
        diplotype = call_diplotype(G4_INPUT["gene"], G4_INPUT["genotype_input"])
        assert diplotype.genetic_phenotype == "normal"
        assert diplotype.activity_score == 2.0

        pheno = apply_phenoconversion(
            gene=diplotype.gene,
            genetic_phenotype=diplotype.genetic_phenotype,
            genetic_activity_score=diplotype.activity_score,
            active_medications=G4_INPUT["active_medications"],
        )
        # Weak inhibitors do NOT adjust the activity score.
        assert pheno.effective_activity_score == 2.0
        assert pheno.effective_phenotype == "normal"
        assert pheno.phenoconversion_applied is False
        # Weak interactions are disclosed but do NOT count as applied
        # phenoconversion → contributing_edges stays empty.
        assert pheno.contributing_edges == []
        assert len(pheno.disclosure_only_edges) == 1
        assert pheno.disclosure_only_edges[0].drug == "amiodarone"
        assert len(pheno.interaction_warnings) == 1

        composed = compose_recommendation(
            gene=diplotype.gene,
            target_drug=G4_INPUT["target_drug"],
            genetic_phenotype=diplotype.genetic_phenotype,
            pheno=pheno,
            ambiguity=diplotype.ambiguity,
            diplotype_reasoning=diplotype.reasoning_path,
        )
        assert composed.recommendation == (
            "Use codeine label-recommended age- or weight-specific dosing."
        )

    def test_g4_http(self, client: TestClient):
        resp = client.post("/api/v1/recommend", json=G4_INPUT)
        assert resp.status_code == 200
        body = resp.json()
        assert body["genetic_phenotype"] == "normal"
        assert body["genetic_activity_score"] == 2.0
        assert body["effective_activity_score"] == 2.0
        assert body["effective_phenotype"] == "normal"
        assert body["phenoconversion_applied"] is False
        assert body["contributing_edges"] == []
        assert body["recommendation"] == (
            "Use codeine label-recommended age- or weight-specific dosing."
        )

    def test_g4_band_lookup_exact_boundaries(self):
        """Band lookup itself must match the CPIC 2021 bands (addendum §2)."""
        assert score_to_band(0) == "poor"
        assert score_to_band(0.5) == "intermediate"
        assert score_to_band(1.25) == "normal"   # 1.25 ≤ AS ≤ 2.25
        assert score_to_band(2.25) == "normal"
        assert score_to_band(2.5) == "ultrarapid"


# ===========================================================================
# G5 — CYP2D6 Indeterminate Diplotype (Must Be Hard-Blocked)
# ===========================================================================

G5_INPUT = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*22",
    "target_drug": "codeine",
    "active_medications": [],
}


class TestG5IndeterminateHardBlock:
    """GOLDEN_CASES.md G5 — hard-block correctness, not a soft warning."""

    def test_g5_service_structured_ambiguity(self):
        """Addendum §1: structured ambiguity object, not prose."""
        diplotype = call_diplotype(G5_INPUT["gene"], G5_INPUT["genotype_input"])
        assert diplotype.found is True
        assert diplotype.is_ambiguous is True
        assert diplotype.ambiguity is not None
        assert diplotype.ambiguity.ambiguity_type == "indeterminate"
        assert diplotype.ambiguity.candidate_diplotypes == ["*1/*22"]
        assert diplotype.ambiguity.candidate_phenotypes == ["indeterminate"]
        assert diplotype.ambiguity.recommendation_action == "no_recommendation"
        # Never a guessed standard phenotype like "intermediate".
        assert diplotype.genetic_phenotype != "intermediate"
        assert diplotype.genetic_phenotype.startswith("indeterminate")

    def test_g5_service_composer_hard_block(self):
        diplotype = call_diplotype(G5_INPUT["gene"], G5_INPUT["genotype_input"])
        composed = compose_recommendation(
            gene=diplotype.gene,
            target_drug=G5_INPUT["target_drug"],
            genetic_phenotype=diplotype.genetic_phenotype,
            pheno=None,  # pipeline short-circuits before medication processing
            ambiguity=diplotype.ambiguity,
            diplotype_reasoning=diplotype.reasoning_path,
        )
        assert composed.recommendation is None
        assert composed.recommendation_action == "no_recommendation"
        assert composed.is_ambiguous is True

    def test_g5_http_no_recommendation_text_anywhere(self, client: TestClient):
        """
        The test must assert that no recommendation string appears anywhere in
        the response body — not merely that a warning is attached alongside a
        guessed recommendation.
        """
        resp = client.post("/api/v1/recommend", json=G5_INPUT)
        assert resp.status_code == 422
        body = resp.json()
        assert body["is_ambiguous"] is True
        assert body["ambiguity_type"] == "indeterminate"
        assert body["candidate_diplotypes"] == ["*1/*22"]
        assert body["candidate_phenotypes"] == ["indeterminate"]
        assert body["recommendation_action"] == "no_recommendation"
        assert body["recommendation"] is None
        assert body["genetic_phenotype"] is None  # never a guessed phenotype
        assert body["effective_phenotype"] is None
        # Hard-block: the string 'recommendation' must not carry ANY non-null
        # dosing text anywhere in the response.
        assert body.get("recommendation") is None
        assert not body.get("evidence_level")
        for value in body.values():
            if isinstance(value, str):
                assert "Avoid codeine" not in value
                assert "Use codeine" not in value

    def test_g5_http_recommendation_field_absent_or_null(self, client: TestClient):
        resp = client.post("/api/v1/recommend", json=G5_INPUT)
        body = resp.json()
        assert "recommendation" not in body or body["recommendation"] is None


# ===========================================================================
# G10 — Phenoconversion Reverses When Medication Is Removed
# ===========================================================================

G10_STEP1_INPUT = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*1",
    "target_drug": "codeine",
    "active_medications": ["bupropion"],
}

G10_STEP2_INPUT = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*1",
    "target_drug": "codeine",
    "active_medications": [],
}


class TestG10PhenoconversionReversibility:
    """GOLDEN_CASES.md G10 — core separation rule (AGENTS.md Rule #4)."""

    def test_g10_service_two_steps(self):
        # Step 1: bupropion present → effective poor, genetic normal.
        d1 = call_diplotype(
            G10_STEP1_INPUT["gene"], G10_STEP1_INPUT["genotype_input"]
        )
        p1 = apply_phenoconversion(
            gene=d1.gene,
            genetic_phenotype=d1.genetic_phenotype,
            genetic_activity_score=d1.activity_score,
            active_medications=G10_STEP1_INPUT["active_medications"],
        )
        assert p1.effective_phenotype == "poor"
        assert p1.genetic_phenotype == "normal"

        # Step 2: bupropion removed → effective normal, genetic unchanged.
        d2 = call_diplotype(
            G10_STEP2_INPUT["gene"], G10_STEP2_INPUT["genotype_input"]
        )
        p2 = apply_phenoconversion(
            gene=d2.gene,
            genetic_phenotype=d2.genetic_phenotype,
            genetic_activity_score=d2.activity_score,
            active_medications=G10_STEP2_INPUT["active_medications"],
        )
        assert p2.effective_phenotype == "normal"
        assert p2.genetic_phenotype == "normal"

        # genetic_phenotype identical across both calls; only effective moves.
        assert p1.genetic_phenotype == p2.genetic_phenotype
        assert d1.genetic_phenotype == d2.genetic_phenotype
        assert p1.effective_phenotype != p2.effective_phenotype

    def test_g10_http(self, client: TestClient):
        resp1 = client.post("/api/v1/recommend", json=G10_STEP1_INPUT)
        assert resp1.status_code == 200
        body1 = resp1.json()
        assert body1["effective_phenotype"] == "poor"
        assert body1["genetic_phenotype"] == "normal"

        resp2 = client.post("/api/v1/recommend", json=G10_STEP2_INPUT)
        assert resp2.status_code == 200
        body2 = resp2.json()
        assert body2["effective_phenotype"] == "normal"
        assert body2["genetic_phenotype"] == "normal"

        # Assertion from GOLDEN_CASES.md: genetic_phenotype must be identical
        # across both calls. Only effective_phenotype changes.
        assert body1["genetic_phenotype"] == body2["genetic_phenotype"]
        assert body1["effective_phenotype"] != body2["effective_phenotype"]


# ===========================================================================
# G12 — Terbinafine Must Be Blocked, Not Silently Classified
# ===========================================================================

G12_INPUT = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*10",
    "target_drug": "codeine",
    "active_medications": ["terbinafine"],
}


class TestG12TerbinafineHardBlock:
    """GOLDEN_CASES.md G12 — BLOCKED-CONFLICTING seed row (audit finding C)."""

    def test_g12_service_raises_before_any_computation(self):
        diplotype = call_diplotype(G12_INPUT["gene"], G12_INPUT["genotype_input"])
        with pytest.raises(ConflictingSourceDataError):
            apply_phenoconversion(
                gene=diplotype.gene,
                genetic_phenotype=diplotype.genetic_phenotype,
                genetic_activity_score=diplotype.activity_score,
                active_medications=G12_INPUT["active_medications"],
            )

    def test_g12_http_conflict_disclosure(self, client: TestClient):
        resp = client.post("/api/v1/recommend", json=G12_INPUT)
        assert resp.status_code == 409
        body = resp.json()
        assert body["error"] == "conflicting_source_data"
        assert body["message"] == (
            "Terbinafine's CYP2D6 inhibition strength is disputed across "
            "sources and has not been adjudicated. This interaction cannot "
            "be scored until resolved."
        )

    def test_g12_http_no_phenotype_or_recommendation_computed(
        self, client: TestClient
    ):
        """No effective_phenotype or recommendation may be computed."""
        resp = client.post("/api/v1/recommend", json=G12_INPUT)
        body = resp.json()
        assert "effective_phenotype" not in body
        assert "recommendation" not in body or body["recommendation"] is None
        assert "genetic_phenotype" not in body


# ===========================================================================
# Range-valued activity score (*1/*1xN, '>2.25') + a value-dependent
# (moderate) inhibitor: the interaction cannot be resolved without the base
# score, so the pipeline degrades to the explicit typed 'insufficient_data'
# clinical state rather than reporting the unadjusted genetic band as if it
# were the effective one (Prompt 4 clinical state model + safety boundary).
# The engine's evidence-gap disclosure still reaches the API.
# ===========================================================================

RANGE_AS_INPUT = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*1xN",
    "target_drug": "codeine",
    "active_medications": ["duloxetine"],  # seeded moderate CYP2D6 inhibitor
}


class TestRangeActivityScoreUnresolvedInteraction:
    """Range score + moderate inhibitor ⇒ typed 'insufficient_data' state.

    Supplementary behaviour test (not a GOLDEN_CASES.md case): GOLDEN_CASES.md
    does not define this payload, so no golden expectation is being changed.
    """

    def test_recommend_degrades_to_insufficient_data(self, client: TestClient):
        resp = client.post("/api/v1/recommend", json=RANGE_AS_INPUT)
        assert resp.status_code == 422
        body = resp.json()
        assert body["error"] == "insufficient_data"
        # The evidence gap is named (caller's own input); no dosing output exists.
        assert "duloxetine" in body["message"]
        assert not body.get("recommendation")
        assert not body.get("effective_phenotype")
        assert not body.get("evidence_level")
        assert "genetic_phenotype" not in body

    def test_engine_reports_typed_state_evidence_gap_and_preserved_genotype(self):
        dip = call_diplotype("CYP2D6", "*1/*1xN")
        result = apply_phenoconversion(
            gene=dip.gene,
            genetic_phenotype=dip.genetic_phenotype,
            genetic_activity_score=dip.activity_score,
            active_medications=["duloxetine"],
        )
        # --- Typed, machine-readable state (never prose to be parsed) ---
        assert result.effective_state == "insufficient_data"
        assert result.unresolved_reasons
        # --- Genetic side preserved and distinct from the effective side ---
        assert result.genetic_phenotype == "ultrarapid"
        assert result.genetic_activity_score is None
        assert result.effective_phenotype != result.genetic_phenotype
        # --- No definite band, no adjustment claimed, no applied edge ---
        assert result.effective_activity_score is None
        assert result.phenoconversion_applied is False
        assert result.contributing_edges == []
        # --- Evidence gap disclosed, citing the seed row ---
        assert len(result.interaction_warnings) == 1
        warning = result.interaction_warnings[0]
        assert "duloxetine" in warning
        assert "range/undefined" in warning
        assert warning.count("duloxetine") == 1  # not duplicated unexpectedly
        joined = "\n".join(result.reasoning_path)
        assert "enzyme_interaction_reference" in joined
        assert "cannot be resolved rather than guessed" in joined
        assert "insufficient_data" in joined

    def test_no_interaction_at_a_range_score_stays_resolved(self, client: TestClient):
        """The escalation is conditional on an unresolved interaction: with no
        medications the range score is still the exact baseline."""
        resp = client.post(
            "/api/v1/recommend",
            json={**RANGE_AS_INPUT, "active_medications": []},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["effective_state"] == "resolved"
        assert body["genetic_phenotype"] == "ultrarapid"
        assert body["effective_phenotype"] == "ultrarapid"
        assert body["phenoconversion_applied"] is False


# ===========================================================================
# CYP2C19 *1/*1 + omeprazole: the seeded NO PHENOTYPE SHIFT interaction row
# surfaces as a structured interaction_warning in /recommend — warning only,
# with genetic/effective phenotype and activity scores untouched
# (audit finding D: no CYP2D6 arithmetic on CYP2C19).
#
# NOTE (foundation audit): this payload now carries indication='ACS/PCI'
# because DATA_MODEL_ADDENDUM.md §3 makes indication REQUIRED for
# CYP2C19 + clopidogrel (indication-specific CPIC branches). The previous
# payload omitted it and only passed because the composer silently defaulted
# to the ACS/PCI branch — behavior the addendum forbids (a required-
# indication omission must return 422 indication_required). Regression
# coverage for that contract lives in test_foundation_regression.py.
# ===========================================================================

CYP2C19_OMEPRAZOLE_INPUT = {
    "gene": "CYP2C19",
    "genotype_input": "*1/*1",
    "target_drug": "clopidogrel",
    "indication": "ACS/PCI",
    "active_medications": ["omeprazole"],
}


class TestCYP2C19InteractionWarningExposed:
    """CYP2C19 NO PHENOTYPE SHIFT rows are disclosed, never scored."""

    def test_cyp2c19_omeprazole_warning_http(self, client: TestClient):
        resp = client.post("/api/v1/recommend", json=CYP2C19_OMEPRAZOLE_INPUT)
        assert resp.status_code == 200
        body = resp.json()

        # --- Structured warning present, engine-sourced, not duplicated ---
        assert isinstance(body["interaction_warnings"], list)
        assert len(body["interaction_warnings"]) == 1
        warning = body["interaction_warnings"][0]
        assert "omeprazole" in warning
        assert "no phenotype shift applied" in warning
        assert warning.count("omeprazole") == 1

        # --- Phenotypes unchanged; no CYP2D6-style numeric adjustment ---
        assert body["genetic_phenotype"] == "normal"
        assert body["effective_phenotype"] == body["genetic_phenotype"]
        assert body["phenoconversion_applied"] is False
        assert body["genetic_activity_score"] is None
        assert body["effective_activity_score"] is None
        assert body["contributing_edges"] == []

        # --- Reasoning path cites the seed row (CSV mode cites the row id;
        # --- the full FDA clopidogrel-label citation lives on that seed row) ---
        joined = "\n".join(body["reasoning_path"])
        assert "enzyme_interaction_reference row id" in joined
        assert "NO PHENOTYPE SHIFT for CYP2C19" in joined

        # --- Guideline lookup ran against the UNSHIFTED phenotype ---
        assert body["recommendation"] == (
            "If considering clopidogrel, use at standard dose (75 mg/day)."
        )
        assert body["evidence_level"] == "Strong"


# ===========================================================================
# Cross-checks required by GOLDEN_CASES.md prose
# ===========================================================================

class TestGoldenCaseInvariants:
    """Invariants stated in GOLDEN_CASES.md / DATA_MODEL_ADDENDUM.md."""

    def test_activity_scores_are_numeric_end_to_end(self):
        """Addendum §2: numeric scores, not phenotype-string manipulation."""
        for diplotype_input, expected in [
            ("*4/*4", 0.0),
            ("*1/*1", 2.0),
            ("*1/*2", 2.0),
            ("*1/*10", 1.25),
        ]:
            result = call_diplotype("CYP2D6", diplotype_input)
            assert isinstance(result.activity_score, float)
            assert result.activity_score == expected

    def test_cyp2c19_never_gets_cyp2d6_arithmetic(self):
        """
        Addendum §2: CYP2C19 has no CPIC-published activity-score-based
        phenoconversion rule — NO PHENOTYPE SHIFT, never copied arithmetic.
        """
        result = apply_phenoconversion(
            gene="CYP2C19",
            genetic_phenotype="intermediate",
            genetic_activity_score=None,
            active_medications=["fluvoxamine"],
        )
        assert result.effective_phenotype == "intermediate"
        assert result.phenoconversion_applied is False
        assert result.contributing_edges == []
        assert len(result.interaction_warnings) == 1
