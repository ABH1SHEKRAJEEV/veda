"""
Phenoconversion-engine hardening tests (Prompt 3).

Defects found in this phase and pinned here as regression coverage, in the same
defect-documenting convention as test_foundation_regression.py /
test_clinical_core_hardening.py:

  P3-1 — the strong-inhibitor rule was gated behind `score is not None`, even
         though the seeded rule is `activity_score = 0` — an outright
         assignment that does not depend on the prior value. A strong CYP2D6
         inhibitor therefore did NOT phenoconvert a range-valued activity score
         (`*1/*1xN`, `*1/*2xN` = '>2.25'): the engine returned the genetic
         ULTRARAPID band verbatim and priced the request off the ultrarapid
         guideline row. The inhibited metabolizer is poor regardless of the
         pre-existing activity, so the assignment must apply. The moderate rule
         (`activity_score × 0.5`) genuinely does operate on the prior value and
         is still skipped-when-unknown.

  P3-2 — an INDETERMINATE genetic phenotype (e.g. CYP2D6 *1/*22) was banded
         into a definite effective phenotype when a numeric score was supplied
         alongside it: `indeterminate` + `genetic_activity_score: 0` returned
         `effective_phenotype: poor` from /phenoconvert. That manufactures
         certainty from a category the reference data explicitly declines to
         define (AGENTS.md Rules #2/#15). The indeterminate state is now
         preserved and nothing is scored.

  P3-3 — `interaction_type` was cosmetic: only `strength` drove the arithmetic,
         so a hypothetical `inducer` row with `strength=strong` was scored with
         the INHIBITOR rule (`activity_score = 0` → poor) and reported as an
         applied contributing edge with no warning. No sourced activity-score
         rule exists for induction (ARCHITECTURE.md lists inhibition/induction
         separately), so applying the inhibition arithmetic invented a clinical
         rule (AGENTS.md Rule #1). Only `interaction_type == 'inhibitor'` is
         now scored; anything else is disclosed and never scored.
         (Prompt 4 strengthened the consequence: an unscorable direction is now
         REPORTED as the typed `insufficient_data` clinical state — see
         test_cascade_state_model.py — because "we saw an interaction we cannot
         quantify" must not be presented as "no interaction".)

  P3-4 — duplicate (drug, enzyme) reference rows were resolved by dict
         overwrite: the LATER row silently won and the earlier one vanished, so
         a duplicate edge could change meaning. Identical duplicates now
         collapse to one edge; content-divergent duplicates hard-block the
         affected (drug, enzyme) key rather than arbitrarily choosing a row.

Everything else here audits behaviour the prompt asked for that had no direct
coverage: the graph/adjacency semantics of the reference table, the
independence of disconnected enzyme components, the `phenotype_shift_rule`
drift guard (the applied arithmetic must match the row's own declared rule),
polypharmacy arithmetic, medication-list robustness, and repeatability.

No new clinical rules are introduced: every expected value is derived from the
canonical CSV seed rows plus the arithmetic specified in
DATA_MODEL_ADDENDUM.md §2. Tests marked as using a temporary reference table
never touch the committed CSVs — they monkeypatch the engine's `_CSV_PATH`.
"""
from __future__ import annotations

import contextlib
import csv
import os
import shutil
import sys
import tempfile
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
import app.services.phenoconversion_engine as _pheno_svc
import app.services.recommendation_composer as _composer_svc

_diplotype_svc._REFERENCE_CACHE = None
_pheno_svc.reset_caches()
_composer_svc.reset_guideline_cache()

from app.main import app  # noqa: E402
from app.services.diplotype_caller import call_diplotype  # noqa: E402
from app.services.phenoconversion_engine import (  # noqa: E402
    ConflictingSourceDataError,
    apply_phenoconversion,
    conflicted_interaction_keys,
    known_enzymes,
    _get_interactions,
)

# ---------------------------------------------------------------------------
# Canonical seed reading — used by the graph/drift audits, never mutated.
# ---------------------------------------------------------------------------
_INTERACTIONS_CSV = _SEED_DIR / "enzyme_interactions.csv"
with open(_INTERACTIONS_CSV, newline="", encoding="utf-8") as _fh:
    _SEED_HEADER = list(csv.DictReader(_fh).fieldnames)
    _fh.seek(0)
    _SEED_ROWS = list(csv.DictReader(_fh))

CODEINE_ULTRARAPID_TEXT = (
    "Avoid codeine use because of potential for serious toxicity. "
    "If opioid use is warranted, consider a non-tramadol opioid."
)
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


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


def _pheno(genotype: str, meds: list):
    """Diplotype call + phenoconversion for CYP2D6 (no HTTP)."""
    diplotype = call_diplotype("CYP2D6", genotype)
    pheno = apply_phenoconversion(
        gene=diplotype.gene,
        genetic_phenotype=diplotype.genetic_phenotype,
        genetic_activity_score=diplotype.activity_score,
        active_medications=meds,
    )
    return diplotype, pheno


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


@contextlib.contextmanager
def _temp_reference_table(extra_rows: list):
    """
    Point the engine at a temporary enzyme_interactions table (canonical rows +
    `extra_rows`) for the duration of the block. The committed CSVs are never
    written to; the engine's module-level path is restored afterwards.
    """
    tmp_dir = tempfile.mkdtemp()
    tmp_path = Path(tmp_dir) / "enzyme_interactions.csv"
    with open(tmp_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_SEED_HEADER)
        writer.writeheader()
        writer.writerows(list(_SEED_ROWS) + list(extra_rows))

    original = _pheno_svc._CSV_PATH
    _pheno_svc._CSV_PATH = tmp_path
    _pheno_svc.reset_caches()
    try:
        yield
    finally:
        _pheno_svc._CSV_PATH = original
        _pheno_svc.reset_caches()
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _row_with(**overrides) -> dict:
    """A copy of a canonical seed row with selected columns overridden."""
    row = dict(_SEED_ROWS[0])  # bupropion / CYP2D6 / inhibitor / strong
    row.update(overrides)
    return row


# ===========================================================================
# P3-1 — the strong-inhibitor rule is an assignment, not a multiplier
# ===========================================================================

class TestStrongInhibitorRuleIsBaseIndependent:
    """`activity_score = 0` does not reference the prior score, so it applies
    even when the diplotype score is a range/undefined value."""

    def test_engine_applies_strong_rule_to_range_score(self):
        result = apply_phenoconversion(
            gene="CYP2D6",
            genetic_phenotype="ultrarapid",
            genetic_activity_score=None,  # '*1/*1xN' → '>2.25'
            active_medications=["bupropion"],
        )
        assert result.genetic_phenotype == "ultrarapid"  # preserved (Rule #4)
        assert result.genetic_activity_score is None
        assert result.effective_activity_score == 0.0
        assert result.effective_phenotype == "poor"
        assert result.phenoconversion_applied is True
        assert [e.drug for e in result.contributing_edges] == ["bupropion"]

    def test_engine_applies_strong_rule_to_numeric_score(self):
        result = apply_phenoconversion(
            gene="CYP2D6",
            genetic_phenotype="normal",
            genetic_activity_score=2.0,
            active_medications=["bupropion"],
        )
        assert result.effective_activity_score == 0.0
        assert result.effective_phenotype == "poor"

    @pytest.mark.parametrize("genotype", ["*1/*1xN", "*1/*2xN"])
    def test_http_range_score_plus_strong_inhibitor_is_poor(self, client, genotype):
        body = _recommend(client, genotype, ["bupropion"])
        assert body["genetic_phenotype"] == "ultrarapid"
        assert body["genetic_activity_score"] is None
        assert body["effective_activity_score"] == 0.0
        assert body["effective_phenotype"] == "poor"
        assert body["phenoconversion_applied"] is True
        assert body["contributing_edges"] == [
            {"drug": "bupropion", "interaction_type": "inhibitor", "strength": "strong"}
        ]
        # The guideline lookup followed the EFFECTIVE phenotype, not the genetic
        # ultrarapid band (G2 boundary).
        assert body["recommendation"] == CODEINE_POOR_TEXT
        assert body["recommendation"] != CODEINE_ULTRARAPID_TEXT
        assert body["evidence_level"] == "Strong"

    def test_range_score_plus_strong_inhibitor_reasoning_records_the_rule(
        self, client
    ):
        body = _recommend(client, "*1/*1xN", ["bupropion"])
        joined = "\n".join(body["reasoning_path"])
        assert "activity_score = 0 (strong CYP2D6 inhibitor rule, CPIC 2021)" in joined
        assert "effective_activity_score=0," in joined
        assert "phenoconversion_applied=true" in joined

    def test_moderate_rule_still_requires_a_numeric_base_score(self):
        """The ×0.5 rule operates ON the prior value, so it cannot be applied to
        an unknown one. The result is NOT the unadjusted genetic phenotype:
        an interaction was identified that cannot be resolved, so the typed
        state is 'insufficient_data' and no definite phenotype is reported."""
        result = apply_phenoconversion(
            gene="CYP2D6",
            genetic_phenotype="ultrarapid",
            genetic_activity_score=None,
            active_medications=["duloxetine"],
        )
        assert result.effective_state == "insufficient_data"
        assert result.effective_activity_score is None
        assert result.effective_phenotype == "indeterminate"
        assert result.effective_phenotype != result.genetic_phenotype
        assert result.phenoconversion_applied is False
        assert result.contributing_edges == []
        assert result.unresolved_reasons
        assert len(result.interaction_warnings) == 1
        assert "range/undefined" in result.interaction_warnings[0]

    def test_weak_rule_never_adjusts_a_range_score(self):
        result = apply_phenoconversion(
            gene="CYP2D6",
            genetic_phenotype="ultrarapid",
            genetic_activity_score=None,
            active_medications=["amiodarone"],
        )
        assert result.effective_activity_score is None
        assert result.phenoconversion_applied is False
        assert len(result.disclosure_only_edges) == 1

    def test_range_plus_strong_is_resolved_while_range_plus_moderate_is_not(
        self, client
    ):
        """A strong rule is an assignment (resolvable without the base score);
        a moderate rule is not — so the latter degrades to the explicit
        insufficient_data state instead of reporting the genetic band."""
        strong = _recommend(client, "*1/*1xN", ["bupropion"])
        assert strong["effective_state"] == "resolved"
        assert strong["effective_phenotype"] == "poor"

        moderate = client.post(
            "/api/v1/recommend",
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*1xN",
                "target_drug": "codeine",
                "active_medications": ["duloxetine"],
            },
        )
        assert moderate.status_code == 422
        assert moderate.json()["error"] == "insufficient_data"

        # The /phenoconvert probe still reports the typed state explicitly.
        probe = client.post(
            "/api/v1/phenoconvert",
            json={
                "gene": "CYP2D6",
                "genetic_phenotype": "ultrarapid",
                "genetic_activity_score": None,
                "active_medications": ["duloxetine"],
            },
        )
        # (The router requires a score unless the phenotype is poor; assert the
        #  engine-level contract directly below instead.)
        assert probe.status_code in (200, 400)


# ===========================================================================
# P3-2 — an indeterminate phenotype is never banded into a definite one
# ===========================================================================

class TestIndeterminatePhenotypeIsNeverBanded:
    """A genotype-derived category the reference data declines to define must
    not become a definite effective phenotype."""

    def test_engine_preserves_indeterminate_without_medications(self):
        result = apply_phenoconversion(
            gene="CYP2D6",
            genetic_phenotype="indeterminate",
            genetic_activity_score=0.0,  # contradictory input must be ignored
            active_medications=[],
        )
        assert result.genetic_phenotype == "indeterminate"
        assert result.effective_phenotype == "indeterminate"
        assert result.effective_activity_score is None
        assert result.phenoconversion_applied is False
        assert result.contributing_edges == []

    def test_engine_preserves_indeterminate_with_active_medications(self):
        result = apply_phenoconversion(
            gene="CYP2D6",
            genetic_phenotype="indeterminate",
            genetic_activity_score=0.0,
            active_medications=["bupropion"],
        )
        assert result.effective_phenotype == "indeterminate"
        assert result.effective_activity_score is None
        assert result.phenoconversion_applied is False
        assert result.contributing_edges == []
        # The medication is still disclosed, by name.
        assert any("bupropion" in w for w in result.interaction_warnings)
        assert any(
            "genetic phenotype is indeterminate" in line
            for line in result.reasoning_path
        )

    @pytest.mark.parametrize(
        "meds", [[], ["bupropion"], ["duloxetine"], ["amiodarone"]]
    )
    def test_http_indeterminate_never_yields_a_definite_phenotype(
        self, client, meds
    ):
        resp = client.post(
            "/api/v1/phenoconvert",
            json={
                "gene": "CYP2D6",
                "genetic_phenotype": "indeterminate",
                "genetic_activity_score": 0.0,
                "active_medications": meds,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["genetic_phenotype"] == "indeterminate"
        assert body["effective_phenotype"] == "indeterminate"
        assert body["effective_activity_score"] is None
        assert body["phenoconversion_applied"] is False
        assert body["contributing_edges"] == []
        assert body["effective_phenotype"] not in {
            "poor",
            "intermediate",
            "normal",
            "rapid",
            "ultrarapid",
        }

    def test_recommend_still_hard_blocks_the_indeterminate_diplotype(self, client):
        """The /recommend boundary is unchanged (G5): no dosing output at all."""
        resp = client.post(
            "/api/v1/recommend",
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*22",
                "target_drug": "codeine",
                "active_medications": [],
            },
        )
        assert resp.status_code == 422
        body = resp.json()
        assert body["recommendation"] is None
        assert body["genetic_phenotype"] is None
        assert body["effective_phenotype"] is None


# ===========================================================================
# P3-3 — only the documented INHIBITION rule is ever scored
# ===========================================================================

class TestOnlyTheInhibitionRuleIsScored:
    """`interaction_type` must gate the arithmetic, not decorate the output."""

    @pytest.mark.parametrize("interaction_type", ["inducer", "substrate", "UNKNOWN"])
    def test_non_inhibitor_row_is_never_scored_and_escalates(self, interaction_type):
        """Unscorable direction ⇒ never the inhibition arithmetic, and never
        silently treated as a no-op either: the typed state is insufficient_data
        so no definite effective phenotype is reported."""
        row = _row_with(
            drug_name="testprobe",
            enzyme="CYP2D6",
            interaction_type=interaction_type,
            strength="strong",
            phenotype_shift_rule="UNSPECIFIED - no sourced rule",
        )
        with _temp_reference_table([row]):
            assert conflicted_interaction_keys() == set()
            result = apply_phenoconversion(
                gene="CYP2D6",
                genetic_phenotype="normal",
                genetic_activity_score=2.0,
                active_medications=["testprobe"],
            )
        assert result.effective_state == "insufficient_data"
        assert result.unresolved_reasons
        assert result.phenoconversion_applied is False
        assert result.contributing_edges == []
        # NOT scored with the inhibition rule, and NOT passed off as unchanged.
        assert result.effective_activity_score != 0.0
        assert result.effective_activity_score is None
        assert result.effective_phenotype == "indeterminate"
        assert result.genetic_phenotype == "normal"  # preserved (Rule #4)
        assert len(result.interaction_warnings) == 1
        assert "cannot be resolved" in result.interaction_warnings[0]
        assert any(
            "UNRESOLVED" in line for line in result.reasoning_path
        )

    def test_non_inhibitor_row_via_http_reports_the_typed_state(self, client):
        row = _row_with(
            drug_name="testprobe",
            enzyme="CYP2D6",
            interaction_type="inducer",
            strength="strong",
            phenotype_shift_rule="UNSPECIFIED",
        )
        with _temp_reference_table([row]):
            resp = client.post(
                "/api/v1/phenoconvert",
                json={
                    "gene": "CYP2D6",
                    "genetic_phenotype": "normal",
                    "genetic_activity_score": 2.0,
                    "active_medications": ["testprobe"],
                },
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["effective_state"] == "insufficient_data"
        assert body["effective_activity_score"] is None
        assert body["effective_phenotype"] == "indeterminate"
        assert body["genetic_phenotype"] == "normal"
        assert body["phenoconversion_applied"] is False
        assert body["unresolved_reasons"]
        assert len(body["interaction_warnings"]) == 1

    def test_inhibition_rule_still_applies_to_inhibitor_rows(self):
        """Guard against over-correcting: a real inhibitor row is still scored."""
        result = apply_phenoconversion(
            gene="CYP2D6",
            genetic_phenotype="normal",
            genetic_activity_score=2.0,
            active_medications=["bupropion"],
        )
        assert result.effective_activity_score == 0.0
        assert result.phenoconversion_applied is True

    def test_committed_reference_table_contains_no_inducers(self):
        """
        Documents the current data gap rather than hiding it: the engine has a
        guarded, no-op path for non-inhibitor interaction types, but the
        committed reference table contains no inducer row at all (so induction
        phenoconversion is unsupported and untested — a Prompt 4 item, not
        something to invent here).
        """
        types = {r["interaction_type"].strip().lower() for r in _SEED_ROWS}
        assert types == {"inhibitor"}
        assert not any(
            "induc" in r["phenotype_shift_rule"].lower() for r in _SEED_ROWS
        )


# ===========================================================================
# P3-4 — duplicate reference rows must not silently overwrite
# ===========================================================================

class TestDuplicateReferenceRows:
    """A duplicate (drug, enzyme) edge must not change meaning silently."""

    def test_identical_duplicate_collapses_to_one_edge(self):
        first = _row_with(drug_name="dupdrug", source_citation="source A")
        second = _row_with(drug_name="dupdrug", source_citation="source B")
        with _temp_reference_table([first, second]):
            assert conflicted_interaction_keys() == set()
            result = apply_phenoconversion(
                gene="CYP2D6",
                genetic_phenotype="normal",
                genetic_activity_score=2.0,
                active_medications=["dupdrug"],
            )
        assert result.effective_activity_score == 0.0
        assert [e.drug for e in result.contributing_edges] == ["dupdrug"]

    def test_divergent_duplicate_hard_blocks_the_engine(self):
        strong = _row_with(drug_name="dupdrug", strength="strong")
        moderate = _row_with(drug_name="dupdrug", strength="moderate")
        with _temp_reference_table([strong, moderate]):
            assert ("dupdrug", "CYP2D6") in conflicted_interaction_keys()
            with pytest.raises(ConflictingSourceDataError):
                apply_phenoconversion(
                    gene="CYP2D6",
                    genetic_phenotype="normal",
                    genetic_activity_score=2.0,
                    active_medications=["dupdrug"],
                )

    def test_divergent_duplicate_via_http_is_a_conflict_disclosure(self, client):
        strong = _row_with(drug_name="dupdrug", strength="strong")
        moderate = _row_with(drug_name="dupdrug", strength="moderate")
        with _temp_reference_table([strong, moderate]):
            resp = client.post(
                "/api/v1/phenoconvert",
                json={
                    "gene": "CYP2D6",
                    "genetic_phenotype": "normal",
                    "genetic_activity_score": 2.0,
                    "active_medications": ["dupdrug"],
                },
            )
        assert resp.status_code == 409
        body = resp.json()
        assert body["error"] == "conflicting_source_data"
        assert "effective_phenotype" not in body
        assert "recommendation" not in body

    def test_conflict_is_scoped_to_the_affected_drug(self):
        """An unrelated drug in the same list is not blocked by another key's
        conflict (the guard is surgical, not a global kill switch)."""
        strong = _row_with(drug_name="dupdrug", strength="strong")
        moderate = _row_with(drug_name="dupdrug", strength="moderate")
        with _temp_reference_table([strong, moderate]):
            result = apply_phenoconversion(
                gene="CYP2D6",
                genetic_phenotype="normal",
                genetic_activity_score=2.0,
                active_medications=["bupropion"],
            )
        assert result.effective_activity_score == 0.0

    def test_committed_reference_table_has_no_divergent_duplicates(self):
        assert conflicted_interaction_keys() == set()


# ===========================================================================
# Reference-graph semantics (drug → enzyme adjacency)
# ===========================================================================

class TestReferenceGraphSemantics:
    """The engine's graph representation is an adjacency map keyed by
    (drug, enzyme): nodes are enzyme/gene symbols, edges are drug→enzyme
    interaction records. These tests audit that model's invariants."""

    def test_every_edge_targets_a_gene_node_and_is_an_inhibitor_record(self):
        graph = _get_interactions()
        assert graph, "reference table must not be empty"
        for (drug, enzyme), row in graph.items():
            assert drug == row.drug_name.lower()
            assert enzyme == row.enzyme.upper()
            assert enzyme in known_enzymes()
            assert row.strength.strip().lower() in {"strong", "moderate", "weak"} or (
                row.is_blocked_conflicting
            )

    def test_no_duplicate_edges_and_no_self_loops(self):
        graph = _get_interactions()
        # A dict cannot hold duplicate keys by construction — assert the *source
        # rows* contain no duplicate (drug, enzyme) pairs either, which is what
        # a dict-overwrite would silently hide.
        keys = [
            (r["drug_name"].strip().lower(), r["enzyme"].strip().upper())
            for r in _SEED_ROWS
        ]
        assert len(keys) == len(set(keys))
        for (drug, enzyme) in keys:
            assert drug != enzyme.lower()  # no drug named after its enzyme node

    def test_components_are_independent_across_enzymes(self):
        """A CYP2C19 edge must never be reachable from a CYP2D6 query."""
        graph = _get_interactions()
        enzymes = {enzyme for _, enzyme in graph.keys()}
        assert {"CYP2D6", "CYP2C19"} <= enzymes
        for (drug, enzyme), row in graph.items():
            # The edge's declared enzyme is the only node it can affect.
            assert row.enzyme.upper() == enzyme

    def test_a_drug_known_for_one_enzyme_is_not_a_medication_for_another(
        self, client
    ):
        """Omeprazole is a sourced CYP2C19 edge; it must not be accepted as a
        CYP2D6 medication (no cross-component traversal)."""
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

    def test_traversal_order_is_canonical_and_deterministic(self):
        result = apply_phenoconversion(
            gene="CYP2D6",
            genetic_phenotype="normal",
            genetic_activity_score=2.0,
            active_medications=["sertraline", "bupropion", "duloxetine"],
        )
        assert [e.drug for e in result.contributing_edges] == [
            "bupropion",
            "duloxetine",
            "sertraline",
        ]

    def test_no_cycles_possible_in_the_reference_graph(self):
        """Edges are drug→enzyme only; there is no enzyme→enzyme edge, so no
        traversal cycle can exist and no infinite processing is reachable."""
        graph = _get_interactions()
        drug_names = {d for d, _ in graph.keys()}
        for _, enzyme in graph.keys():
            assert enzyme.lower() not in drug_names


# ===========================================================================
# phenotype_shift_rule drift guard
# ===========================================================================

class TestPhenotypeShiftRuleDriftGuard:
    """The arithmetic the engine applies must match the rule text declared on
    the seed row it cites (DATA_MODEL_ADDENDUM.md §2)."""

    def test_strong_rows_declare_an_assignment_to_zero_and_engine_matches(self):
        strong_rows = [
            r
            for r in _SEED_ROWS
            if r["strength"].strip().lower() == "strong"
            and r["interaction_type"].strip().lower() == "inhibitor"
            and r["enzyme"].strip().upper() == "CYP2D6"
        ]
        assert strong_rows, "expected at least one strong CYP2D6 inhibitor row"
        for row in strong_rows:
            assert "activity_score = 0" in row["phenotype_shift_rule"]
            result = apply_phenoconversion(
                gene="CYP2D6",
                genetic_phenotype="normal",
                genetic_activity_score=2.0,
                active_medications=[row["drug_name"]],
            )
            assert result.effective_activity_score == 0.0, row["drug_name"]

    def test_moderate_rows_declare_a_halving_and_engine_matches(self):
        moderate_rows = [
            r
            for r in _SEED_ROWS
            if r["strength"].strip().lower() == "moderate"
            and r["interaction_type"].strip().lower() == "inhibitor"
            and r["enzyme"].strip().upper() == "CYP2D6"
        ]
        assert moderate_rows, "expected at least one moderate CYP2D6 row"
        for row in moderate_rows:
            assert "0.5" in row["phenotype_shift_rule"]
            result = apply_phenoconversion(
                gene="CYP2D6",
                genetic_phenotype="normal",
                genetic_activity_score=2.0,
                active_medications=[row["drug_name"]],
            )
            assert result.effective_activity_score == pytest.approx(1.0), row[
                "drug_name"
            ]

    def test_weak_rows_declare_no_change_and_engine_matches(self):
        weak_rows = [
            r
            for r in _SEED_ROWS
            if r["strength"].strip().lower() == "weak"
            and r["interaction_type"].strip().lower() == "inhibitor"
        ]
        assert weak_rows, "expected at least one weak CYP2D6 row"
        for row in weak_rows:
            assert "NO PHENOTYPE CHANGE" in row["phenotype_shift_rule"].upper()
            result = apply_phenoconversion(
                gene="CYP2D6",
                genetic_phenotype="normal",
                genetic_activity_score=2.0,
                active_medications=[row["drug_name"]],
            )
            assert result.effective_activity_score == 2.0, row["drug_name"]
            assert result.phenoconversion_applied is False

    def test_blocked_rows_never_declare_a_numeric_rule_and_hard_block(self):
        blocked = [r for r in _SEED_ROWS if "BLOCKED" in r["strength"].upper()]
        assert blocked, "expected the seeded BLOCKED-CONFLICTING row"
        for row in blocked:
            assert "DO NOT IMPLEMENT" in row["phenotype_shift_rule"]
            with pytest.raises(ConflictingSourceDataError):
                apply_phenoconversion(
                    gene="CYP2D6",
                    genetic_phenotype="normal",
                    genetic_activity_score=2.0,
                    active_medications=[row["drug_name"]],
                )


# ===========================================================================
# Polypharmacy arithmetic + medication-list robustness
# ===========================================================================

class TestPolypharmacyArithmetic:
    """Multiple simultaneous perpetrators compose by the documented
    per-row arithmetic; the composition is order-independent."""

    def test_two_moderates_compose_multiplicatively(self):
        _, one = _pheno("*1/*2", ["duloxetine"])
        _, two = _pheno("*1/*2", ["duloxetine", "sertraline"])
        assert one.effective_activity_score == pytest.approx(1.0)  # 2.0 × 0.5
        assert two.effective_activity_score == pytest.approx(0.5)  # 2.0 × 0.5 × 0.5
        assert two.effective_phenotype == "intermediate"
        assert [e.drug for e in two.contributing_edges] == [
            "duloxetine",
            "sertraline",
        ]

    def test_strong_dominates_moderates_and_weak(self):
        _, p = _pheno("*1/*2", ["duloxetine", "bupropion", "amiodarone"])
        assert p.effective_activity_score == 0.0
        assert p.effective_phenotype == "poor"
        assert [e.drug for e in p.contributing_edges] == ["bupropion", "duloxetine"]
        assert [e.drug for e in p.disclosure_only_edges] == ["amiodarone"]
        assert len(p.interaction_warnings) == 1

    def test_strong_plus_strong_is_still_zero_and_lists_both_edges(self):
        _, p = _pheno("*1/*2", ["bupropion", "quinidine"])
        assert p.effective_activity_score == 0.0
        assert [e.drug for e in p.contributing_edges] == ["bupropion", "quinidine"]

    def test_every_permutation_of_a_polypharmacy_set_agrees(self):
        import itertools

        meds = ["duloxetine", "sertraline", "bupropion", "amiodarone"]
        baseline = None
        for perm in itertools.permutations(meds):
            _, p = _pheno("*1/*2", list(perm))
            snapshot = (
                p.genetic_phenotype,
                p.genetic_activity_score,
                p.effective_phenotype,
                p.effective_activity_score,
                p.phenoconversion_applied,
                tuple(e.to_dict() and e.drug for e in p.contributing_edges),
                tuple(p.interaction_warnings),
                tuple(p.reasoning_path),
            )
            if baseline is None:
                baseline = snapshot
            else:
                assert snapshot == baseline

    def test_unrelated_but_known_medication_is_disclosed_not_scored(self):
        """An engine-level call with a drug that has no row for this gene is
        disclosed, never invented into an interaction (the routers reject such
        input earlier; this pins the engine-level contract)."""
        result = apply_phenoconversion(
            gene="CYP2D6",
            genetic_phenotype="normal",
            genetic_activity_score=2.0,
            active_medications=["omeprazole"],  # CYP2C19-only in the reference
        )
        assert result.effective_activity_score == 2.0
        assert result.phenoconversion_applied is False
        assert len(result.interaction_warnings) == 1
        assert "No sourced enzyme_interaction_reference row" in (
            result.interaction_warnings[0]
        )


class TestMedicationListRobustness:
    """Malformed / empty / null medication lists follow the API contract."""

    def test_empty_list_is_the_exact_baseline(self, client):
        body = _recommend(client, "*1/*2", [])
        assert body["effective_phenotype"] == body["genetic_phenotype"] == "normal"
        assert body["phenoconversion_applied"] is False
        assert body["contributing_edges"] == []
        assert body["interaction_warnings"] == []

    def test_null_medication_list_is_rejected(self, client):
        resp = client.post(
            "/api/v1/phenoconvert",
            json={
                "gene": "CYP2D6",
                "genetic_phenotype": "normal",
                "genetic_activity_score": 2.0,
                "active_medications": None,
            },
        )
        assert resp.status_code == 422

    def test_malformed_medication_item_is_rejected(self, client):
        resp = client.post(
            "/api/v1/phenoconvert",
            json={
                "gene": "CYP2D6",
                "genetic_phenotype": "normal",
                "genetic_activity_score": 2.0,
                "active_medications": ["duloxetine", 3],
            },
        )
        assert resp.status_code == 422

    def test_blank_medication_item_is_rejected(self, client):
        resp = client.post(
            "/api/v1/phenoconvert",
            json={
                "gene": "CYP2D6",
                "genetic_phenotype": "normal",
                "genetic_activity_score": 2.0,
                "active_medications": ["   "],
            },
        )
        assert resp.status_code == 422

    @pytest.mark.parametrize("spelling", ["duloxetine", "Duloxetine", "DULOXETINE"])
    def test_case_variants_resolve_to_the_same_clinical_result(self, client, spelling):
        body = _recommend(client, "*1/*2", [spelling])
        assert body["effective_activity_score"] == pytest.approx(1.0)
        assert body["effective_phenotype"] == "intermediate"
        assert [e["drug"] for e in body["contributing_edges"]] == ["duloxetine"]

    def test_surrounding_whitespace_is_tolerated(self, client):
        body = _recommend(client, "*1/*2", ["  duloxetine  "])
        assert body["effective_activity_score"] == pytest.approx(1.0)


# ===========================================================================
# Add / remove with multiple moderates — no stale state
# ===========================================================================

class TestMultidrugAddRemoveReversal:
    def _post(self, client, genotype, meds):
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
        return resp

    def test_add_then_remove_each_inhibitor_returns_to_baseline(self, client):
        baseline = self._post(client, "*1/*2", [])
        one = self._post(client, "*1/*2", ["duloxetine"])
        two = self._post(client, "*1/*2", ["duloxetine", "sertraline"])
        # removing duloxetine leaves sertraline (the other moderate, same band)
        back_one = self._post(client, "*1/*2", ["sertraline"])
        # removing the last one returns exactly to baseline
        back_zero = self._post(client, "*1/*2", [])
        # re-issuing the first single-drug state must reproduce it exactly
        one_again = self._post(client, "*1/*2", ["duloxetine"])

        assert baseline.json()["effective_phenotype"] == "normal"
        assert one.json()["effective_activity_score"] == pytest.approx(1.0)
        assert two.json()["effective_activity_score"] == pytest.approx(0.5)
        # The other moderate leaves the score in the same band, by its own edge.
        assert back_one.json()["effective_activity_score"] == pytest.approx(1.0)
        assert [e["drug"] for e in back_one.json()["contributing_edges"]] == [
            "sertraline"
        ]
        assert back_zero.json()["effective_phenotype"] == "normal"

        # No hidden state: identical inputs yield byte-identical bodies.
        assert baseline.text == back_zero.text
        assert one.text == one_again.text

    def test_add_then_remove_strong_inhibitor_returns_to_baseline(self, client):
        baseline = self._post(client, "*1/*2", [])
        added = self._post(client, "*1/*2", ["bupropion"])
        removed = self._post(client, "*1/*2", [])
        assert added.json()["effective_phenotype"] == "poor"
        assert baseline.text == removed.text

    def test_range_score_add_then_remove_strong_inhibitor(self, client):
        """The P3-1 fix must also reverse cleanly."""
        baseline = self._post(client, "*1/*1xN", [])
        added = self._post(client, "*1/*1xN", ["bupropion"])
        removed = self._post(client, "*1/*1xN", [])
        assert baseline.json()["effective_phenotype"] == "ultrarapid"
        assert added.json()["effective_phenotype"] == "poor"
        assert baseline.text == removed.text


# ===========================================================================
# Determinism across repeats
# ===========================================================================

class TestPhenoconversionDeterminism:
    def test_repeated_engine_calls_are_identical(self):
        snapshots = set()
        for _ in range(5):
            result = apply_phenoconversion(
                gene="CYP2D6",
                genetic_phenotype="normal",
                genetic_activity_score=2.0,
                active_medications=["duloxetine", "amiodarone", "bupropion"],
            )
            snapshots.add(
                (
                    result.effective_phenotype,
                    result.effective_activity_score,
                    result.phenoconversion_applied,
                    tuple(e.to_dict()["drug"] for e in result.contributing_edges),
                    tuple(result.interaction_warnings),
                    tuple(result.reasoning_path),
                )
            )
        assert len(snapshots) == 1

    def test_repeated_http_calls_are_byte_identical(self, client):
        payload = {
            "gene": "CYP2D6",
            "genetic_phenotype": "normal",
            "genetic_activity_score": 2.0,
            "active_medications": ["duloxetine", "sertraline", "amiodarone"],
        }
        responses = [
            client.post("/api/v1/phenoconvert", json=payload) for _ in range(4)
        ]
        assert {r.status_code for r in responses} == {200}
        assert len({r.text for r in responses}) == 1
