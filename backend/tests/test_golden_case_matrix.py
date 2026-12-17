"""
GOLDEN_CASES.md coverage matrix + the end-to-end cases that had no test
(Prompt 6 — complete golden-case coverage & clinical logic gap closure).

Why this module exists
----------------------
`backend/tests/GOLDEN_CASES.md` references 16 case ids: G1-G12 and A1-A4.
Before this module, 11 of them had vectors *and* tests (G1-G5, G10, G12 in
`test_golden_cases.py`; A1-A4 in `test_ancestry_coverage.py`). The remaining
five (G6, G7, G8, G9, G11) were referenced by the spec but never executed.

This module closes that gap **without inventing a single clinical value**:

* **G6/G7** (CYP2C19 + clopidogrel, indication-dependent). The spec's
  "Out of Scope" note blocked these on "the `indication` field being wired
  through the API". That blocker is resolved (addendum §3 is implemented and
  `POST /recommend` enforces it), so the behaviour those cases exercise is
  now verifiable. The spec never defines their expected strings, and the
  spec's own header forbids inventing scenarios — so every expected value
  below is **read from `supabase/seed-data/cpic_guidelines.csv` at test
  time** and the tests assert that the API returns that sourced row
  verbatim, for the exact `(phenotype, indication)` branch, and refuses
  (404 `unsupported_combination`) for every combination the reference table
  does not source. Nothing here can drift from the authoritative data.

* **G8/G9** (warfarin). BLOCKED, and the block is real rather than assumed:
  `GOLDEN_CASES.md` defines no vectors for them, `DATA_MODEL_ADDENDUM.md` §5
  scopes warfarin to a separate module that does not exist, and no gene in
  the reference whitelist can reach a warfarin dose. The tests here pin that
  safety property (no warfarin request can yield a dosing output) and pin the
  faithfulness of the authoritative dataset that is waiting to be wired.

* **G11** (CYP2D6 genotype + warfarin → `unsupported_combination`). The spec
  calls this optional ("can technically be implemented now"); it is now
  covered, including the no-approximation property.

The matrix-completeness tests make the above falsifiable: if a future phase
adds vectors for G6-G9 to `GOLDEN_CASES.md`, `test_...` fails and forces the
case to be wired up instead of staying silently BLOCKED.

All cases run end-to-end (HTTP) against the canonical CSV seed files — no
live Supabase.
"""
from __future__ import annotations

import csv
import os
import re
import sys
from itertools import product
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
_SEED_DIR = _REPO_ROOT / "supabase" / "seed-data"

for _env_var, _csv_name in [
    ("VEDA_STAR_ALLELES_CSV", "star_alleles.csv"),
    ("VEDA_ENZYME_INTERACTIONS_CSV", "enzyme_interactions.csv"),
    ("VEDA_CPIC_GUIDELINES_CSV", "cpic_guidelines.csv"),
]:
    os.environ.setdefault(_env_var, str(_SEED_DIR / _csv_name))

import pytest
from fastapi.testclient import TestClient

from app.main import app

import app.services.diplotype_caller as _diplotype_svc
import app.services.phenoconversion_engine as _pheno_svc
import app.services.recommendation_composer as _composer_svc

_diplotype_svc._REFERENCE_CACHE = None
_pheno_svc.reset_caches()
_composer_svc.reset_guideline_cache()

from app.services.diplotype_caller import known_genes  # noqa: E402

_GOLDEN_MD = _TESTS_DIR / "GOLDEN_CASES.md"


@pytest.fixture(scope="module")
def client() -> TestClient:
    """HTTP test client for the FastAPI app."""
    return TestClient(app)


def _seed_rows(filename: str) -> list[dict]:
    """Reference rows for a seed CSV, with '#' comment lines skipped.

    The seed files carry authoritative provenance comments; `csv.DictReader`
    would otherwise see them as a ragged header row.
    """
    with open(_SEED_DIR / filename, newline="", encoding="utf-8") as fh:
        return list(
            csv.DictReader(line for line in fh if not line.startswith("#"))
        )


def _clopidogrel_rows() -> list[dict]:
    return [r for r in _seed_rows("cpic_guidelines.csv") if r["drug_name"] == "clopidogrel"]


def _warfarin_tables() -> tuple[list[dict], list[dict]]:
    """(Table A = FDA label dose ranges, Table B = DPWG percent reductions).

    `warfarin_dosing_table.csv` holds two tables with *different* headers in
    one file, so a single `csv.DictReader` pass would map Table B's values
    onto Table A's column names. Each table is parsed under its own header.
    """
    lines = [
        line
        for line in (_SEED_DIR / "warfarin_dosing_table.csv")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip() and not line.startswith("#")
    ]
    tables: dict[str, list[dict]] = {}
    current: str | None = None
    header: list[str] | None = None
    for row in csv.reader(lines):
        if not row or not any(cell.strip() for cell in row):
            continue
        if row[0].strip() in {"vkorc1_genotype", "gene"}:
            current = "A" if row[0].strip() == "vkorc1_genotype" else "B"
            header = [cell.strip() for cell in row]
            tables.setdefault(current, [])
            continue
        assert current is not None and header is not None, "row before any header"
        tables[current].append(dict(zip(header, row)))
    return tables.get("A", []), tables.get("B", [])


def _unambiguous_diplotype_by_phenotype(gene: str) -> dict:
    """gene + metabolizer_phenotype → an unambiguous sourced diplotype.

    Derived from `star_alleles.csv`; an ambiguous row (candidate set) is not a
    valid key for a single-branch assertion, so it is skipped.
    """
    mapping: dict = {}
    for row in _seed_rows("star_alleles.csv"):
        if row["gene"] != gene:
            continue
        if row["is_ambiguous"].strip().lower() == "true":
            continue
        mapping.setdefault(row["metabolizer_phenotype"], row["diplotype"])
    return mapping


def _recommend(client: TestClient, **payload):
    return client.post("/api/v1/recommend", json=payload)


# ===========================================================================
# Case matrix — no case may be silently omitted
# ===========================================================================

#: Case id → the test module that actually executes that case.
CASE_OWNERS = {
    "G1": "test_golden_cases.py",
    "G2": "test_golden_cases.py",
    "G3": "test_golden_cases.py",
    "G4": "test_golden_cases.py",
    "G5": "test_golden_cases.py",
    "G6": "test_golden_case_matrix.py",
    "G7": "test_golden_case_matrix.py",
    "G8": "test_golden_case_matrix.py",
    "G9": "test_golden_case_matrix.py",
    "G10": "test_golden_cases.py",
    "G11": "test_golden_case_matrix.py",
    "G12": "test_golden_cases.py",
    "A1": "test_ancestry_coverage.py",
    "A2": "test_ancestry_coverage.py",
    "A3": "test_ancestry_coverage.py",
    "A4": "test_ancestry_coverage.py",
}

#: Cases whose spec section states expected outputs (either as an
#: "**Expected output:**" block or an inline "Expected:" line — G10 uses the
#: latter).
DEFINED_VECTOR_CASES = {"G1", "G2", "G3", "G4", "G5", "G10", "G12", "A1", "A2", "A3", "A4"}

_SPEC_VECTOR_MARKERS = (
    re.compile(r"\*\*Expected output:\*\*"),
    re.compile(r"^Expected:", re.M),
)

#: Cases the spec references but never defines expected outputs for.
UNDEFINED_VECTOR_CASES = {"G6", "G7", "G8", "G9", "G11"}


class TestGoldenCaseMatrixCompleteness:
    """Every case id in GOLDEN_CASES.md is owned by exactly one test module."""

    def _spec_text(self) -> str:
        return _GOLDEN_MD.read_text(encoding="utf-8")

    def test_spec_references_exactly_the_owned_case_ids(self):
        referenced = set(re.findall(r"\b([GA]\d{1,2})\b", self._spec_text()))
        assert referenced, "no case ids found in GOLDEN_CASES.md"
        assert referenced == set(CASE_OWNERS), (
            "GOLDEN_CASES.md and the case-ownership matrix disagree: "
            f"only in spec={sorted(referenced - set(CASE_OWNERS))}, "
            f"only in matrix={sorted(set(CASE_OWNERS) - referenced)}"
        )

    @pytest.mark.parametrize("case_id,module", sorted(CASE_OWNERS.items()))
    def test_owned_case_id_literally_appears_in_its_module(self, case_id, module):
        """Coverage is claimed only when the module's source names the case."""
        text = (_TESTS_DIR / module).read_text(encoding="utf-8")
        assert re.search(rf"\b{case_id}\b", text), (
            f"{case_id} is mapped to {module}, but that module never "
            f"mentions it — the case is not actually executed"
        )

    def test_defined_vector_cases_match_the_spec_sections(self):
        """The DEFINED/UNDEFINED split is derived from the spec, not assumed.

        A case counts as defined only when its `## <id> —` section states
        expected outputs. If a future phase adds vectors for G6-G9, this fails
        and the case must be wired up rather than left silently BLOCKED.
        """
        text = self._spec_text()
        sections = re.split(r"^## ", text, flags=re.M)[1:]
        defined = set()
        for section in sections:
            heading_id = re.match(r"([GA]\d{1,2})\b", section)
            if heading_id and any(m.search(section) for m in _SPEC_VECTOR_MARKERS):
                defined.add(heading_id.group(1))
        assert defined == DEFINED_VECTOR_CASES
        assert set(CASE_OWNERS) - defined == UNDEFINED_VECTOR_CASES

    def test_every_case_has_a_nonempty_owner_module(self):
        for module in set(CASE_OWNERS.values()):
            path = _TESTS_DIR / module
            assert path.exists(), f"owner module {module} does not exist"
            assert "class Test" in path.read_text(encoding="utf-8")


# ===========================================================================
# G6 / G7 — CYP2C19 + clopidogrel, indication-dependent branches
# ===========================================================================
#
# GOLDEN_CASES.md names G6/G7 as "CYP2C19 + clopidogrel cases" and states the
# behaviours they must exercise: "required indication, missing indication,
# correct guideline branch, phenotype branch, medication context, ambiguity,
# unsupported combinations". It does not define their expected strings, so
# every expectation below is read from the seed table at run time.


class TestG6G7ClopidogrelIndicationBranches:
    """G6/G7 — the indication-dependent guideline branches."""

    def test_missing_indication_is_an_explicit_422_never_a_silent_default(self, client):
        """A pair with indication-specific branches must not default to ACS/PCI."""
        resp = _recommend(
            client,
            gene="CYP2C19",
            genotype_input="*2/*2",
            target_drug="clopidogrel",
            active_medications=[],
        )
        assert resp.status_code == 422
        body = resp.json()
        assert body["error"] == "indication_required"
        # No clinical value is asserted: no phenotype, no dose, no branch text.
        assert body.get("recommendation") is None
        assert body.get("effective_phenotype") is None
        for row in _clopidogrel_rows():
            assert row["recommendation"] not in resp.text

    def test_indication_is_required_only_for_pairs_with_branches(self, client):
        """CYP2D6 + codeine carries one sourced indication, so it needs none."""
        assert _recommend(
            client, gene="CYP2D6", genotype_input="*1/*1",
            target_drug="codeine", active_medications=[],
        ).status_code == 200

    def test_every_sourced_branch_is_returned_verbatim(self, client):
        """Each seeded (phenotype, indication) row is surfaced exactly.

        The expectation is the CSV row itself, so a fabricated or
        neighbouring-branch recommendation fails this test.
        """
        diplotype_for = _unambiguous_diplotype_by_phenotype("CYP2C19")
        rows = _clopidogrel_rows()
        assert rows, "seed table no longer sources clopidogrel"
        for row in rows:
            phenotype = row["metabolizer_phenotype"]
            assert phenotype in diplotype_for, (
                f"no unambiguous CYP2C19 diplotype sources phenotype "
                f"{phenotype!r}"
            )
            resp = _recommend(
                client,
                gene="CYP2C19",
                genotype_input=diplotype_for[phenotype],
                target_drug="clopidogrel",
                active_medications=[],
                indication=row["indication"],
            )
            assert resp.status_code == 200, (
                f"{phenotype} + {row['indication']} should resolve to the "
                f"sourced row but returned {resp.status_code}: {resp.text[:200]}"
            )
            body = resp.json()
            assert body["recommendation"] == row["recommendation"]
            assert body["evidence_level"] == row["evidence_level"]
            assert body["genetic_phenotype"] == phenotype
            assert body["effective_phenotype"] == phenotype
            assert body["phenoconversion_applied"] is False
            assert body["contributing_edges"] == []
            # Rule #3 — the trace cites the branch row actually selected.
            assert any(
                row["source_citation"] in entry for entry in body["reasoning_path"]
            ), f"trace does not cite the selected row for {phenotype}/{row['indication']}"

    def test_same_phenotype_different_indication_selects_different_branch(self, client):
        """The indication is a real lookup dimension, not decoration.

        G7-type behaviour: one genotype, three indications, three sourced
        rows. The intermediate phenotype is used because CPIC 2022 sources a
        *distinct* recommendation for each of the three indication families
        here (Table 2 ACS/PCI avoids standard dose; Table 2 non-ACS non-PCI
        makes no recommendation; Table 3 neurovascular recommends a different
        P2Y12 inhibitor) - so branch defaulting is impossible to hide.
        """
        rows = {
            r["indication"]: r
            for r in _clopidogrel_rows()
            if r["metabolizer_phenotype"] == "intermediate"
        }
        assert len(rows) == 3, "seed no longer carries three intermediate branches"
        texts = set()
        for indication, row in rows.items():
            body = _recommend(
                client, gene="CYP2C19", genotype_input="*1/*2",
                target_drug="clopidogrel", active_medications=[],
                indication=indication,
            ).json()
            assert body["recommendation"] == row["recommendation"]
            texts.add(body["recommendation"])
        assert len(texts) == len(rows), (
            "two distinct sourced indications produced the same "
            "recommendation text — the branch is being defaulted"
        )

    def test_unsourced_combinations_are_unsupported_never_approximated(self, client):
        """Every (phenotype, indication) pair the table does not source → 404.

        This is the no-cheating property for the clopidogrel matrix: a missing
        branch must never be filled from a neighbouring row.
        """
        diplotype_for = _unambiguous_diplotype_by_phenotype("CYP2C19")
        rows = _clopidogrel_rows()
        sourced = {(r["metabolizer_phenotype"], r["indication"]) for r in rows}
        phenotypes = sorted({r["metabolizer_phenotype"] for r in rows})
        # CPIC 2022 Table 2 + Table 3 complete the matrix, so every
        # (phenotype, sourced indication) pair now resolves. The unsourced
        # dimension is therefore an indication that is NOT sourced at all -
        # including "other cardiovascular", the non-CPIC (UK CERSI) branch
        # this project deliberately removed rather than keep.
        indications = sorted({r["indication"] for r in rows}) + [
            "other cardiovascular",
            "not-a-sourced-indication",
        ]
        for unsourced_indication in indications:
            if unsourced_indication in {r["indication"] for r in rows}:
                continue
            assert not any(
                (p, unsourced_indication) in sourced for p in phenotypes
            )
        checked = 0
        for phenotype, indication in product(phenotypes, indications):
            if (phenotype, indication) in sourced:
                continue
            resp = _recommend(
                client, gene="CYP2C19",
                genotype_input=diplotype_for[phenotype],
                target_drug="clopidogrel", active_medications=[],
                indication=indication,
            )
            assert resp.status_code == 404, (
                f"unsourced {phenotype}/{indication} returned "
                f"{resp.status_code} instead of unsupported"
            )
            body = resp.json()
            assert body["error"] == "unsupported_combination"
            assert body.get("recommendation") is None
            for sourced_row in rows:
                assert sourced_row["recommendation"] not in resp.text
            checked += 1
        assert checked > 0, "no unsourced combination existed to check"

    def test_unknown_indication_is_unsupported_not_reinterpreted(self, client):
        resp = _recommend(
            client, gene="CYP2C19", genotype_input="*2/*2",
            target_drug="clopidogrel", active_medications=[],
            indication="not-a-sourced-indication",
        )
        assert resp.status_code == 404
        assert resp.json()["error"] == "unsupported_combination"

    def test_medication_context_is_disclosed_without_a_phenotype_shift(self, client):
        """CYP2C19 carries no CPIC phenoconversion algorithm in the seed.

        An inhibitor must therefore be reviewed (warning) but must never
        silently move the phenotype or the selected branch.
        """
        baseline = _recommend(
            client, gene="CYP2C19", genotype_input="*1/*1",
            target_drug="clopidogrel", active_medications=[],
            indication="ACS/PCI",
        ).json()
        for med in ("omeprazole", "fluvoxamine", "esomeprazole"):
            body = _recommend(
                client, gene="CYP2C19", genotype_input="*1/*1",
                target_drug="clopidogrel", active_medications=[med],
                indication="ACS/PCI",
            ).json()
            assert body["effective_phenotype"] == body["genetic_phenotype"] == "normal"
            assert body["phenoconversion_applied"] is False
            assert body["contributing_edges"] == []
            assert body["recommendation"] == baseline["recommendation"]
            assert any(med in w for w in body["interaction_warnings"]), (
                f"{med} interacts with the queried gene but was not disclosed"
            )
            assert any("CYP2C19" in w for w in body["interaction_warnings"])

    def test_provisional_candidate_set_is_presented_and_disclosed(self, client):
        """CYP2C19 *2/*17 is a candidate_set case in the seed data."""
        resp = _recommend(
            client, gene="CYP2C19", genotype_input="*2/*17",
            target_drug="clopidogrel", active_medications=[],
            indication="ACS/PCI",
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["is_ambiguous"] is True
        assert body["ambiguity"]["candidate_diplotypes"] == ["*2/*17"]
        assert body["ambiguity"]["candidate_phenotypes"] == ["intermediate (provisional)"]
        assert body["recommendation_action"] == "present_candidates_for_clinical_review"
        # The provisional status is disclosed, not flattened to a settled band.
        asserted = " ".join(body["reasoning_path"]) + " ".join(
            str(s) for s in body["evidence_sources"]
        )
        assert "provisional" in asserted.lower()

    def test_sourced_declination_is_not_reported_as_a_provided_recommendation(self, client):
        """A row whose sourced evidence_level is `No recommendation` declines.

        The structured `recommendation_action` must not claim a recommendation
        was provided while the selected row says otherwise. The sourced text
        and evidence_level still travel unchanged.
        """
        declinations = [
            r for r in _clopidogrel_rows()
            if r["evidence_level"].strip().lower() == "no recommendation"
        ]
        assert declinations, "seed no longer carries a declination branch"
        diplotype_for = _unambiguous_diplotype_by_phenotype("CYP2C19")
        for row in declinations:
            body = _recommend(
                client, gene="CYP2C19",
                genotype_input=diplotype_for[row["metabolizer_phenotype"]],
                target_drug="clopidogrel", active_medications=[],
                indication=row["indication"],
            ).json()
            assert body["evidence_level"] == row["evidence_level"]
            assert body["recommendation"] == row["recommendation"]
            assert body["recommendation_action"] == "no_recommendation"

    def test_provided_branches_keep_the_provided_action(self, client):
        """Guard against over-broad declination handling."""
        provided = [
            r for r in _clopidogrel_rows()
            if r["evidence_level"].strip().lower() != "no recommendation"
        ]
        assert provided
        diplotype_for = _unambiguous_diplotype_by_phenotype("CYP2C19")
        for row in provided:
            body = _recommend(
                client, gene="CYP2C19",
                genotype_input=diplotype_for[row["metabolizer_phenotype"]],
                target_drug="clopidogrel", active_medications=[],
                indication=row["indication"],
            ).json()
            assert body["recommendation_action"] == "recommendation_provided"


# ===========================================================================
# G8 / G9 — warfarin: BLOCKED, and provably unable to fabricate a dose
# ===========================================================================


class TestG8G9WarfarinBlocked:
    """G8/G9 — no warfarin dosing output may be fabricated.

    `DATA_MODEL_ADDENDUM.md` §5 scopes warfarin (two-gene CYP2C9 × VKORC1, a
    separate dosing module) out of this phase, and `GOLDEN_CASES.md` defines no
    vectors for G8/G9. These tests pin the safety property that makes the
    block safe rather than merely absent.
    """

    def test_the_authoritative_warfarin_dataset_is_intact(self):
        """The dataset is present and faithfully attributed (no CPIC mislabel).

        Row counts and `source_class` values are asserted so a future edit
        that fabricates or reattributes a dose fails here.
        """
        table_a, table_b = _warfarin_tables()
        assert len(table_a) == 19, "Table A (FDA label) row count changed"
        assert len(
            [r for r in table_b if r["gene"] == "CYP2C9"]
        ) == 5, "Table B (DPWG, CYP2C9) row count changed"
        assert len([r for r in table_b if r["gene"] == "VKORC1"]) == 2
        assert {r["source_class"] for r in table_a} == {"fda_label"}
        assert {r["source_class"] for r in table_b} == {"dpwg_guideline"}, (
            "warfarin table is attributed to a source it does not come from"
        )
        assert all(r["source_citation"].strip() for r in table_a + table_b)

    def test_no_warfarin_request_can_yield_a_dosing_output(self, client):
        """Every gene in the whitelist × warfarin is refused, with no dose text."""
        table_a, _ = _warfarin_tables()
        dose_ranges = {
            r["recommended_initial_dose_mg_per_day"] for r in table_a
        }
        assert dose_ranges, "warfarin table carries no dose values"
        for gene in sorted(known_genes()):
            # Any diplotype: an unsupported gene/diplotype is refused before
            # the guideline lookup, so the genotype value is not the subject.
            resp = _recommend(
                client, gene=gene, genotype_input="*1/*1",
                target_drug="warfarin", active_medications=[],
            )
            assert resp.status_code >= 400, (
                f"{gene} + warfarin produced {resp.status_code} — warfarin "
                f"dosing is not implemented and must not be fabricated"
            )
            assert resp.json()["error"] in {
                "unsupported_combination",
                "invalid_input",
            }
            for token in dose_ranges:
                assert token not in resp.text, (
                    f"warfarin dose range {token!r} leaked into a refusal body"
                )
            assert "mg" not in resp.text.lower()

    def test_warfarin_never_appears_as_an_unsourced_recommendation_text(self, client):
        resp = _recommend(
            client, gene="CYP2C9", genotype_input="*1/*1",
            target_drug="warfarin", active_medications=[],
        )
        assert resp.status_code == 404
        body = resp.json()
        assert body["error"] == "unsupported_combination"
        assert "recommendation" not in body
        assert "effective_phenotype" not in body
        assert "mg/day" not in resp.text


# ===========================================================================
# G11 — CYP2D6 genotype + warfarin → unsupported_combination
# ===========================================================================


class TestG11CYP2D6WarfarinUnsupported:
    """G11 — an out-of-scope gene-drug pair is refused, never approximated."""

    @pytest.mark.parametrize("genotype", ["*1/*1", "*4/*4", "*1/*10", "*1/*1xN"])
    def test_g11_returns_unsupported_combination(self, client, genotype):
        resp = _recommend(
            client, gene="CYP2D6", genotype_input=genotype,
            target_drug="warfarin", active_medications=[],
        )
        assert resp.status_code == 404
        body = resp.json()
        assert body["error"] == "unsupported_combination"
        assert body["gene"] == "CYP2D6"
        assert body["target_drug"] == "warfarin"
        assert "recommendation" not in body

    def test_g11_is_not_approximated_from_a_similar_pair(self, client):
        """Switching only the target drug must not leak the other pair's text."""
        codeine = _recommend(
            client, gene="CYP2D6", genotype_input="*1/*1",
            target_drug="codeine", active_medications=[],
        )
        assert codeine.status_code == 200
        codeine_text = codeine.json()["recommendation"]
        assert codeine_text

        warfarin = _recommend(
            client, gene="CYP2D6", genotype_input="*1/*1",
            target_drug="warfarin", active_medications=[],
        )
        assert warfarin.status_code == 404
        assert codeine_text not in warfarin.text
        assert "codeine" not in warfarin.text.lower()
