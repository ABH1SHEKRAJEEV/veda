"""
Pytest tests for Layer 4 — Ancestry Evidence-Coverage Disclosure.

Implements the specification-level cases A1–A4 from GOLDEN_CASES.md
("Layer 4 Specification Cases") as automated tests, plus the required
additional cases:

  - ancestry omitted → `ancestry_coverage` absent entirely (§6.2)
  - invalid ancestry → existing `invalid_input` behavior (§6.3, Rule #8)

Unit tests also pin the §6.4 diplotype→allele decomposition rules and the
§6.3 label-matching table (no biological-equivalence assumptions).

Core invariants under test (GOLDEN_CASES.md Layer 4 header, addendum §6.2):
the disclosure is additive and disclosure-only — it must never alter
genetic_phenotype, effective_phenotype, activity scores,
phenoconversion_applied, contributing_edges, recommendation, evidence_level,
or interaction_warnings, and it must never hard-block.

All cases run offline against the canonical CSV seed files — no live Supabase.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Path setup — same convention as test_golden_cases.py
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
    ("VEDA_ANCESTRY_FREQUENCIES_CSV", "ancestry_frequencies.csv"),
]:
    os.environ.setdefault(
        _env_var, str(_REPO_ROOT / "supabase" / "seed-data" / _csv_name)
    )

import pytest
from fastapi.testclient import TestClient

# Reset service caches so tests always load fresh from the canonical CSVs.
import app.services.ancestry_coverage as _ancestry_svc
import app.services.diplotype_caller as _diplotype_svc
import app.services.phenoconversion_engine as _pheno_svc
import app.services.recommendation_composer as _composer_svc

_ancestry_svc.reset_ancestry_cache()
_diplotype_svc._REFERENCE_CACHE = None
_pheno_svc.reset_caches()
_composer_svc.reset_guideline_cache()

from app.main import app  # noqa: E402
from app.services.ancestry_coverage import (  # noqa: E402
    WORDING_COVERED,
    WORDING_NO_DATA,
    WORDING_SPARSE,
    decompose_diplotype,
    evaluate_ancestry_coverage,
    validate_ancestry_input,
)
from app.services.diplotype_caller import call_diplotype  # noqa: E402
from app.services.phenoconversion_engine import apply_phenoconversion  # noqa: E402
from app.services.recommendation_composer import compose_recommendation  # noqa: E402


@pytest.fixture(scope="module")
def client() -> TestClient:
    """HTTP test client for the FastAPI app."""
    return TestClient(app)


# ---------------------------------------------------------------------------
# Shared clinical-output assertions: the disclosure must change NOTHING
# ---------------------------------------------------------------------------

# G1 expected clinical outputs (CYP2D6 *4/*4, codeine, no medications).
G1_CLINICAL = {
    "genetic_phenotype": "poor",
    "effective_phenotype": "poor",
    "genetic_activity_score": 0,
    "effective_activity_score": 0,
    "phenoconversion_applied": False,
    "contributing_edges": [],
    "recommendation": (
        "Avoid codeine use because of possibility of diminished analgesia. "
        "If opioid use is warranted, consider a non-tramadol option."
    ),
    "evidence_level": "Strong",
    "is_ambiguous": False,
}


def assert_clinical_outputs_unchanged(body: dict, expected: dict) -> None:
    """Every clinical field must equal the no-ancestry baseline exactly."""
    for field, expected_value in expected.items():
        assert body[field] == expected_value, (
            f"ancestry disclosure altered clinical field {field!r}: "
            f"expected {expected_value!r}, got {body[field]!r}"
        )


# ===========================================================================
# A1 — Sparse Ancestry Evidence (CYP2D6 *4/*4, East Asian)
# ===========================================================================

A1_INPUT = {
    "gene": "CYP2D6",
    "genotype_input": "*4/*4",
    "target_drug": "codeine",
    "active_medications": [],
    "self_reported_ancestry": "East Asian",
}


class TestA1SparseAncestryEvidence:
    """GOLDEN_CASES.md A1."""

    def test_a1_http_sparse(self, client: TestClient):
        resp = client.post("/api/v1/recommend", json=A1_INPUT)
        assert resp.status_code == 200
        body = resp.json()

        # --- Status + exact sanctioned wording ---
        assert body["ancestry_coverage"]["status"] == "sparse"
        assert body["ancestry_coverage"]["self_reported_ancestry"] == "East Asian"
        assert body["ancestry_coverage"]["detail"] == [WORDING_SPARSE]

        # --- All G1 clinical outputs unchanged ---
        assert_clinical_outputs_unchanged(body, G1_CLINICAL)

        # --- Provenance: exactly one ancestry entry citing the seed row ---
        ancestry_entries = [
            entry
            for entry in body["reasoning_path"]
            if entry.startswith("ancestry flag:")
        ]
        assert len(ancestry_entries) == 1
        assert "ancestry_allele_frequency row id:" in ancestry_entries[0]
        assert "source_class=ancestry_frequency_literature" in ancestry_entries[0]
        # Row id 3 = (CYP2D6, *4, East Asian, is_data_sparse=true) in the CSV.
        assert "row id: 3 " in ancestry_entries[0]

    def test_a1_service(self):
        coverage = evaluate_ancestry_coverage(
            gene="CYP2D6", diplotype_str="*4/*4", ancestry_input="East Asian"
        )
        assert coverage.status == "sparse"
        assert coverage.detail == [WORDING_SPARSE]
        assert coverage.matched_row_ids == ["3"]
        assert coverage.unresolved_alleles == []


# ===========================================================================
# A2 — Covered Ancestry Evidence (CYP2D6 *4/*4, European)
# ===========================================================================

A2_INPUT = {
    "gene": "CYP2D6",
    "genotype_input": "*4/*4",
    "target_drug": "codeine",
    "active_medications": [],
    "self_reported_ancestry": "European",
}


class TestA2CoveredAncestryEvidence:
    """GOLDEN_CASES.md A2."""

    def test_a2_http_covered(self, client: TestClient):
        resp = client.post("/api/v1/recommend", json=A2_INPUT)
        assert resp.status_code == 200
        body = resp.json()

        # --- Status + exact sanctioned wording ---
        assert body["ancestry_coverage"]["status"] == "covered"
        assert body["ancestry_coverage"]["self_reported_ancestry"] == "European"
        assert body["ancestry_coverage"]["detail"] == [WORDING_COVERED]

        # --- All G1 clinical outputs unchanged ---
        assert_clinical_outputs_unchanged(body, G1_CLINICAL)

        # --- Provenance: exactly one ancestry entry citing the seed row ---
        ancestry_entries = [
            entry
            for entry in body["reasoning_path"]
            if entry.startswith("ancestry flag:")
        ]
        assert len(ancestry_entries) == 1
        assert "ancestry_allele_frequency row id:" in ancestry_entries[0]
        assert "source_class=ancestry_frequency_literature" in ancestry_entries[0]
        # Row id 1 = (CYP2D6, *4, European, is_data_sparse=false) in the CSV.
        assert "row id: 1 " in ancestry_entries[0]

    def test_a2_service(self):
        coverage = evaluate_ancestry_coverage(
            gene="CYP2D6", diplotype_str="*4/*4", ancestry_input="European"
        )
        assert coverage.status == "covered"
        assert coverage.detail == [WORDING_COVERED]
        assert coverage.matched_row_ids == ["1"]
        assert coverage.unresolved_alleles == []


# ===========================================================================
# A3 — No Ancestry Data for a Constituent Allele (CYP2D6 *1/*2, European)
# ===========================================================================

A3_INPUT = {
    "gene": "CYP2D6",
    "genotype_input": "*1/*2",
    "target_drug": "codeine",
    "active_medications": [],
    "self_reported_ancestry": "European",
}


class TestA3NoDataForConstituentAllele:
    """GOLDEN_CASES.md A3."""

    # G2-style clinical baseline (no medications): normal/normal.
    A3_CLINICAL = {
        "genetic_phenotype": "normal",
        "effective_phenotype": "normal",
        "genetic_activity_score": 2.0,
        "effective_activity_score": 2.0,
        "phenoconversion_applied": False,
        "contributing_edges": [],
        "recommendation": (
            "Use codeine label-recommended age- or weight-specific dosing."
        ),
        "evidence_level": "Strong",
        "is_ambiguous": False,
    }

    def test_a3_http_no_data(self, client: TestClient):
        resp = client.post("/api/v1/recommend", json=A3_INPUT)
        assert resp.status_code == 200
        body = resp.json()

        # --- Status + exact sanctioned wording ---
        assert body["ancestry_coverage"]["status"] == "no_data"
        assert body["ancestry_coverage"]["self_reported_ancestry"] == "European"
        assert body["ancestry_coverage"]["detail"] == [WORDING_NO_DATA]

        # --- All clinical outputs unchanged ---
        assert_clinical_outputs_unchanged(body, self.A3_CLINICAL)

        # --- Provenance: no row id is fabricated for the missing alleles;
        # --- the absence of a row is itself the sourced fact (§6.5) ---
        ancestry_entries = [
            entry
            for entry in body["reasoning_path"]
            if entry.startswith("ancestry flag:")
        ]
        # Both constituent alleles (*1 and *2) lack European CYP2D6 rows.
        assert len(ancestry_entries) == 2
        joined_entries = "\n".join(ancestry_entries)
        assert "no ancestry_allele_frequency row" in joined_entries
        assert "allele=*1" in joined_entries
        assert "allele=*2" in joined_entries
        assert "ancestry_group=European" in joined_entries
        assert "no frequency invented" in joined_entries
        assert "row id:" not in joined_entries  # no fabricated row ids

    def test_a3_service(self):
        coverage = evaluate_ancestry_coverage(
            gene="CYP2D6", diplotype_str="*1/*2", ancestry_input="European"
        )
        assert coverage.status == "no_data"
        assert coverage.detail == [WORDING_NO_DATA]
        assert coverage.matched_row_ids == []
        # Per §6.4 aggregation, ANY uncovered allele → no_data for the whole
        # diplotype (here: seed has CYP2D6 rows for *4 only, so both *1 and
        # *2 are uncovered for European).
        assert sorted(coverage.unresolved_alleles) == ["*1", "*2"]


# ===========================================================================
# A4 — Ancestry Disclosure Coexists With an Interaction Warning
#      (CYP2D6 *4/*4, amiodarone, European)
# ===========================================================================

A4_INPUT = {
    "gene": "CYP2D6",
    "genotype_input": "*4/*4",
    "target_drug": "codeine",
    "active_medications": ["amiodarone"],
    "self_reported_ancestry": "European",
}


class TestA4CoexistenceWithInteractionWarning:
    """GOLDEN_CASES.md A4 — two separate disclosure categories."""

    def test_a4_http_both_disclosures_present_and_separate(
        self, client: TestClient
    ):
        resp = client.post("/api/v1/recommend", json=A4_INPUT)
        assert resp.status_code == 200
        body = resp.json()

        # --- G4-style clinical outputs unchanged (weak inhibitor → no shift) ---
        assert body["genetic_phenotype"] == "poor"
        assert body["effective_phenotype"] == "poor"
        assert body["effective_activity_score"] == 0
        assert body["phenoconversion_applied"] is False
        assert body["contributing_edges"] == []
        assert body["recommendation"] == G1_CLINICAL["recommendation"]
        assert body["evidence_level"] == "Strong"

        # --- interaction_warnings keeps the weak-inhibitor disclosure ---
        assert isinstance(body["interaction_warnings"], list)
        assert len(body["interaction_warnings"]) == 1
        assert "amiodarone" in body["interaction_warnings"][0]
        # The ancestry wording must NOT be merged into interaction_warnings.
        assert not any(
            WORDING_COVERED in w or WORDING_SPARSE in w
            for w in body["interaction_warnings"]
        )

        # --- ancestry_coverage present and covered ---
        assert body["ancestry_coverage"]["status"] == "covered"
        assert body["ancestry_coverage"]["self_reported_ancestry"] == "European"
        assert body["ancestry_coverage"]["detail"] == [WORDING_COVERED]

        # --- Both disclosures cite their own seed row in reasoning_path ---
        joined = "\n".join(body["reasoning_path"])
        assert "enzyme_interaction_reference row id:" in joined  # amiodarone row
        assert "ancestry_allele_frequency row id:" in joined    # CYP2D6 *4 row
        assert "source_class=ancestry_frequency_literature" in joined

    def test_a4_service_pipeline_separation(self):
        """Service-level: phenoconversion behaviour identical with/without ancestry."""
        diplotype = call_diplotype("CYP2D6", "*4/*4")
        pheno = apply_phenoconversion(
            gene=diplotype.gene,
            genetic_phenotype=diplotype.genetic_phenotype,
            genetic_activity_score=diplotype.activity_score,
            active_medications=["amiodarone"],
        )
        # Weak inhibitor → disclosure only, no adjustment (audit finding E).
        assert pheno.effective_phenotype == "poor"
        assert pheno.phenoconversion_applied is False
        assert pheno.contributing_edges == []

        composed = compose_recommendation(
            gene=diplotype.gene,
            target_drug="codeine",
            genetic_phenotype=diplotype.genetic_phenotype,
            pheno=pheno,
            ambiguity=diplotype.ambiguity,
            diplotype_reasoning=diplotype.reasoning_path,
        )
        coverage = evaluate_ancestry_coverage(
            gene=diplotype.gene, diplotype_str=diplotype.diplotype,
            ancestry_input="European",
        )
        # The two disclosures are independent objects with disjoint content.
        assert any("amiodarone" in w for w in composed.interaction_warnings)
        assert not any(
            "amiodarone" in d for d in coverage.detail
        )
        assert coverage.status == "covered"


# ===========================================================================
# Ancestry omitted → ancestry_coverage absent entirely (§6.2)
# ===========================================================================


class TestAncestryOmitted:
    """§6.2: no self_reported_ancestry → no key at all (not null)."""

    def test_omitted_ancestry_coverage_absent_http(self, client: TestClient):
        resp = client.post("/api/v1/recommend", json=G1_A1_BASE_INPUT)
        assert resp.status_code == 200
        body = resp.json()
        assert "ancestry_coverage" not in body
        # And no ancestry entries in the reasoning path either.
        assert not any(
            e.startswith("ancestry flag:") for e in body["reasoning_path"]
        )

    def test_null_ancestry_coverage_absent_http(self, client: TestClient):
        """Explicit null behaves identically to omission."""
        payload = dict(G1_A1_BASE_INPUT, self_reported_ancestry=None)
        resp = client.post("/api/v1/recommend", json=payload)
        assert resp.status_code == 200
        body = resp.json()
        assert "ancestry_coverage" not in body


G1_A1_BASE_INPUT = {
    "gene": "CYP2D6",
    "genotype_input": "*4/*4",
    "target_drug": "codeine",
    "active_medications": [],
}


# ===========================================================================
# Invalid ancestry → existing invalid_input behavior (§6.3, Rule #8)
# ===========================================================================


class TestInvalidAncestryInput:
    """§6.3: server-side whitelist validation, never silently coerced."""

    def test_whitespace_is_stripped_before_exact_match(self):
        # Documented behavior: strip() then exact match (not an error case).
        assert validate_ancestry_input(" South Asian ") == "South Asian"

    @pytest.mark.parametrize(
        "bad_label",
        [
            "southern asian",      # fuzzy/case variants — reject, never coerce
            "EUROPEAN",            # case must not be silently normalized
            "Central/South Asian", # a SEED label, not a canonical input label
            "Hispanic/Latino",     # not in the §6.3 vocabulary
            "",                    # empty string
            "   ",                 # whitespace-only
            "Asian",               # seed aggregate, not a canonical input
            "Central\u2013South Asian",  # lookalike dash — not the vocabulary
        ],
    )
    def test_invalid_labels_raise(self, bad_label):
        from app.services.ancestry_coverage import AncestryInputError

        with pytest.raises(AncestryInputError):
            validate_ancestry_input(bad_label)

    @pytest.mark.parametrize(
        "bad_label",
        ["Central/South Asian", "EUROPEAN", "Asian", "Hispanic/Latino"],
    )
    def test_invalid_label_http_invalid_input(self, client, bad_label):
        payload = dict(G1_A1_BASE_INPUT, self_reported_ancestry=bad_label)
        resp = client.post("/api/v1/recommend", json=payload)
        assert resp.status_code == 400
        body = resp.json()
        assert body["error"] == "invalid_input"
        assert "self_reported_ancestry" in body["message"]
        # No clinical data leaks on a rejected request.
        assert "recommendation" not in body
        assert "genetic_phenotype" not in body

    def test_unknown_ancestry_is_never_mapped_to_no_data_silently(self):
        """
        An out-of-vocabulary label must be REJECTED, not quietly turned into
        a no_data disclosure (that would silently coerce arbitrary strings).
        """
        from app.services.ancestry_coverage import AncestryInputError

        with pytest.raises(AncestryInputError):
            evaluate_ancestry_coverage(
                gene="CYP2D6", diplotype_str="*4/*4",
                ancestry_input="Martian",
            )


# ===========================================================================
# §6.3 label-matching table — no new biological-equivalence assumptions
# ===========================================================================


class TestLabelMatchingTable:
    """§6.3 mapping table, followed exactly."""

    def test_south_asian_does_not_match_central_south_asian_seed_rows(self):
        """
        Input `South Asian` matches ONLY the `South Asian` seed label. Where
        a gene only carries `Central/South Asian` rows (CYP2C9), the result is
        no_data — NOT a mapped match.
        """
        coverage = evaluate_ancestry_coverage(
            gene="CYP2C9", diplotype_str="*2/*2", ancestry_input="South Asian"
        )
        assert coverage.status == "no_data"
        assert coverage.matched_row_ids == []
        assert coverage.unresolved_alleles == ["*2"]

    def test_south_asian_matches_south_asian_seed_rows(self):
        """CYP2C19 *2 has a `South Asian` seed row → it is matched (sparse)."""
        coverage = evaluate_ancestry_coverage(
            gene="CYP2C19", diplotype_str="*2/*2", ancestry_input="South Asian"
        )
        assert coverage.status == "sparse"  # is_data_sparse=true on that row
        assert coverage.matched_row_ids == ["6"]  # (CYP2C19, *2, South Asian)

    def test_southeast_asian_matches_aggregate_label_only(self):
        """
        `Southeast Asian` matches the source-defined aggregate
        `East/Southeast Asian` (label containment, not a biological claim).
        """
        coverage = evaluate_ancestry_coverage(
            gene="CYP2C19", diplotype_str="*2/*2",
            ancestry_input="Southeast Asian",
        )
        assert coverage.status == "covered"  # aggregate row: is_data_sparse=false
        assert coverage.matched_row_ids == ["7"]  # (CYP2C19, *2, East/SE Asian)

    def test_african_and_sub_saharan_african_remain_distinct(self):
        """
        §6.3: `Sub-Saharan African` and `African` remain distinct labels —
        their citations describe different populations.
        """
        # CYP2D6 *4 has a Sub-Saharan African row but no African row.
        ssa = evaluate_ancestry_coverage(
            gene="CYP2D6", diplotype_str="*4/*4",
            ancestry_input="Sub-Saharan African",
        )
        assert ssa.status == "sparse"
        assert ssa.matched_row_ids == ["4"]

        african = evaluate_ancestry_coverage(
            gene="CYP2D6", diplotype_str="*4/*4", ancestry_input="African"
        )
        assert african.status == "no_data"
        assert african.matched_row_ids == []
        assert african.unresolved_alleles == ["*4"]


# ===========================================================================
# §6.4 diplotype → allele decomposition
# ===========================================================================


class TestDiplotypeDecomposition:
    """§6.4 decomposition table, followed exactly."""

    def test_ordinary_diplotypes(self):
        assert decompose_diplotype("*1/*4") == ["*1", "*4"]
        assert decompose_diplotype("*4/*4") == ["*4"]  # de-duplicated

    def test_copy_number_multiplier(self):
        assert decompose_diplotype("*2x2/*10") == ["*2", "*10"]
        assert decompose_diplotype("*41x3/*4") == ["*41", "*4"]

    def test_unknown_copy_number_multiplier(self):
        # `*1/*1xN` → [*1, *1] → de-duplicate → [*1] for coverage purposes.
        assert decompose_diplotype("*1/*1xN") == ["*1"]

    def test_deletion_allele_treated_as_named_allele(self):
        # *5 is kept as a named allele; the seed has no row for it → no_data.
        assert decompose_diplotype("*1/*5") == ["*1", "*5"]
        coverage = evaluate_ancestry_coverage(
            gene="CYP2D6", diplotype_str="*1/*5", ancestry_input="European"
        )
        assert coverage.status == "no_data"
        assert coverage.matched_row_ids == []

    def test_xN_only_and_malformed_tokens_do_not_crash(self):
        # Defensive: a bare 'xN' token strips to empty-safe base handling.
        assert decompose_diplotype("*4/*4") == ["*4"]
        # Multiplier regex is anchored to a non-empty base; a bare 'x2' has no
        # star-allele base and is passed through as its own (unmatched) token.
        assert decompose_diplotype("x2/*4") == ["x2", "*4"]

    def test_ultrarapid_range_diplotypes_decompose(self):
        # Seed ultrarapid rows: *1/*1xN and *1/*2xN.
        assert decompose_diplotype("*1/*1xN") == ["*1"]
        assert decompose_diplotype("*1/*2xN") == ["*1", "*2"]

    def test_decomposed_alleles_drive_the_lookup(self):
        """
        End-to-end: *2x2/*10 + European — seed has CYP2D6 rows for *4 only,
        so both constituents are unresolved → no_data (never partially
        covered).
        """
        diplotype = call_diplotype("CYP2D6", "*2x2/*10")
        assert diplotype.found is True
        coverage = evaluate_ancestry_coverage(
            gene="CYP2D6", diplotype_str=diplotype.diplotype,
            ancestry_input="European",
        )
        assert coverage.status == "no_data"
        assert sorted(coverage.unresolved_alleles) == ["*10", "*2"]


# ===========================================================================
# Disclosure-only invariants — the disclosure never blocks and never alters
# ===========================================================================


class TestDisclosureOnlyInvariants:
    """§6.2: additive-only, never hard-blocking, never altering clinical output."""

    def test_ambiguous_diplotype_with_ancestry_still_hard_blocks(self):
        """
        The ancestry feature must not un-block an indeterminate diplotype —
        G5 hard-block takes precedence; no 200 response is produced.
        """
        payload = {
            "gene": "CYP2D6",
            "genotype_input": "*1/*22",
            "target_drug": "codeine",
            "active_medications": [],
            "self_reported_ancestry": "European",
        }
        with TestClient(app) as c:
            resp = c.post("/api/v1/recommend", json=payload)
        assert resp.status_code == 422
        assert resp.json()["recommendation_action"] == "no_recommendation"

    def test_wordings_are_untouched_constants(self):
        """The sanctioned strings must match the spec character-for-character."""
        assert WORDING_COVERED == (
            "Reference allele frequency data for this ancestry group are "
            "available for all alleles in this diplotype."
        )
        assert WORDING_SPARSE == (
            "Reference allele frequency data for this diplotype is sparse "
            "for the selected ancestry group. Interpret with caution."
        )
        assert WORDING_NO_DATA == (
            "No matching ancestry-frequency reference data are available for "
            "this allele/ancestry combination, so ancestry-based evidence "
            "coverage cannot be assessed for this result."
        )

    def test_frequency_values_are_never_returned(self):
        """Disclosure-only: no frequency values appear in any output field."""
        coverage = evaluate_ancestry_coverage(
            gene="CYP2D6", diplotype_str="*4/*4", ancestry_input="European"
        )
        blob = "\n".join(coverage.detail + coverage.reasoning_entries)
        assert "18" not in blob  # the European *4 frequency range (18-22)
        assert coverage.detail == [WORDING_COVERED]
        # The seed citation itself embeds "reports 18% average in European
        # subjects; ... CSV frequency_percent: 18-22", so it must NOT be
        # echoed into the trace either — a population frequency beside an
        # individual's genotype is the inference §6.3 forbids.
        assert "Gaedigk" not in blob
        assert "%" not in blob

    def test_ancestry_trace_entry_identifies_the_row_it_cited(self):
        """The trace must say WHICH allele and group the cited row describes.

        A bare row id is not auditable: a reader cannot tell whether that row
        belongs to this allele, this ancestry group, or neither.
        """
        coverage = evaluate_ancestry_coverage(
            gene="CYP2D6", diplotype_str="*4/*4", ancestry_input="East Asian"
        )
        assert len(coverage.reasoning_entries) == 1
        entry = coverage.reasoning_entries[0]
        assert entry.startswith("ancestry flag:")
        assert "ancestry_allele_frequency row id: 3" in entry
        assert "gene=CYP2D6" in entry
        assert "allele=*4" in entry
        assert "ancestry_group=East Asian" in entry
        assert "is_data_sparse=true" in entry
        assert "source_class=ancestry_frequency_literature" in entry

    def test_unresolved_allele_entry_names_the_absence(self):
        """A missing row is disclosed as an absence — no row id is invented."""
        coverage = evaluate_ancestry_coverage(
            gene="CYP2D6", diplotype_str="*5/*5", ancestry_input="European"
        )
        assert coverage.status == "no_data"
        assert coverage.matched_row_ids == []
        assert coverage.unresolved_alleles == ["*5"]
        joined = "\n".join(coverage.reasoning_entries)
        assert "no ancestry_allele_frequency row" in joined
        assert "allele=*5" in joined
        assert "no frequency invented" in joined
        # No row id may be fabricated for the allele that has no row.
        assert "row id:" not in joined

    def test_source_class_travels_with_every_ancestry_entry(self):
        """Every ancestry entry states its epistemic-weight class (§6.6)."""
        for diplotype in ("*4/*4", "*5/*5", "*1/*4"):
            coverage = evaluate_ancestry_coverage(
                gene="CYP2D6", diplotype_str=diplotype, ancestry_input="European"
            )
            assert coverage.reasoning_entries, diplotype
            for entry in coverage.reasoning_entries:
                assert entry.startswith("ancestry flag:"), entry
                assert "source_class=ancestry_frequency_literature" in entry, entry
