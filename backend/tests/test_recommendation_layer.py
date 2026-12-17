"""
Recommendation-engine tests (Prompt 5): evidence, uncertainty and reasoning.

Audit summary this module pins
-----------------------------
* Recommendation selection happens in `recommendation_composer.
  compose_recommendation`, at the guideline lookup keyed by
  `(gene, drug, EFFECTIVE phenotype, indication)` against `cpic_guidelines.csv`.
  The genetic phenotype is never a lookup input (GOLDEN_CASES G2).
* The lookup is an exact 4-tuple match on an in-memory dict — there is no
  "first match" scan, no partial/prefix matching, and no branch defaulting.
* Defects found and fixed in this phase:

  P5-1  A `candidate_set` ambiguity whose candidates did NOT converge on a
        single phenotype was still used to compose a single confident
        recommendation ("present_candidates_for_clinical_review" plus a dosing
        string), because the composer never inspected
        `ambiguity.candidate_phenotypes`. That collapses the candidate set to
        one answer, which DATA_MODEL_ADDENDUM.md §1 forbids. Converging
        candidates still compose; divergent (or unverifiable) candidates now
        preserve uncertainty and return no dosing text (422).

  P5-2  Source citations were parsed into the reference dataclasses and then
        dropped at the API boundary: `GuidelineRow.source_citation` was never
        returned, and `ContributingEdge.to_dict()` omitted `source_citation`.
        The API exposed only row ids and `source_class`. Additive structured
        `evidence_sources` now carries each selected row's citation, its
        `source_class` and its structured fields (including the indication
        branch). `contributing_edges` keeps its exact GOLDEN_CASES shape.

  P5-3  `_load_guidelines` keyed rows by a 4-tuple with plain dict assignment,
        so a duplicate row would silently overwrite an earlier branch (Prompt 5
        §2 "no dictionary overwrite"). Content-divergent duplicates are now
        detected and refused with a 409 conflict disclosure; byte-identical
        duplicates collapse harmlessly.

No clinical rule is invented here: every expected value is read from
`supabase/seed-data/cpic_guidelines.csv` or built as an explicitly synthetic
fixture that never touches the committed CSVs.
"""
from __future__ import annotations

import contextlib
import csv
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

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
import app.services.recommendation_composer as comp
from app.services.diplotype_caller import AmbiguityInfo, DiplotypeResult
from app.services.phenoconversion_engine import apply_phenoconversion
from app.services.recommendation_composer import (
    ConflictingGuidelineDataError,
    canonical_phenotype_band,
    compose_recommendation,
    conflicting_guideline_keys,
    get_pair_guideline_rows,
    indication_required,
)

_diplotype_svc._REFERENCE_CACHE = None
_pheno_svc.reset_caches()
comp.reset_guideline_cache()

from app.main import app  # noqa: E402
from app.routers import recommend as reco  # noqa: E402

_GUIDELINES_CSV = _SEED_DIR / "cpic_guidelines.csv"
with open(_GUIDELINES_CSV, newline="", encoding="utf-8") as _fh:
    _GL_HEADER = list(csv.DictReader(_fh).fieldnames)
    _fh.seek(0)
    _GL_ROWS = list(csv.DictReader(_fh))

# Recommendation text, quoted from the committed seed rows.
CODEINE = {
    "ultrarapid": "Avoid codeine use because of potential for serious toxicity. "
    "If opioid use is warranted, consider a non-tramadol opioid.",
    "normal": "Use codeine label-recommended age- or weight-specific dosing.",
    "intermediate": "Use codeine label-recommended age- or weight-specific dosing. "
    "If no response, and opioid use is warranted, consider a non-tramadol opioid.",
    "poor": "Avoid codeine use because of possibility of diminished analgesia. "
    "If opioid use is warranted, consider a non-tramadol option.",
}
# Verbatim CPIC 2022 Table 2 / Table 3 cells (PMC9287492).
CLOPIDOGREL = {
    "standard": "If considering clopidogrel, use at standard dose (75 mg/day).",
    "intermediate_acs": "Avoid standard dose (75 mg) clopidogrel if possible. "
    "Use prasugrel or ticagrelor at standard dose if no contraindication.",
    "poor_acs": "Avoid clopidogrel if possible. Use prasugrel or ticagrelor at "
    "standard dose if no contraindication.",
    "um_non_acs": "No recommendation.",
    "intermediate_neurovascular": "Consider an alternative P2Y12 inhibitor at "
    "standard dose if clinically indicated and no contraindication. Alternative "
    "P2Y12 inhibitors not impacted by CYP2C19 genetic variants include ticagrelor "
    "and ticlopidine; prasugrel is contraindicated in patients with a history of "
    "stroke or TIA.",
    "poor_neurovascular": "Avoid clopidogrel if possible. Consider an "
    "alternative P2Y12 inhibitor at standard dose if clinically indicated and no "
    "contraindication. Alternative P2Y12 inhibitors not impacted by CYP2C19 "
    "genetic variants include ticagrelor and ticlopidine; prasugrel is "
    "contraindicated in patients with a history of stroke or TIA.",
}

CLINICAL_KEYS = (
    "gene",
    "target_drug",
    "diplotype",
    "genetic_phenotype",
    "genetic_activity_score",
    "effective_phenotype",
    "effective_activity_score",
    "phenoconversion_applied",
    "effective_state",
    "contributing_edges",
    "interaction_warnings",
    "recommendation",
    "evidence_level",
    "recommendation_action",
    "is_ambiguous",
    "ambiguity",
)


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


def _recommend(client: TestClient, **payload):
    base = {
        "gene": "CYP2D6",
        "genotype_input": "*1/*2",
        "target_drug": "codeine",
        "active_medications": [],
    }
    base.update(payload)
    return client.post("/api/v1/recommend", json=base)


@contextlib.contextmanager
def _temp_guideline_table(rows: list):
    """Point the composer at a temporary cpic_guidelines table (committed CSV +
    `rows`). Restores the module path afterwards; CSVs are never written."""
    tmp_dir = tempfile.mkdtemp()
    tmp_path = Path(tmp_dir) / "cpic_guidelines.csv"
    with open(tmp_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_GL_HEADER)
        writer.writeheader()
        writer.writerows(list(_GL_ROWS) + list(rows))
    original = comp._CSV_PATH
    comp._CSV_PATH = tmp_path
    comp.reset_guideline_cache()
    try:
        yield
    finally:
        comp._CSV_PATH = original
        comp.reset_guideline_cache()
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _gl_row(**overrides) -> dict:
    row = dict(_GL_ROWS[3])  # CYP2D6/codeine/poor/analgesia
    row.update(overrides)
    return row


def _ambiguous_diplotype(candidates: list, phenotypes: list, band: str = "normal"):
    """A synthetic (non-committed) candidate_set diplotype result."""
    return DiplotypeResult(
        found=True,
        gene="CYP2D6",
        diplotype="*70/*71",
        genetic_phenotype=band,
        confidence="ambiguous",
        is_ambiguous=True,
        ambiguous_alternatives=list(candidates),
        ambiguity=AmbiguityInfo(
            ambiguity_type="candidate_set",
            candidate_diplotypes=list(candidates),
            candidate_phenotypes=list(phenotypes),
            recommendation_action="present_candidates_for_clinical_review",
        ),
        activity_score=2.0,
        reasoning_path=["synthetic candidate_set fixture (never a clinical rule)"],
    )


def _stub_pheno(phenotype: str = "normal"):
    """Minimal resolved PhenoconversionResult for composer-level tests."""
    from app.services.phenoconversion_engine import PhenoconversionResult

    return PhenoconversionResult(
        gene="CYP2D6",
        genetic_phenotype=phenotype,
        genetic_activity_score=2.0,
        effective_activity_score=2.0,
        effective_phenotype=phenotype,
        phenoconversion_applied=False,
        effective_state="resolved",
    )


# ===========================================================================
# §1 — trace the entire input path
# ===========================================================================

class TestInputPathTrace:
    def test_recommendation_selection_is_the_guideline_lookup(self, client):
        body = _recommend(client).json()
        joined = "\n".join(body["reasoning_path"])
        # genotype → diplotype evidence
        assert "star_allele_reference" in joined
        # medications → phenoconversion
        assert "phenoconversion result:" in joined
        # → effective phenotype → guideline selection
        assert "recommendation selected from effective_phenotype=" in joined
        assert "cpic_guideline row id:" in joined

    def test_trace_order_follows_the_pipeline(self, client):
        body = _recommend(client, active_medications=["bupropion"]).json()
        path = body["reasoning_path"]
        i_diplotype = next(i for i, x in enumerate(path) if "star_allele_reference" in x)
        i_interaction = next(
            i for i, x in enumerate(path) if "enzyme_interaction_reference" in x
        )
        i_summary = next(i for i, x in enumerate(path) if x.startswith("phenoconversion result:"))
        i_guideline = next(i for i, x in enumerate(path) if "cpic_guideline row id" in x)
        assert i_diplotype < i_interaction < i_summary < i_guideline

    def test_lookup_input_is_the_effective_not_the_genetic_phenotype(self, client):
        body = _recommend(client, genotype_input="*1/*2", active_medications=["bupropion"]).json()
        assert body["genetic_phenotype"] == "normal"
        assert body["effective_phenotype"] == "poor"
        assert body["recommendation"] == CODEINE["poor"]
        assert "effective_phenotype='poor'" in "\n".join(body["reasoning_path"])


# ===========================================================================
# §2 — guideline matching
# ===========================================================================

class TestGuidelineMatching:
    def test_every_sourced_branch_is_reachable_and_none_is_lost(self):
        """No silent branch loss: each committed (phenotype, indication) branch
        for a pair resolves to exactly its own row."""
        for gene in ("CYP2D6", "CYP2C19"):
            for row in get_pair_guideline_rows(
                gene, "codeine" if gene == "CYP2D6" else "clopidogrel"
            ):
                key = (
                    row.gene.upper(),
                    row.drug_name.lower(),
                    row.metabolizer_phenotype.lower(),
                    row.indication.lower(),
                )
                assert comp._get_guidelines()[key] is row

    def test_all_branches_count_matches_the_csv(self):
        codeine = get_pair_guideline_rows("CYP2D6", "codeine")
        clopidogrel = get_pair_guideline_rows("CYP2C19", "clopidogrel")
        assert len(codeine) == 5  # 4 bands + the sourced indeterminate row
        # CPIC 2022 Table 2 + Table 3: 5 phenotypes x 3 sourced indications.
        # The 15-row matrix is complete; every cell is its own row.
        assert len(clopidogrel) == 15
        assert len(codeine) + len(clopidogrel) == len(_GL_ROWS)

    def test_pair_rows_are_not_truncated_by_a_first_match(self):
        """The pair query returns ALL rows, not the first hit."""
        rows = get_pair_guideline_rows("CYP2C19", "clopidogrel")
        phenotypes = {r.metabolizer_phenotype for r in rows}
        assert phenotypes == {"ultrarapid", "rapid", "normal", "intermediate", "poor"}
        # Exactly CPIC's three sourced indication families - ACS/PCI, the
        # non-ACS non-PCI cardiovascular group, and the neurovascular group.
        # No non-CPIC "other cardiovascular" branch is carried.
        indications = {r.indication for r in rows}
        assert indications == {
            "ACS/PCI",
            "non-ACS/non-PCI",
            "neurovascular/stroke/TIA",
        }

    @pytest.mark.parametrize(
        "phenotype,expected",
        [
            ("ultrarapid", CODEINE["ultrarapid"]),
            ("normal", CODEINE["normal"]),
            ("intermediate", CODEINE["intermediate"]),
            ("poor", CODEINE["poor"]),
        ],
    )
    def test_phenotype_branch_matching_picks_the_right_row(
        self, phenotype, expected
    ):
        guideline = comp._get_guidelines()[
            ("CYP2D6", "codeine", phenotype, "analgesia")
        ]
        assert guideline.recommendation == expected

    def test_gene_and_drug_matching_is_case_insensitive_but_exact(self, client):
        body = _recommend(client, gene="cyp2d6", target_drug="CODEINE").json()
        assert body["recommendation"] == CODEINE["normal"]
        # A near-miss must not match.
        assert comp._get_guidelines().get(("CYP2D6", "codeinee", "normal", "analgesia")) is None

    def test_evidence_level_comes_from_the_selected_row(self, client):
        body = _recommend(client, genotype_input="*1/*10", active_medications=["duloxetine"]).json()
        assert body["effective_phenotype"] == "intermediate"
        assert body["evidence_level"] == "Moderate"
        row = comp._get_guidelines()[("CYP2D6", "codeine", "intermediate", "analgesia")]
        assert row.evidence_level == "Moderate"

    def test_committed_table_has_no_duplicate_or_conflicting_keys(self):
        keys = [
            (
                r["gene"].strip().upper(),
                r["drug_name"].strip().lower(),
                r["metabolizer_phenotype"].strip().lower(),
                r["indication"].strip().lower(),
            )
            for r in _GL_ROWS
        ]
        assert len(keys) == len(set(keys))
        assert conflicting_guideline_keys() == set()

    def test_identical_duplicate_row_collapses_harmlessly(self):
        duplicate = _gl_row(source_citation="second independent source")
        with _temp_guideline_table([duplicate]):
            assert ("CYP2D6", "codeine", "poor", "analgesia") not in (
                conflicting_guideline_keys()
            )
            guideline = comp._get_guidelines()[("CYP2D6", "codeine", "poor", "analgesia")]
        assert guideline.recommendation == CODEINE["poor"]

    def test_divergent_duplicate_row_is_refused_not_overwritten(self):
        divergent = _gl_row(recommendation="SYNTHETIC CONFLICTING TEXT")
        with _temp_guideline_table([divergent]):
            assert ("CYP2D6", "codeine", "poor", "analgesia") in (
                conflicting_guideline_keys()
            )
            with pytest.raises(ConflictingGuidelineDataError):
                compose_recommendation(
                    gene="CYP2D6",
                    target_drug="codeine",
                    genetic_phenotype="poor",
                    pheno=_stub_pheno("poor"),
                    ambiguity=None,
                    diplotype_reasoning=[],
                )

    def test_divergent_duplicate_row_via_http_is_a_conflict_disclosure(self, client):
        divergent = _gl_row(evidence_level="Strong-ish", recommendation="CONFLICT")
        with _temp_guideline_table([divergent]):
            resp = _recommend(client, genotype_input="*4/*4")
        assert resp.status_code == 409
        body = resp.json()
        assert body["error"] == "conflicting_source_data"
        assert not body.get("recommendation")
        assert not body.get("effective_phenotype")

    def test_conflicting_key_is_scoped_to_that_branch(self, client):
        divergent = _gl_row(recommendation="CONFLICT")
        with _temp_guideline_table([divergent]):
            other = _recommend(client, genotype_input="*1/*1")  # normal branch
        assert other.status_code == 200
        assert other.json()["recommendation"] == CODEINE["normal"]


# ===========================================================================
# §3 — indication handling
# ===========================================================================

class TestIndicationHandling:
    def test_required_pair_truth_table(self):
        assert indication_required("CYP2C19", "clopidogrel") is True
        assert indication_required("CYP2D6", "codeine") is False

    def test_missing_indication_on_required_pair_is_an_explicit_error(self, client):
        resp = _recommend(
            client, gene="CYP2C19", genotype_input="*1/*2", target_drug="clopidogrel"
        )
        assert resp.status_code == 422
        body = resp.json()
        assert body["error"] == "indication_required"
        assert not body.get("recommendation")
        assert not body.get("effective_phenotype")

    @pytest.mark.parametrize("blank", ["", "   ", "\t"])
    def test_blank_indication_is_treated_as_missing(self, client, blank):
        resp = _recommend(
            client,
            gene="CYP2C19",
            genotype_input="*1/*2",
            target_drug="clopidogrel",
            indication=blank,
        )
        assert resp.status_code == 422
        assert resp.json()["error"] == "indication_required"

    def test_unmatched_indication_never_defaults_to_another_branch(self, client):
        resp = _recommend(
            client,
            gene="CYP2C19",
            genotype_input="*1/*2",
            target_drug="clopidogrel",
            indication="not-a-sourced-indication",
        )
        assert resp.status_code == 404
        assert resp.json()["error"] == "unsupported_combination"
        assert resp.json().get("recommendation") is None

    def test_each_sourced_indication_branch_is_selected_exactly(self, client):
        cases = [
            # --- CPIC 2022 Table 2, ACS and/or PCI column ---
            ("*1/*1", "ACS/PCI", CLOPIDOGREL["standard"], "Strong"),
            ("*17/*17", "ACS/PCI", CLOPIDOGREL["standard"], "Strong"),
            ("*1/*17", "ACS/PCI", CLOPIDOGREL["standard"], "Strong"),
            (
                "*1/*2",
                "ACS/PCI",
                CLOPIDOGREL["intermediate_acs"],
                "Strong",
            ),
            ("*2/*2", "ACS/PCI", CLOPIDOGREL["poor_acs"], "Strong"),
            # --- CPIC 2022 Table 2, non-ACS non-PCI cardiovascular column ---
            # CPIC assigns UM/RM/IM there the classification "No
            # recommendation"; only NM and PM carry a branch-specific action.
            ("*17/*17", "non-ACS/non-PCI", "No recommendation.", "No recommendation"),
            ("*1/*17", "non-ACS/non-PCI", "No recommendation.", "No recommendation"),
            ("*1/*1", "non-ACS/non-PCI", CLOPIDOGREL["standard"], "Strong"),
            ("*1/*2", "non-ACS/non-PCI", "No recommendation.", "No recommendation"),
            ("*2/*2", "non-ACS/non-PCI", CLOPIDOGREL["poor_acs"], "Moderate"),
            # --- CPIC 2022 Table 3, neurovascular indications ---
            ("*17/*17", "neurovascular/stroke/TIA", "No recommendation.", "No recommendation"),
            ("*1/*17", "neurovascular/stroke/TIA", "No recommendation.", "No recommendation"),
            ("*1/*1", "neurovascular/stroke/TIA", CLOPIDOGREL["standard"], "Strong"),
            (
                "*1/*2",
                "neurovascular/stroke/TIA",
                CLOPIDOGREL["intermediate_neurovascular"],
                "Moderate",
            ),
            (
                "*2/*2",
                "neurovascular/stroke/TIA",
                CLOPIDOGREL["poor_neurovascular"],
                "Moderate",
            ),
        ]
        assert len(cases) == 15, "the clopidogrel matrix must be covered cell by cell"
        for genotype, indication, expected, level in cases:
            body = _recommend(
                client,
                gene="CYP2C19",
                genotype_input=genotype,
                target_drug="clopidogrel",
                indication=indication,
            ).json()
            assert body["recommendation"] == expected, (genotype, indication)
            assert body["evidence_level"] == level, (genotype, indication)

    def test_multiple_applicable_branches_are_not_merged(self):
        rows = get_pair_guideline_rows("CYP2C19", "clopidogrel")
        # Three distinct indications, each its own row; every "No
        # recommendation." row must still be present (they were lost by the
        # old single-branch lookup). CPIC 2022 sources five of them: UM/RM in
        # the non-ACS non-PCI and neurovascular groups, and IM in the non-ACS
        # non-PCI group.
        no_rec = [r for r in rows if r.recommendation == "No recommendation."]
        assert len(no_rec) == 5
        assert {(r.metabolizer_phenotype, r.indication) for r in no_rec} == {
            ("ultrarapid", "non-ACS/non-PCI"),
            ("rapid", "non-ACS/non-PCI"),
            ("intermediate", "non-ACS/non-PCI"),
            ("ultrarapid", "neurovascular/stroke/TIA"),
            ("rapid", "neurovascular/stroke/TIA"),
        }
        # No row may claim a CPIC recommendation for a branch CPIC did not
        # rate: every "No recommendation." row carries that same strength.
        for row in no_rec:
            assert row.evidence_level == "No recommendation"

    def test_indication_is_matched_case_insensitively(self, client):
        body = _recommend(
            client,
            gene="CYP2C19",
            genotype_input="*1/*2",
            target_drug="clopidogrel",
            indication="acs/pci",
        ).json()
        assert body["recommendation"] == CLOPIDOGREL["intermediate_acs"]

    def test_single_indication_pair_resolves_by_lookup_not_by_defaulting(self):
        result = compose_recommendation(
            gene="CYP2D6",
            target_drug="codeine",
            genetic_phenotype="normal",
            pheno=_stub_pheno("normal"),
            ambiguity=None,
            diplotype_reasoning=[],
        )
        assert result.recommendation == CODEINE["normal"]
        joined = "\n".join(result.reasoning_path)
        assert "indication not supplied; pair carries the single sourced indication" in joined

    def test_no_indication_is_invented_for_a_single_indication_pair(self):
        """The pair has exactly one sourced indication; the lookup resolves to
        it and the trace says so. No other value is substituted and the
        selected row's indication is reported structurally."""
        result = compose_recommendation(
            gene="CYP2D6",
            target_drug="codeine",
            genetic_phenotype="poor",
            pheno=_stub_pheno("poor"),
            ambiguity=None,
            diplotype_reasoning=[],
        )
        guideline_sources = [
            s for s in result.evidence_sources if s["kind"] == "cpic_guideline"
        ]
        assert len(guideline_sources) == 1
        assert guideline_sources[0]["fields"]["indication"] == "analgesia"

    def test_indication_does_not_leak_across_pairs(self, client):
        """An ACS/PCI indication on a codeine request must not select anything,
        and must never fall back to the analgesia branch (documented contract:
        a non-matching indication yields 'unsupported', never a defaulted
        branch)."""
        resp = _recommend(client, genotype_input="*1/*1", indication="ACS/PCI")
        assert resp.status_code == 404
        body = resp.json()
        assert body["error"] == "unsupported_combination"
        assert not body.get("recommendation")
        assert "Use codeine" not in json.dumps(body)


# ===========================================================================
# §4 — ambiguous diplotypes
# ===========================================================================

class TestAmbiguousDiplotypes:
    def test_one_definite_diplotype_is_confident(self, client):
        body = _recommend(client, genotype_input="*1/*2").json()
        assert body["is_ambiguous"] is False
        assert body["ambiguity"] is None
        assert body["recommendation_action"] == "recommendation_provided"

    def test_candidate_set_that_converges_composes_with_the_set_attached(self, client):
        body = client.post(
            "/api/v1/recommend",
            json={
                "gene": "CYP2C19",
                "genotype_input": "*2/*17",
                "target_drug": "clopidogrel",
                "indication": "ACS/PCI",
                "active_medications": [],
            },
        ).json()
        assert body["is_ambiguous"] is True
        assert body["ambiguity"]["candidate_phenotypes"] == ["intermediate (provisional)"]
        assert body["recommendation_action"] == "present_candidates_for_clinical_review"
        # Converging candidates → the sourced intermediate recommendation.
        assert body["recommendation"] == CLOPIDOGREL["intermediate_acs"]
        # ...and the candidate set travels with it (never a single confident look).
        assert body["ambiguity"]["candidate_diplotypes"] == ["*2/*17"]

    def test_divergent_candidates_do_not_produce_a_recommendation(self):
        out = compose_recommendation(
            gene="CYP2D6",
            target_drug="codeine",
            genetic_phenotype="normal",
            pheno=_stub_pheno("normal"),
            ambiguity=AmbiguityInfo(
                ambiguity_type="candidate_set",
                candidate_diplotypes=["*70/*71"],
                candidate_phenotypes=["poor", "ultrarapid"],
                recommendation_action="present_candidates_for_clinical_review",
            ),
            diplotype_reasoning=[],
        )
        assert out.candidate_set_unresolved is True
        assert out.recommendation is None
        assert out.effective_phenotype is None
        assert out.evidence_level is None
        assert out.recommendation_action == "present_candidates_for_clinical_review"
        assert out.is_ambiguous is True
        joined = "\n".join(out.reasoning_path)
        assert "do NOT converge" in joined
        assert "NO dosing output composed" in joined

    def test_divergent_candidates_via_http_present_the_set_without_dosing(
        self, client, monkeypatch
    ):
        stub = _ambiguous_diplotype(["*70/*71"], ["poor", "ultrarapid"])
        monkeypatch.setattr(reco, "call_diplotype", lambda **_: stub)
        resp = _recommend(client, genotype_input="*70/*71")
        assert resp.status_code == 422
        body = resp.json()
        assert body["is_ambiguous"] is True
        assert body["ambiguity_type"] == "candidate_set"
        assert body["candidate_phenotypes"] == ["poor", "ultrarapid"]
        assert body["recommendation"] is None
        assert body["genetic_phenotype"] is None
        assert body["effective_phenotype"] is None
        for fragment in ("Avoid codeine", "Use codeine"):
            assert fragment not in json.dumps(body)

    def test_candidates_that_disagree_with_the_selected_band_are_unresolved(self):
        """Convergence alone is not enough — the converged band must be the band
        the recommendation was selected from."""
        out = compose_recommendation(
            gene="CYP2D6",
            target_drug="codeine",
            genetic_phenotype="normal",
            pheno=_stub_pheno("normal"),
            ambiguity=AmbiguityInfo(
                ambiguity_type="candidate_set",
                candidate_diplotypes=["*70/*71"],
                candidate_phenotypes=["poor"],
                recommendation_action="present_candidates_for_clinical_review",
            ),
            diplotype_reasoning=[],
        )
        assert out.candidate_set_unresolved is True
        assert out.recommendation is None

    def test_unsupported_candidate_phenotype_is_unresolved_not_assumed(self):
        out = compose_recommendation(
            gene="CYP2D6",
            target_drug="codeine",
            genetic_phenotype="normal",
            pheno=_stub_pheno("normal"),
            ambiguity=AmbiguityInfo(
                ambiguity_type="candidate_set",
                candidate_diplotypes=["*70/*71"],
                candidate_phenotypes=["not-a-phenotype-term"],
                recommendation_action="present_candidates_for_clinical_review",
            ),
            diplotype_reasoning=[],
        )
        assert out.candidate_set_unresolved is True
        assert out.recommendation is None

    def test_empty_candidate_set_is_unresolved(self):
        out = compose_recommendation(
            gene="CYP2D6",
            target_drug="codeine",
            genetic_phenotype="normal",
            pheno=_stub_pheno("normal"),
            ambiguity=AmbiguityInfo(
                ambiguity_type="candidate_set",
                candidate_diplotypes=["*70/*71"],
                candidate_phenotypes=[],
                recommendation_action="present_candidates_for_clinical_review",
            ),
            diplotype_reasoning=[],
        )
        assert out.candidate_set_unresolved is True
        assert out.recommendation is None

    def test_indeterminate_diplotype_still_hard_blocks(self, client):
        resp = _recommend(client, genotype_input="*1/*22")
        assert resp.status_code == 422
        body = resp.json()
        assert body["recommendation_action"] == "no_recommendation"
        assert body["recommendation"] is None
        assert body["genetic_phenotype"] is None

    @pytest.mark.parametrize(
        "raw,band",
        [
            ("intermediate (provisional)", "intermediate"),
            ("indeterminate - no recommendation", "indeterminate"),
            ("normal", "normal"),
            ("ultrarapid", "ultrarapid"),
            ("rapid", "rapid"),
            ("poor", "poor"),
            ("PROVISIONAL", None),
            ("", None),
        ],
    )
    def test_candidate_band_extraction(self, raw, band):
        assert canonical_phenotype_band(raw) == band

    def test_missing_activity_score_with_a_disagreeing_candidate_is_unresolved(self):
        """No activity score cannot be invented, and a diverging candidate set
        cannot be collapsed — both preserve uncertainty."""
        out = compose_recommendation(
            gene="CYP2D6",
            target_drug="codeine",
            genetic_phenotype="ultrarapid",
            pheno=_stub_pheno("ultrarapid"),
            ambiguity=AmbiguityInfo(
                ambiguity_type="candidate_set",
                candidate_diplotypes=["*1/*1xN", "*1/*2"],
                candidate_phenotypes=["ultrarapid", "normal"],
                recommendation_action="present_candidates_for_clinical_review",
            ),
            diplotype_reasoning=[],
        )
        assert out.recommendation is None
        assert out.candidate_set_unresolved is True


# ===========================================================================
# §5 — evidence conflict
# ===========================================================================

class TestEvidenceConflict:
    def test_interaction_source_conflict_is_exposed(self, client):
        resp = _recommend(client, genotype_input="*1/*10", active_medications=["terbinafine"])
        assert resp.status_code == 409
        body = resp.json()
        assert body["error"] == "conflicting_source_data"
        assert "disputed" in body["message"]
        assert not body.get("recommendation")

    def test_unresolved_interaction_state_is_exposed(self, client):
        resp = _recommend(client, genotype_input="*1/*1xN", active_medications=["duloxetine"])
        assert resp.status_code == 422
        assert resp.json()["error"] == "insufficient_data"

    def test_conflict_is_not_hidden_to_produce_cleaner_output(self, client):
        """Every conflict state must name the reason rather than returning a
        degraded-but-ordinary recommendation."""
        for payload, expected in [
            ({"active_medications": ["terbinafine"], "genotype_input": "*1/*10"}, 409),
            ({"genotype_input": "*1/*1xN", "active_medications": ["duloxetine"]}, 422),
        ]:
            resp = _recommend(client, **payload)
            assert resp.status_code == expected
            assert resp.json()["message"]


# ===========================================================================
# §6 — ancestry confidence is a parallel context
# ===========================================================================

class TestAncestryIsContextNotEvidence:
    def _clinical(self, body: dict) -> dict:
        return {k: body[k] for k in CLINICAL_KEYS if k in body}

    @pytest.mark.parametrize(
        "ancestry,expected_status",
        [
            ("East Asian", "sparse"),
            ("European", "covered"),
            ("South Asian", "no_data"),
        ],
    )
    def test_coverage_states_do_not_change_any_clinical_field(
        self, client, ancestry, expected_status
    ):
        without = _recommend(client, genotype_input="*4/*4").json()
        with_ancestry = _recommend(
            client, genotype_input="*4/*4", self_reported_ancestry=ancestry
        ).json()
        assert with_ancestry["ancestry_coverage"]["status"] == expected_status
        assert self._clinical(with_ancestry) == self._clinical(without)

    def test_ancestry_omitted_when_not_supplied(self, client):
        body = _recommend(client, genotype_input="*4/*4").json()
        assert "ancestry_coverage" not in body

    def test_ancestry_cannot_override_a_guideline_selection(self, client):
        """Even a sparse ancestry disclosure leaves the CPIC branch intact."""
        body = _recommend(
            client, genotype_input="*4/*4", self_reported_ancestry="East Asian"
        ).json()
        assert body["recommendation"] == CODEINE["poor"]
        assert body["evidence_level"] == "Strong"
        assert body["effective_phenotype"] == "poor"

    def test_ancestry_cannot_change_the_effective_phenotype(self, client):
        without = _recommend(client, active_medications=["bupropion"]).json()
        with_ancestry = _recommend(
            client, active_medications=["bupropion"], self_reported_ancestry="European"
        ).json()
        assert with_ancestry["effective_phenotype"] == without["effective_phenotype"]
        assert with_ancestry["phenoconversion_applied"] == without["phenoconversion_applied"]

    def test_unknown_ancestry_label_is_rejected_not_coerced(self, client):
        resp = _recommend(client, self_reported_ancestry="Martian")
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_input"

    def test_ancestry_is_a_separate_disclosure_category(self, client):
        body = _recommend(
            client,
            genotype_input="*4/*4",
            active_medications=["amiodarone"],
            self_reported_ancestry="European",
        ).json()
        # Both disclosures coexist, each in its own category.
        assert len(body["interaction_warnings"]) == 1
        assert body["ancestry_coverage"]["status"] == "covered"
        assert body["ancestry_coverage"]["detail"] != body["interaction_warnings"]


# ===========================================================================
# §7 — the recommendation object
# ===========================================================================

class TestRecommendationObjectShape:
    def test_required_clinically_relevant_fields_are_representable(self, client):
        body = _recommend(client, active_medications=["bupropion"]).json()
        for field in (
            "recommendation",
            "evidence_level",
            "reasoning_path",
            "contributing_edges",
            "effective_state",
            "genetic_phenotype",
            "effective_phenotype",
            "phenoconversion_applied",
            "interaction_warnings",
            "recommendation_action",
            "ambiguity",
            "evidence_sources",
        ):
            assert field in body, field

    def test_source_citations_are_structured_not_prose_only(self, client):
        body = _recommend(client, active_medications=["bupropion"]).json()
        sources = body["evidence_sources"]
        kinds = {s["kind"] for s in sources}
        assert kinds == {"cpic_guideline", "enzyme_interaction_reference"}
        for source in sources:
            assert source["citation"], source
            assert "row_id" in source and "source_class" in source
            assert isinstance(source["fields"], dict)

    def test_guideline_source_carries_indication_and_evidence_level(self, client):
        body = _recommend(client, genotype_input="*4/*4").json()
        gl = [s for s in body["evidence_sources"] if s["kind"] == "cpic_guideline"]
        assert len(gl) == 1
        assert gl[0]["source_class"] == "cpic_guideline"
        assert gl[0]["fields"] == {
            "gene": "CYP2D6",
            "drug": "codeine",
            "phenotype": "poor",
            "indication": "analgesia",
            "evidence_level": "Strong",
        }
        assert "CPIC" in gl[0]["citation"]

    def test_interaction_source_carries_its_citation(self, client):
        body = _recommend(client, active_medications=["bupropion"]).json()
        ei = [
            s
            for s in body["evidence_sources"]
            if s["kind"] == "enzyme_interaction_reference"
        ]
        assert len(ei) == 1
        assert ei[0]["fields"]["drug"] == "bupropion"
        assert ei[0]["fields"]["strength"] == "strong"
        assert "Flockhart" in ei[0]["citation"]
        # No source_class column exists for this table — reported as unknown.
        assert ei[0]["source_class"] is None

    def test_contributing_edges_shape_is_unchanged(self, client):
        """GOLDEN_CASES G2/G3 assert this item shape exactly."""
        body = _recommend(client, active_medications=["bupropion"]).json()
        assert body["contributing_edges"] == [
            {"drug": "bupropion", "interaction_type": "inhibitor", "strength": "strong"}
        ]

    def test_reasoning_trace_contains_the_guideline_citation(self, client):
        body = _recommend(client, genotype_input="*4/*4").json()
        joined = "\n".join(body["reasoning_path"])
        row = comp._get_guidelines()[("CYP2D6", "codeine", "poor", "analgesia")]
        assert row.source_citation in joined
        assert "source_class=cpic_guideline" in joined

    def test_uncertainty_is_representable(self, client):
        body = _recommend(client, genotype_input="*1/*1xN", active_medications=["duloxetine"])
        assert body.status_code == 422
        assert body.json()["error"] == "insufficient_data"


# ===========================================================================
# §8 — effective vs genetic phenotype (the central differentiator)
# ===========================================================================

# ===========================================================================
# §9 — a found-and-disclosed interaction must travel STRUCTURALLY
# ===========================================================================


class TestDisclosedOnlyInteractionRowsAreStructured:
    """A sourced row that was FOUND and disclosed must appear in `evidence_sources`.

    Defect this pins: for CYP2C19 the phenoconversion engine raised a warning for
    each sourced inhibitor row but never recorded the row as a disclosure-only
    edge. `evidence_sources` is built from contributing_edges +
    disclosure_only_edges, so the structured row disappeared even though the row
    had been found and was cited in `reasoning_path`.

    Two reader-visible consequences, both asserted below:

      1. A consumer restricted to structured fields — the graph must never
         attribute a clinical relationship by substring-matching warning prose —
         could not distinguish "a sourced row was found and disclosed" from "no
         row exists". The UI therefore reported esomeprazole/omeprazole, strong
         CYP2C19 inhibitors with an FDA boxed warning against concomitant use
         with clopidogrel, as "the API returned no interaction row": a false
         negative on a labelled risk.
      2. The closing no-op reasoning line then asserted that NO active medication
         had a sourced row for CYP2C19, contradicting the per-drug entries
         directly above it in the very same trace.

    Recording the row as disclosure-only fixes both without changing any clinical
    output: audit finding D still forbids shifting the phenotype, so
    `effective_state` stays 'resolved', `phenoconversion_applied` stays False and
    the effective phenotype is untouched.
    """

    def _body(self, client, **overrides):
        payload = {
            "gene": "CYP2C19",
            "genotype_input": "*1/*2",
            "target_drug": "clopidogrel",
            "indication": "ACS/PCI",
            "active_medications": ["esomeprazole", "fluvoxamine"],
        }
        payload.update(overrides)
        resp = _recommend(client, **payload)
        assert resp.status_code == 200, resp.text[:300]
        return resp.json()

    def test_each_disclosed_row_is_carried_with_its_row_id_and_citation(self, client):
        body = self._body(client)
        rows = {
            s["fields"]["drug"]: s
            for s in body["evidence_sources"]
            if s["kind"] == "enzyme_interaction_reference"
        }
        assert set(rows) == {"esomeprazole", "fluvoxamine"}, (
            "CYP2C19 inhibitor rows were found and warned about but not carried "
            "structurally; a structured-only consumer cannot see them"
        )
        for drug, source in rows.items():
            assert source["row_id"], drug
            assert source["citation"], drug
            assert source["fields"]["enzyme"] == "CYP2C19"
            assert source["fields"]["interaction_type"] == "inhibitor"
            assert source["fields"]["strength"] == "strong"
        # The FDA clopidogrel-label citation for the esomeprazole row survives.
        assert "clopidogrel" in rows["esomeprazole"]["citation"].lower()

    def test_the_rows_are_not_reported_as_applying_a_phenotype_shift(self, client):
        """Audit finding D must still hold: disclosed, never scored."""
        body = self._body(client)
        assert body["contributing_edges"] == []
        assert body["phenoconversion_applied"] is False
        assert body["effective_state"] == "resolved"
        assert body["genetic_phenotype"] == body["effective_phenotype"] == "intermediate"
        assert body["genetic_activity_score"] is None
        assert body["effective_activity_score"] is None
        # The disclosure is surfaced in prose as well, for the human reader.
        assert len(body["interaction_warnings"]) == 2
        assert all("no phenotype shift" in w.lower() for w in body["interaction_warnings"])

    def test_the_trace_does_not_contradict_itself(self, client):
        """The no-op line may only appear when no sourced row was found at all."""
        joined = "\n".join(self._body(client)["reasoning_path"])
        found = [
            line
            for line in self._body(client)["reasoning_path"]
            if "enzyme_interaction_reference row id" in line
        ]
        assert len(found) == 2, found
        assert "no active medication has a sourced enzyme_interaction_reference" not in joined, (
            "the trace claims no sourced row exists for CYP2C19 while two entries "
            "above it cite exactly those rows"
        )

    def test_the_no_op_line_still_appears_when_no_row_was_found(self, client):
        """The positive control: with no medications, the no-op statement is true."""
        body = _recommend(
            client,
            gene="CYP2C19",
            genotype_input="*1/*2",
            target_drug="clopidogrel",
            indication="ACS/PCI",
            active_medications=[],
        ).json()
        joined = "\n".join(body["reasoning_path"])
        assert "no active medication has a sourced enzyme_interaction_reference" in joined
        assert [
            s for s in body["evidence_sources"] if s["kind"] == "enzyme_interaction_reference"
        ] == []

    def test_a_medication_with_no_row_for_the_gene_is_distinguishable(self, client):
        """The distinction the structured field exists to carry: a row that was
        found and disclosed vs. a medication with no row at all."""
        body = _recommend(
            client,
            gene="CYP2D6",
            genotype_input="*1/*2",
            target_drug="codeine",
            active_medications=["amiodarone"],
        ).json()
        rows = [
            s for s in body["evidence_sources"] if s["kind"] == "enzyme_interaction_reference"
        ]
        # amiodarone is a weak CYP2D6 inhibitor: found, disclosed, never scored.
        assert len(rows) == 1
        assert rows[0]["fields"]["drug"] == "amiodarone"
        assert rows[0]["fields"]["strength"] == "weak"
        assert body["contributing_edges"] == []
        assert body["effective_state"] == "resolved"


class TestEffectiveVsGeneticRecommendation:
    def test_regimen_a_vs_b(self, client):
        """genetic normal ⇒ recommendation A; + strong inhibitor ⇒ effective
        poor ⇒ recommendation B, and B is what is returned."""
        before = _recommend(client, genotype_input="*1/*2").json()
        after = _recommend(client, genotype_input="*1/*2", active_medications=["bupropion"]).json()

        assert before["recommendation"] == CODEINE["normal"]
        assert after["recommendation"] == CODEINE["poor"]
        assert after["recommendation"] != before["recommendation"]

        # The genetic side is identical in both; only the effective side moved.
        assert before["genetic_phenotype"] == after["genetic_phenotype"] == "normal"
        assert before["genetic_activity_score"] == after["genetic_activity_score"] == 2.0
        assert before["effective_phenotype"] == "normal"
        assert after["effective_phenotype"] == "poor"

        # Evidence strength moved with the branch, not with the genotype.
        assert before["evidence_level"] == "Strong"
        assert after["evidence_level"] == "Strong"
        assert before["recommendation_action"] == after["recommendation_action"]

    def test_intermediate_genetic_poor_effective(self, client):
        before = _recommend(client, genotype_input="*4/*10").json()
        after = _recommend(client, genotype_input="*4/*10", active_medications=["bupropion"]).json()
        assert before["recommendation"] == CODEINE["intermediate"]
        assert before["evidence_level"] == "Moderate"
        assert after["recommendation"] == CODEINE["poor"]
        assert after["evidence_level"] == "Strong"
        assert after["genetic_phenotype"] == "intermediate"
        # CPIC allele activity values: *4 = 0, *10 = 0.25 → *4/*10 = 0.25.
        assert after["genetic_activity_score"] == 0.25

    def test_moderate_inhibition_moves_normal_to_the_intermediate_branch(self, client):
        """Moderate inhibition moves normal → intermediate: a different branch
        whose evidence level differs from the normal branch's."""
        normal = _recommend(client, genotype_input="*1/*2").json()
        intermediate = _recommend(
            client, genotype_input="*1/*2", active_medications=["duloxetine"]
        ).json()
        assert normal["recommendation"] == CODEINE["normal"]
        assert normal["evidence_level"] == "Strong"
        assert intermediate["recommendation"] == CODEINE["intermediate"]
        assert intermediate["evidence_level"] == "Moderate"

    def test_the_recommendation_would_be_wrong_if_genetic_were_used(self, client):
        """Regression guard: the returned text must differ from the text the
        genetic phenotype alone would have selected."""
        body = _recommend(client, genotype_input="*1/*2", active_medications=["bupropion"]).json()
        genetic_row = comp._get_guidelines()[("CYP2D6", "codeine", "normal", "analgesia")]
        assert body["recommendation"] != genetic_row.recommendation
        assert body["recommendation"] == CODEINE["poor"]


# ===========================================================================
# §9 — no-op case
# ===========================================================================

class TestNoOpCase:
    def test_no_medications_keeps_genetic_and_effective_identical(self, client):
        body = _recommend(client, genotype_input="*1/*1").json()
        assert body["effective_phenotype"] == body["genetic_phenotype"] == "normal"
        assert body["effective_activity_score"] == body["genetic_activity_score"]
        assert body["phenoconversion_applied"] is False
        assert body["contributing_edges"] == []

    def test_no_op_trace_explicitly_states_no_adjustment(self, client):
        body = _recommend(client, genotype_input="*1/*1").json()
        joined = "\n".join(body["reasoning_path"])
        assert "no active medication has a sourced enzyme_interaction_reference row" in joined
        assert "no medication adjustment applies" in joined

    def test_medication_without_a_relevant_pathway_keeps_the_recommendation(self, client):
        """A drug with no interaction record for this gene is disclosed and
        changes nothing."""
        baseline = _recommend(client, genotype_input="*1/*1").json()
        with_amiodarone = _recommend(
            client, genotype_input="*1/*1", active_medications=["amiodarone"]
        ).json()
        assert with_amiodarone["recommendation"] == baseline["recommendation"]
        assert with_amiodarone["effective_phenotype"] == "normal"
        assert with_amiodarone["phenoconversion_applied"] is False
        # ...but it is disclosed, not silently dropped.
        assert len(with_amiodarone["interaction_warnings"]) == 1
        assert "weak" in with_amiodarone["interaction_warnings"][0]

    def test_recommendation_is_consistent_across_the_no_op_family(self, client):
        for genotype, band in [("*1/*1", "normal"), ("*1/*2", "normal"), ("*2x2/*10", "normal")]:
            body = _recommend(client, genotype_input=genotype).json()
            assert body["effective_phenotype"] == band
            assert body["recommendation"] == CODEINE["normal"]


# ===========================================================================
# §10 — unsupported cases
# ===========================================================================

class TestUnsupportedStates:
    CASES = [
        (
            # Unknown gene = no sourced resource to answer about, so the whole
            # pipeline reports `unsupported_combination` (404). Unified across
            # /diplotype, /recommend and /phenoconvert (Prompt 7 §8); it was
            # previously 400 invalid_input on this endpoint only.
            "unsupported_gene",
            {"gene": "CYP3A4", "genotype_input": "*1/*1"},
            404,
            "unsupported_combination",
        ),
        (
            "unsupported_diplotype",
            {"genotype_input": "*99/*99"},
            404,
            "unsupported_combination",
        ),
        (
            "unsupported_gene_drug_pair",
            {"genotype_input": "*1/*1", "target_drug": "clopidogrel"},
            404,
            "unsupported_combination",
        ),
        (
            "unsupported_medication",
            {"genotype_input": "*1/*1", "active_medications": ["wonderdrug"]},
            400,
            "invalid_input",
        ),
        (
            "unsupported_indication_branch",
            {
                "gene": "CYP2C19",
                "genotype_input": "*1/*2",
                "target_drug": "clopidogrel",
                "indication": "unsourced",
            },
            404,
            "unsupported_combination",
        ),
    ]

    @pytest.mark.parametrize(
        "name,payload,status,error", CASES, ids=[c[0] for c in CASES]
    )
    def test_unsupported_states_never_fabricate_a_recommendation(
        self, client, name, payload, status, error
    ):
        resp = _recommend(client, **payload)
        assert resp.status_code == status
        body = resp.json()
        assert body.get("error") == error
        serialized = json.dumps(body)
        for fragment in ("Avoid codeine", "Use codeine", "Use standard dose"):
            assert fragment not in serialized
        assert not body.get("recommendation")


# ===========================================================================
# §11 — determinism
# ===========================================================================

class TestRecommendationDeterminism:
    def test_repeated_runs_are_byte_identical(self, client):
        payload = {
            "genotype_input": "*1/*2",
            "active_medications": ["bupropion", "duloxetine", "amiodarone"],
        }
        bodies = {_recommend(client, **payload).text for _ in range(4)}
        assert len(bodies) == 1

    def test_reordered_medications_are_byte_identical(self, client):
        forward = _recommend(
            client, active_medications=["bupropion", "duloxetine", "amiodarone"]
        )
        backward = _recommend(
            client, active_medications=["amiodarone", "duloxetine", "bupropion"]
        )
        assert forward.status_code == backward.status_code == 200
        assert forward.text == backward.text

    def test_structured_input_produces_equivalent_structured_output(self, client):
        a = _recommend(client, genotype_input="*4/*4").json()
        b = _recommend(client, genotype_input="*4/*4").json()
        assert a == b
        assert list(a.keys()) == list(b.keys())
