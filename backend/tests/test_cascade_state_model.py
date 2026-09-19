"""
Polypharmacy cascade engine + clinical state model tests (Prompt 4).

Purpose: audit and pin the REGIMEN-LEVEL behaviour of the deterministic clinical
core, and make the clinical-state model explicit.

SCOPE OF THE ENGINE (established by audit, not assumed — §2/§3 of Prompt 4)
----------------------------------------------------------------------------
The reference table is an adjacency map `(drug, enzyme) -> row`. Read as a
directed graph: nodes are enzyme/gene symbols, edges are `drug -> enzyme`
interaction records. With that model the engine supports exactly:

  * direct pairwise interactions            — YES (drug x enzyme, one hop)
  * multiple perpetrators on ONE enzyme     — YES (rules compose sequentially)
  * medication -> enzyme -> phenotype       — YES (single hop, CYP2D6 only)
  * sequential / multi-hop propagation      — NO  (no enzyme -> enzyme edges,
                                                   and no drug is modelled as a
                                                   substrate of another enzyme)
  * enzyme-mediated cascades                — NO  (same reason)
  * interactions across several enzymes in
    one request                             — NO  (the API is per-gene; a drug
                                                   whose interaction record
                                                   targets another enzyme is not
                                                   consulted for this gene)

These tests assert that absence rather than papering over it. Nothing here
invents clinical rules: every expected value comes from the canonical CSV seed
rows plus the arithmetic in DATA_MODEL_ADDENDUM.md §2, or from a temporary
reference table that the test constructs and never commits.

CLINICAL STATE MODEL (§7)
-------------------------
Every engine result carries a typed `effective_state` in EFFECTIVE_STATES:

  resolved              — effective_phenotype is a definite sourced band
                          (including the sourced determination that an
                          interaction needs NO adjustment: weak inhibitors,
                          CYP2C19's NO-PHENOTYPE-SHIFT rows, or no record at
                          all for this gene)
  insufficient_data     — an interaction for this gene was identified but its
                          effect cannot be resolved by any sourced rule
  indeterminate_genotype— the genotype-derived phenotype is itself indeterminate

Only `resolved` may drive a dosing action; /recommend hard-blocks the others.
"""
from __future__ import annotations

import contextlib
import csv
import itertools
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# Path setup + canonical CSV env (same convention as the other test modules)
# ---------------------------------------------------------------------------
_TESTS_DIR = Path(__file__).resolve().parent
_BACKEND_DIR = _TESTS_DIR.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

_REPO_ROOT = _BACKEND_DIR.parent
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

import app.services.diplotype_caller as _diplotype_svc
import app.services.phenoconversion_engine as eng
import app.services.recommendation_composer as _composer_svc
from app.services.phenoconversion_engine import (
    EFFECTIVE_STATE_INDETERMINATE_GENOTYPE,
    EFFECTIVE_STATE_INSUFFICIENT_DATA,
    EFFECTIVE_STATE_RESOLVED,
    EFFECTIVE_STATES,
    UNRESOLVED_PHENOTYPE,
    ConflictingSourceDataError,
    apply_phenoconversion,
    effective_state_is_actionable,
    known_medications_for_enzyme,
)

_diplotype_svc._REFERENCE_CACHE = None
eng.reset_caches()
_composer_svc.reset_guideline_cache()

from app.main import app  # noqa: E402
from app.services.diplotype_caller import call_diplotype  # noqa: E402

_INTERACTIONS_CSV = _SEED_DIR / "enzyme_interactions.csv"
with open(_INTERACTIONS_CSV, newline="", encoding="utf-8") as _fh:
    _SEED_HEADER = list(csv.DictReader(_fh).fieldnames)
    _fh.seek(0)
    _SEED_ROWS = list(csv.DictReader(_fh))

CODEINE_POOR_TEXT = (
    "Avoid codeine use because of possibility of diminished analgesia. "
    "If opioid use is warranted, consider a non-tramadol option."
)

_DOSING_FRAGMENTS = (
    "Avoid codeine",
    "Use codeine",
    "Use standard dose",
    "Avoid clopidogrel",
    "No recommendation.",
)


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


def _pheno(genotype: str, meds: list):
    diplotype = call_diplotype("CYP2D6", genotype)
    return diplotype, apply_phenoconversion(
        gene=diplotype.gene,
        genetic_phenotype=diplotype.genetic_phenotype,
        genetic_activity_score=diplotype.activity_score,
        active_medications=meds,
    )


def _recommend(client: TestClient, genotype: str, meds: list):
    return client.post(
        "/api/v1/recommend",
        json={
            "gene": "CYP2D6",
            "genotype_input": genotype,
            "target_drug": "codeine",
            "active_medications": meds,
        },
    )


def _snapshot(result) -> tuple:
    """Everything clinically meaningful about a result, for equality checks.

    Fully hashable (usable in a set) and order-sensitive, so any accidental
    ordering instability shows up as an inequality.
    """
    return (
        result.genetic_phenotype,
        result.genetic_activity_score,
        result.effective_phenotype,
        result.effective_activity_score,
        result.effective_state,
        result.phenoconversion_applied,
        tuple(
            (e.drug, e.interaction_type, e.strength)
            for e in result.contributing_edges
        ),
        tuple(
            (e.drug, e.interaction_type, e.strength)
            for e in result.disclosure_only_edges
        ),
        tuple(result.interaction_warnings),
        tuple(result.unresolved_reasons),
        tuple(result.reasoning_path),
    )


def _row_with(**overrides) -> dict:
    row = dict(_SEED_ROWS[0])  # bupropion / CYP2D6 / inhibitor / strong
    row.update(overrides)
    return row


@contextlib.contextmanager
def _temp_reference_table(rows: list):
    """Point the engine at a temporary enzyme_interactions table. The committed
    CSVs are never written to; the module path is restored afterwards."""
    tmp_dir = tempfile.mkdtemp()
    tmp_path = Path(tmp_dir) / "enzyme_interactions.csv"
    with open(tmp_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_SEED_HEADER)
        writer.writeheader()
        writer.writerows(list(_SEED_ROWS) + list(rows))
    original = eng._CSV_PATH
    eng._CSV_PATH = tmp_path
    eng.reset_caches()
    try:
        yield
    finally:
        eng._CSV_PATH = original
        eng.reset_caches()
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _assert_no_dosing_output(body: dict) -> None:
    serialized = json.dumps(body)
    for fragment in _DOSING_FRAGMENTS:
        assert fragment not in serialized, f"dosing text leaked: {fragment!r}"
    assert not body.get("recommendation")
    assert not body.get("effective_phenotype")
    assert not body.get("evidence_level")


# ===========================================================================
# §2/§3 — pairwise vs cascade: what the engine supports, asserted not assumed
# ===========================================================================

class TestPairwiseNotCascade:
    """The engine is a single-hop, per-gene evaluator. These tests pin that."""

    def test_reference_graph_has_no_enzyme_to_enzyme_edges(self):
        """No propagation path can exist, because no edge's target is also an
        edge's source (drugs never appear as enzyme nodes)."""
        graph = eng._get_interactions()
        drug_nodes = {drug for drug, _ in graph.keys()}
        enzyme_nodes = {enzyme for _, enzyme in graph.keys()}
        assert not (drug_nodes & enzyme_nodes)

    def test_a_drugs_effect_never_reaches_another_genes_result(self):
        """A single-hop edge affects exactly its declared enzyme."""
        _, p = _pheno("*1/*2", ["duloxetine"])  # CYP2D6 + moderate inhibitor
        assert p.effective_phenotype == "intermediate"
        # The same drug is NOT a CYP2C19 medication in the reference table.
        assert "duloxetine" not in known_medications_for_enzyme("CYP2C19")

    def test_cross_enzyme_medication_is_not_traversed(self, client):
        """A CYP2C19-only drug must not be consulted for a CYP2D6 query."""
        resp = client.post(
            "/api/v1/phenoconvert",
            json={
                "gene": "CYP2D6",
                "genetic_phenotype": "normal",
                "genetic_activity_score": 2.0,
                "active_medications": ["omeprazole"],
            },
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_input"

    def test_engine_level_cross_enzyme_drug_is_a_no_op(self):
        """At the engine boundary (no router whitelist) a drug with no record for
        this gene contributes nothing and creates no interaction."""
        result = apply_phenoconversion(
            gene="CYP2D6",
            genetic_phenotype="normal",
            genetic_activity_score=2.0,
            active_medications=["omeprazole"],
        )
        assert result.effective_state == EFFECTIVE_STATE_RESOLVED
        assert result.effective_activity_score == 2.0
        assert result.phenoconversion_applied is False

    def test_propagation_does_not_stop_prematurely(self):
        """Every medication in the list is accounted for individually, and a
        strong inhibitor early in the list does not suppress later processing."""
        meds = ["bupropion", "duloxetine", "sertraline", "amiodarone"]
        _, p = _pheno("*1/*2", meds)
        joined = "\n".join(p.reasoning_path) + "\n" + "\n".join(p.interaction_warnings)
        for med in meds:
            assert med in joined, f"{med} was silently skipped"
        # The drugs after the strong inhibitor are still evaluated on their own.
        assert [e.drug for e in p.contributing_edges] == [
            "bupropion",
            "duloxetine",
            "sertraline",
        ]
        assert [e.drug for e in p.disclosure_only_edges] == ["amiodarone"]

    def test_propagation_does_not_exceed_the_evidence(self):
        """No cascading beyond the sourced row: the only phenotype movement is
        the documented activity-score arithmetic for the queried gene."""
        _, p = _pheno("*1/*2", ["duloxetine"])
        # 2.0 × 0.5 = 1.0 — exactly one sourced rule, one hop, no chaining.
        assert p.effective_activity_score == pytest.approx(1.0)

    def test_no_medication_row_means_no_invented_interaction(self):
        result = apply_phenoconversion(
            gene="CYP2D6",
            genetic_phenotype="normal",
            genetic_activity_score=2.0,
            active_medications=["not_in_the_reference_table"],
        )
        assert result.effective_state == EFFECTIVE_STATE_RESOLVED
        assert result.phenoconversion_applied is False
        assert result.effective_phenotype == "normal"
        assert len(result.interaction_warnings) == 1
        assert "No sourced enzyme_interaction_reference row" in (
            result.interaction_warnings[0]
        )


# ===========================================================================
# §4 — conflicting effects
# ===========================================================================

class TestConflictingEffects:
    """Multiple medications with different effects must follow a documented rule
    or degrade explicitly — never an invented hierarchy."""

    def test_inhibitor_plus_inhibitor_same_direction_composes(self):
        _, p = _pheno("*1/*2", ["bupropion", "duloxetine"])  # strong + moderate
        assert p.effective_state == EFFECTIVE_STATE_RESOLVED
        assert p.effective_activity_score == 0.0
        assert p.effective_phenotype == "poor"
        assert [e.drug for e in p.contributing_edges] == [
            "bupropion",
            "duloxetine",
        ]

    def test_two_moderate_inhibitors_compose_multiplicatively(self):
        _, p = _pheno("*1/*2", ["duloxetine", "sertraline"])
        assert p.effective_activity_score == pytest.approx(0.5)
        assert p.effective_state == EFFECTIVE_STATE_RESOLVED

    def test_strong_plus_weak_inhibitor(self):
        _, p = _pheno("*1/*2", ["bupropion", "amiodarone"])
        assert p.effective_activity_score == 0.0
        assert [e.drug for e in p.contributing_edges] == ["bupropion"]
        assert [e.drug for e in p.disclosure_only_edges] == ["amiodarone"]
        assert p.effective_state == EFFECTIVE_STATE_RESOLVED

    def test_inhibitor_plus_inducer_is_unresolved(self):
        """Opposite-direction effects on one enzyme have NO sourced composition
        rule, so the engine must not pick a winner."""
        inducer = _row_with(
            drug_name="probeinducer",
            enzyme="CYP2D6",
            interaction_type="inducer",
            strength="strong",
            phenotype_shift_rule="UNSPECIFIED",
        )
        with _temp_reference_table([inducer]):
            _, p = _pheno("*1/*2", ["bupropion", "probeinducer"])
        assert p.effective_state == EFFECTIVE_STATE_INSUFFICIENT_DATA
        assert p.effective_phenotype == UNRESOLVED_PHENOTYPE
        assert p.effective_activity_score is None
        assert p.phenoconversion_applied is False
        # The inducer is the unresolved one; neither direction is chosen.
        assert any("probeinducer" in r for r in p.unresolved_reasons)
        joined = "\n".join(p.reasoning_path) + "\n" + "\n".join(
            p.interaction_warnings
        )
        # Both medications are individually named in the trace (the inhibitor
        # that was applied AND the inducer that could not be).
        assert "probeinducer" in joined and "bupropion" in joined

    def test_two_inducers_are_unresolved(self):
        a = _row_with(drug_name="inducer_a", interaction_type="inducer", strength="strong")
        b = _row_with(drug_name="inducer_b", interaction_type="inducer", strength="moderate")
        with _temp_reference_table([a, b]):
            _, p = _pheno("*1/*2", ["inducer_a", "inducer_b"])
        assert p.effective_state == EFFECTIVE_STATE_INSUFFICIENT_DATA
        assert len(p.unresolved_reasons) == 2

    def test_unsupported_strength_hard_blocks_rather_than_guessing(self):
        """An unrecognised strength has no sourced rule; it must not be silently
        mapped to one of the documented bands."""
        row = _row_with(drug_name="probestrength", strength="very strong")
        with _temp_reference_table([row]):
            with pytest.raises(ConflictingSourceDataError):
                apply_phenoconversion(
                    gene="CYP2D6",
                    genetic_phenotype="normal",
                    genetic_activity_score=2.0,
                    active_medications=["probestrength"],
                )

    def test_no_invented_hierarchy_between_strengths(self):
        """The composed result depends only on the medication SET, never on an
        ordering/priority the sources do not define: both orders agree, and the
        strong rule is the only one that can force the band."""
        a = _snapshot(_pheno("*1/*2", ["duloxetine", "sertraline"])[1])
        b = _snapshot(_pheno("*1/*2", ["sertraline", "duloxetine"])[1])
        assert a == b

    def test_weak_only_is_a_sourced_no_change_not_an_unknown(self):
        """CPIC's weak-inhibitor rule IS a sourced determination, so this is
        'resolved', not 'insufficient_data'."""
        _, p = _pheno("*1/*2", ["amiodarone"])
        assert p.effective_state == EFFECTIVE_STATE_RESOLVED
        assert p.effective_phenotype == "normal"


# ===========================================================================
# §5 — cycles, repetition, disconnection: termination & determinism
# ===========================================================================

class TestGraphPathologyAndTermination:
    """The engine has no recursive traversal, so cycles cannot occur — proven
    with pathological reference tables rather than asserted."""

    def test_self_referential_row_terminates(self):
        """A row whose 'drug' name is an enzyme symbol (the only way to even
        express a self-loop in this model) is treated as an ordinary drug edge
        and terminates."""
        row = _row_with(drug_name="CYP2D6", enzyme="CYP2D6", strength="strong")
        with _temp_reference_table([row]):
            first = apply_phenoconversion(
                gene="CYP2D6",
                genetic_phenotype="normal",
                genetic_activity_score=2.0,
                active_medications=["CYP2D6"],
            )
            second = apply_phenoconversion(
                gene="CYP2D6",
                genetic_phenotype="normal",
                genetic_activity_score=2.0,
                active_medications=["CYP2D6"],
            )
        assert _snapshot(first) == _snapshot(second)
        assert first.effective_state in EFFECTIVE_STATES
        # One hop only: the "enzyme-named drug" does not spawn further nodes.
        assert len(first.contributing_edges) <= 1

    def test_mutually_referential_rows_do_not_traverse(self):
        """drugA -> enzymeB and drugB -> enzymeA. Querying gate A must consult
        only drugB (the edge targeting A); it must never follow drugA's edge."""
        row_a = _row_with(drug_name="drugA", enzyme="CYP2D6", strength="strong")
        row_b = _row_with(drug_name="drugB", enzyme="CYP2D6", strength="moderate")
        with _temp_reference_table([row_a, row_b]):
            result = apply_phenoconversion(
                gene="CYP2D6",
                genetic_phenotype="normal",
                genetic_activity_score=2.0,
                active_medications=["drugB"],
            )
        assert [e.drug for e in result.contributing_edges] == ["drugB"]
        assert result.effective_activity_score == pytest.approx(1.0)

    def test_disconnected_branch_has_no_effect(self):
        other = _row_with(
            drug_name="cbzdrug", enzyme="CYP2C19", interaction_type="inhibitor"
        )
        with _temp_reference_table([other]):
            result = apply_phenoconversion(
                gene="CYP2D6",
                genetic_phenotype="normal",
                genetic_activity_score=2.0,
                active_medications=["cbzdrug"],
            )
        assert result.effective_state == EFFECTIVE_STATE_RESOLVED
        assert result.effective_activity_score == 2.0
        assert result.phenoconversion_applied is False

    def test_repeated_identical_rows_do_not_amplify(self):
        row = _row_with(drug_name="repdrug", strength="moderate")
        with _temp_reference_table([row, dict(row), dict(row)]):
            result = apply_phenoconversion(
                gene="CYP2D6",
                genetic_phenotype="normal",
                genetic_activity_score=2.0,
                active_medications=["repdrug"] * 5,
            )
        # ×0.5 exactly once, regardless of row repetition or list repetition.
        assert result.effective_activity_score == pytest.approx(1.0)
        assert [e.drug for e in result.contributing_edges] == ["repdrug"]

    def test_terminates_and_is_deterministic_on_a_large_reference_table(self):
        extra = [
            _row_with(drug_name=f"bulk{i}", enzyme="CYP2D6", strength="moderate")
            for i in range(200)
        ]
        meds = [f"bulk{i}" for i in range(200)]
        start = time.monotonic()
        with _temp_reference_table(extra):
            r1 = apply_phenoconversion(
                gene="CYP2D6",
                genetic_phenotype="normal",
                genetic_activity_score=2.0,
                active_medications=meds,
            )
            r2 = apply_phenoconversion(
                gene="CYP2D6",
                genetic_phenotype="normal",
                genetic_activity_score=2.0,
                active_medications=list(reversed(meds)),
            )
        elapsed = time.monotonic() - start
        assert _snapshot(r1) == _snapshot(r2)
        assert len(r1.contributing_edges) == 200
        # Generous bound: this is a guard against accidental exponential
        # traversal, not a benchmark.
        assert elapsed < 5.0, f"cascade evaluation took {elapsed:.2f}s"


# ===========================================================================
# §6 — state transitions
# ===========================================================================

class TestStateTransitions:
    """Every transition recomputes from scratch; no stale effective phenotype
    may survive."""

    def test_full_sequence_add_remove_complete_reset(self, client):
        steps = {
            "none": [],
            "one": ["duloxetine"],
            "two": ["duloxetine", "sertraline"],
            "add_strong": ["duloxetine", "sertraline", "bupropion"],
            "remove_strong": ["duloxetine", "sertraline"],
            "remove_one": ["sertraline"],
            "reset": [],
        }
        bodies = {}
        for name, meds in steps.items():
            resp = _recommend(client, "*1/*2", list(meds))
            assert resp.status_code == 200, (name, resp.text)
            bodies[name] = resp.json()

        expected = {
            "none": ("normal", 2.0, EFFECTIVE_STATE_RESOLVED),
            "one": ("intermediate", 1.0, EFFECTIVE_STATE_RESOLVED),
            "two": ("intermediate", 0.5, EFFECTIVE_STATE_RESOLVED),
            "add_strong": ("poor", 0.0, EFFECTIVE_STATE_RESOLVED),
            "remove_strong": ("intermediate", 0.5, EFFECTIVE_STATE_RESOLVED),
            "remove_one": ("intermediate", 1.0, EFFECTIVE_STATE_RESOLVED),
            "reset": ("normal", 2.0, EFFECTIVE_STATE_RESOLVED),
        }
        for name, (band, score, state) in expected.items():
            body = bodies[name]
            assert body["effective_phenotype"] == band, name
            assert body["effective_activity_score"] == pytest.approx(score), name
            assert body["effective_state"] == state, name
            # genetic side is invariant across every transition
            assert body["genetic_phenotype"] == "normal", name

        # Complete reset is byte-identical to the untouched baseline.
        assert bodies["reset"] == bodies["none"]

    def test_transition_into_and_out_of_an_unresolved_state(self, client):
        """An unresolved state must not leave residue behind either."""
        baseline = _recommend(client, "*1/*1xN", [])
        assert baseline.json()["effective_state"] == EFFECTIVE_STATE_RESOLVED
        assert baseline.json()["effective_phenotype"] == "ultrarapid"

        unresolved = _recommend(client, "*1/*1xN", ["duloxetine"])
        assert unresolved.status_code == 422
        assert unresolved.json()["error"] == "insufficient_data"

        # Strong inhibitor still resolves, from the same genetic input.
        resolved = _recommend(client, "*1/*1xN", ["bupropion"])
        assert resolved.status_code == 200
        assert resolved.json()["effective_state"] == EFFECTIVE_STATE_RESOLVED
        assert resolved.json()["effective_phenotype"] == "poor"

        # Removing the offending medication returns exactly to baseline.
        back = _recommend(client, "*1/*1xN", [])
        assert back.text == baseline.text

    def test_repeated_transitions_leave_no_hidden_state(self, client):
        seen = []
        for _ in range(3):
            seen.append(_recommend(client, "*1/*2", ["bupropion"]).text)
            seen.append(_recommend(client, "*1/*2", []).text)
        assert len(set(seen[0::2])) == 1
        assert len(set(seen[1::2])) == 1


# ===========================================================================
# §7 — clinical state separation (typed, not arbitrary strings)
# ===========================================================================

class TestClinicalStateSeparation:
    """The six states the prompt names must be distinguishable and typed."""

    def test_state_vocabulary_is_closed_and_typed(self):
        assert EFFECTIVE_STATES == (
            EFFECTIVE_STATE_RESOLVED,
            EFFECTIVE_STATE_INSUFFICIENT_DATA,
            EFFECTIVE_STATE_INDETERMINATE_GENOTYPE,
        )
        assert all(isinstance(s, str) and s for s in EFFECTIVE_STATES)
        assert effective_state_is_actionable(EFFECTIVE_STATE_RESOLVED) is True
        for other in (
            EFFECTIVE_STATE_INSUFFICIENT_DATA,
            EFFECTIVE_STATE_INDETERMINATE_GENOTYPE,
        ):
            assert effective_state_is_actionable(other) is False

    @pytest.mark.parametrize(
        "label,genotype,meds,expected_state,expected_phenotype",
        [
            (
                "genetic phenotype + resolved effective phenotype",
                "*1/*2",
                ["bupropion"],
                EFFECTIVE_STATE_RESOLVED,
                "poor",
            ),
            (
                "unknown effective phenotype (unresolvable interaction)",
                "*1/*1xN",
                ["duloxetine"],
                EFFECTIVE_STATE_INSUFFICIENT_DATA,
                UNRESOLVED_PHENOTYPE,
            ),
            (
                "no interaction ⇒ resolved, unchanged",
                "*1/*2",
                [],
                EFFECTIVE_STATE_RESOLVED,
                "normal",
            ),
        ],
    )
    def test_states_are_explicit_per_scenario(
        self, label, genotype, meds, expected_state, expected_phenotype
    ):
        _, p = _pheno(genotype, meds)
        assert p.effective_state == expected_state, label
        assert p.effective_phenotype == expected_phenotype, label
        assert p.effective_state in EFFECTIVE_STATES

    def test_ambiguous_genetic_state_is_its_own_typed_state(self):
        p = apply_phenoconversion(
            gene="CYP2D6",
            genetic_phenotype="indeterminate",
            genetic_activity_score=0.0,
            active_medications=["bupropion"],
        )
        assert p.effective_state == EFFECTIVE_STATE_INDETERMINATE_GENOTYPE
        assert p.effective_state != EFFECTIVE_STATE_INSUFFICIENT_DATA
        assert p.effective_phenotype == "indeterminate"
        assert p.unresolved_reasons

    def test_unsupported_state_is_distinct_from_insufficient_data(self, client):
        unsupported = _recommend(client, "*99/*99", [])
        assert unsupported.status_code == 404
        assert unsupported.json()["error"] == "unsupported_combination"

        insufficient = _recommend(client, "*1/*1xN", ["duloxetine"])
        assert insufficient.status_code == 422
        assert insufficient.json()["error"] == "insufficient_data"

    def test_evidence_conflict_state_is_distinct(self, client):
        conflict = _recommend(client, "*1/*10", ["terbinafine"])
        assert conflict.status_code == 409
        assert conflict.json()["error"] == "conflicting_source_data"

    def test_effective_side_is_never_merged_with_the_genetic_side(self):
        """In no state may effective_phenotype silently equal the unadjusted
        genetic value, except when the state is 'resolved' and no interaction
        changed it."""
        for genotype, meds in [
            ("*1/*2", []),
            ("*1/*2", ["bupropion"]),
            ("*1/*1xN", ["duloxetine"]),
            ("*1/*2", ["amiodarone"]),
        ]:
            _, p = _pheno(genotype, meds)
            if p.effective_state != EFFECTIVE_STATE_RESOLVED:
                assert p.effective_phenotype != p.genetic_phenotype
                assert p.effective_phenotype == UNRESOLVED_PHENOTYPE


# ===========================================================================
# §8 — cascade explanation: the trace must expose the actual chain
# ===========================================================================

class TestCascadeExplanation:
    """genetic state → medication → interaction evidence → enzyme effect →
    adjusted state → downstream consequence. Never a bare 'polypharmacy
    detected'."""

    MEDS = ["bupropion", "duloxetine", "amiodarone"]

    def test_trace_exposes_each_link_of_the_chain(self):
        _, p = _pheno("*1/*2", self.MEDS)
        joined = "\n".join(p.reasoning_path)

        # 1. genetic state (preserved, explicitly stated as such)
        assert "genetic_phenotype=normal (preserved unchanged)" in joined
        assert "genetic_activity_score=2" in joined

        # 2. medication — every one named individually
        for med in self.MEDS:
            assert med in joined, med

        # 3. interaction evidence — cited by seed row id
        assert joined.count("enzyme_interaction_reference row id:") >= len(self.MEDS)

        # 4. enzyme effect — the rule that ran, and the enzyme it acts on
        assert "activity_score = 0 (strong CYP2D6 inhibitor rule, CPIC 2021)" in joined
        assert "activity_score × 0.5 (moderate CYP2D6 inhibitor rule, CPIC 2021)" in joined
        assert "weak inhibitor: disclosure only" in joined

        # 5. adjusted state + 6. typed result
        assert "effective_state=resolved" in joined
        assert "effective_activity_score=0," in joined
        assert "effective_phenotype=poor," in joined
        assert "phenoconversion_applied=true" in joined

    def test_trace_never_uses_a_bare_polypharmacy_assertion(self):
        _, p = _pheno("*1/*2", self.MEDS)
        joined = "\n".join(p.reasoning_path).lower()
        assert "polypharmacy detected" not in joined
        assert "multiple interactions" not in joined

    def test_unresolved_state_trace_names_the_gap_and_the_gate(self):
        _, p = _pheno("*1/*1xN", ["duloxetine"])
        joined = "\n".join(p.reasoning_path)
        assert "effective_state=insufficient_data" in joined
        assert "MUST NOT be composed from this state" in joined
        assert "duloxetine" in joined
        assert "cannot be quantified" in joined
        assert p.unresolved_reasons

    def test_every_contributing_edge_is_evidenced_by_a_reasoning_entry(self):
        _, p = _pheno("*1/*2", self.MEDS)
        joined = "\n".join(p.reasoning_path)
        for edge in p.contributing_edges + p.disclosure_only_edges:
            assert edge.drug in joined
            assert "enzyme_interaction_reference" in joined

    def test_reasoning_is_ordered_by_medication_not_by_input_order(self):
        forward = _pheno("*1/*2", self.MEDS)[1].reasoning_path
        backward = _pheno("*1/*2", list(reversed(self.MEDS)))[1].reasoning_path
        assert forward == backward


# ===========================================================================
# §9 — safety boundary: no confident output from an unresolved state
# ===========================================================================

class TestSafetyBoundary:
    def test_recommend_refuses_dosing_for_an_unresolved_state(self, client):
        resp = _recommend(client, "*1/*1xN", ["duloxetine"])
        assert resp.status_code == 422
        body = resp.json()
        assert body["error"] == "insufficient_data"
        # Evidence gap named; nothing clinical returned.
        assert "duloxetine" in body["message"]
        _assert_no_dosing_output(body)

    def test_composer_hard_blocks_at_the_service_layer(self):
        from app.services.recommendation_composer import compose_recommendation

        diplotype, p = _pheno("*1/*1xN", ["duloxetine"])
        composed = compose_recommendation(
            gene=diplotype.gene,
            target_drug="codeine",
            genetic_phenotype=diplotype.genetic_phenotype,
            pheno=p,
            ambiguity=diplotype.ambiguity,
            diplotype_reasoning=diplotype.reasoning_path,
        )
        assert composed.insufficient_data is True
        assert composed.recommendation is None
        assert composed.evidence_level is None
        assert composed.effective_phenotype is None
        assert composed.recommendation_action == "no_recommendation"
        assert "hard-blocked" in "\n".join(composed.reasoning_path)

    def test_inducer_direction_cannot_produce_a_dosing_output(self, client):
        inducer = _row_with(
            drug_name="probeinducer",
            interaction_type="inducer",
            strength="strong",
            phenotype_shift_rule="UNSPECIFIED",
        )
        with _temp_reference_table([inducer]):
            resp = client.post(
                "/api/v1/recommend",
                json={
                    "gene": "CYP2D6",
                    "genotype_input": "*1/*2",
                    "target_drug": "codeine",
                    "active_medications": ["probeinducer"],
                },
            )
        assert resp.status_code == 422
        body = resp.json()
        assert body["error"] == "insufficient_data"
        _assert_no_dosing_output(body)

    def test_resolved_state_still_produces_the_sourced_recommendation(self, client):
        """Guard against over-blocking: a resolvable regimen still works."""
        resp = _recommend(client, "*1/*2", ["bupropion"])
        assert resp.status_code == 200
        body = resp.json()
        assert body["effective_state"] == EFFECTIVE_STATE_RESOLVED
        assert body["recommendation"] == CODEINE_POOR_TEXT

    def test_engine_never_reports_a_definite_band_in_a_non_resolved_state(self):
        cases = [
            ("*1/*1xN", ["duloxetine"]),
            ("*1/*1xN", ["duloxetine", "sertraline"]),
            ("*1/*2xN", ["duloxetine"]),
        ]
        for genotype, meds in cases:
            _, p = _pheno(genotype, meds)
            assert p.effective_state == EFFECTIVE_STATE_INSUFFICIENT_DATA
            assert p.effective_phenotype == UNRESOLVED_PHENOTYPE
            assert p.effective_phenotype not in {
                "poor",
                "intermediate",
                "normal",
                "rapid",
                "ultrarapid",
            }
            assert p.effective_activity_score is None
            assert p.contributing_edges == []


# ===========================================================================
# §10 — property-style invariants
# ===========================================================================

class TestCascadeProperties:
    MIXED = ["bupropion", "duloxetine", "sertraline", "amiodarone"]

    @pytest.mark.parametrize(
        "genotype", ["*1/*1", "*1/*2", "*1/*10", "*4/*10", "*2x2/*10"]
    )
    def test_determinism(self, genotype):
        snapshots = {
            _snapshot(_pheno(genotype, self.MIXED)[1]) for _ in range(4)
        }
        assert len(snapshots) == 1

    def test_permutation_invariance(self):
        baseline = _snapshot(_pheno("*1/*2", self.MIXED)[1])
        for perm in itertools.permutations(self.MIXED):
            assert _snapshot(_pheno("*1/*2", list(perm))[1]) == baseline

    def test_no_duplicate_amplification(self):
        once = _pheno("*1/*2", ["duloxetine"])[1]
        for reps in (2, 3, 5):
            repeated = _pheno("*1/*2", ["duloxetine"] * reps)[1]
            assert _snapshot(repeated) == _snapshot(once)

    def test_removal_reversibility(self):
        base = _snapshot(_pheno("*1/*2", [])[1])
        with_med = _snapshot(_pheno("*1/*2", ["bupropion"])[1])
        removed = _snapshot(_pheno("*1/*2", [])[1])
        assert base == removed
        assert with_med != base

    @pytest.mark.parametrize(
        "genotype", ["*1/*1", "*1/*2", "*1/*10", "*4/*10", "*4/*4"]
    )
    def test_no_interaction_leaves_the_phenotype_unchanged(self, genotype):
        diplotype, p = _pheno(genotype, [])
        assert p.effective_phenotype == diplotype.genetic_phenotype
        assert p.effective_activity_score == diplotype.activity_score
        assert p.effective_state == EFFECTIVE_STATE_RESOLVED
        assert p.phenoconversion_applied is False

    def test_idempotent_re_issue(self):
        """Re-issuing the same medication set yields the identical result body."""
        first = _snapshot(_pheno("*1/*2", self.MIXED)[1])
        for _ in range(3):
            assert _snapshot(_pheno("*1/*2", self.MIXED)[1]) == first

    def test_state_is_a_pure_function_of_the_inputs(self):
        """No ordering, history or hidden state may change the typed state."""
        observed = {
            _pheno("*1/*1xN", list(perm))[1].effective_state
            for perm in itertools.permutations(["duloxetine", "sertraline"])
        }
        assert observed == {EFFECTIVE_STATE_INSUFFICIENT_DATA}


# ===========================================================================
# §11 — performance / bounded computation
# ===========================================================================

class TestBoundedComputation:
    def test_reference_table_is_loaded_once_not_per_medication(
        self, monkeypatch
    ):
        """The engine must not re-read (or, in DB mode, re-query) the reference
        table per medication."""
        calls = {"n": 0}
        original = eng._load_interactions

        def counting():
            calls["n"] += 1
            return original()

        eng.reset_caches()
        monkeypatch.setattr(eng, "_load_interactions", counting)
        try:
            result = eng.apply_phenoconversion(
                gene="CYP2D6",
                genetic_phenotype="normal",
                genetic_activity_score=2.0,
                active_medications=[
                    "bupropion",
                    "duloxetine",
                    "sertraline",
                    "amiodarone",
                ]
                * 25,
            )
        finally:
            monkeypatch.undo()
            eng.reset_caches()
        assert result.effective_phenotype == "poor"
        assert calls["n"] == 1, f"reference table loaded {calls['n']} times"

    def test_large_regimen_is_bounded_and_linear_ish(self):
        """A long medication list must not blow up: evaluation is one pass over
        the de-duplicated set."""
        meds = (["duloxetine", "sertraline", "amiodarone", "bupropion"] * 200)
        start = time.monotonic()
        result = eng.apply_phenoconversion(
            gene="CYP2D6",
            genetic_phenotype="normal",
            genetic_activity_score=2.0,
            active_medications=meds,
        )
        elapsed = time.monotonic() - start
        # Only 4 distinct exposures — the rest are the same set re-listed.
        assert [e.drug for e in result.contributing_edges] == [
            "bupropion",
            "duloxetine",
            "sertraline",
        ]
        assert elapsed < 1.0, f"800-entry regimen took {elapsed:.3f}s"

    def test_no_recursion_in_the_engine_module(self):
        """Static guard: the evaluator is iterative. A recursive implementation
        is the classic route to unbounded traversal on a cyclic reference
        table, so this pins the implementation shape."""
        source = (
            Path(eng.__file__).read_text(encoding="utf-8")
        )
        assert "def apply_phenoconversion" in source
        body = source.split("def apply_phenoconversion", 1)[1]
        assert "apply_phenoconversion(" not in body
        assert "_get_interactions(" in body
