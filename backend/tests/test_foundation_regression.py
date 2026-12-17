"""
Regression tests for foundational defects found and fixed during the
foundation audit (Prompt 1). Each test class documents the defect, the
authoritative source that justifies the fix, and the expected behavior.

Defects covered:

  D1 — cpic_guideline lookup silently overwrote per-indication branches:
       a single (gene, drug, phenotype) key made the last-seeded CSV row win,
       so the sourced "No recommendation." branch (CYP2C19 clopidogrel
       ultrarapid, non-ACS/non-PCI) was unreachable. Fix: indication-aware
       lookup + DATA_MODEL_ADDENDUM.md §3 indication_required contract.

  D2 — star_allele_reference stored CYP2D6 *1/*22 as
       metabolizer_phenotype='intermediate' — a fabricated value not present
       in the authoritative CSV (which says indeterminate, hard-block).
       Fix: migration rewritten; verify_seed.py enforces 'indeterminate'.

  D3 — migration dropped sourced CSV columns (activity_score, candidate
       sets, indication, source_class, phenotype_shift_rule) and ALL 26
       warfarin_dosing_table rows. Fix: migration is now a 1:1 mirror;
       verify_seed.py (mutation-tested) proves it.

  D4 — candidate_set ambiguity (CYP2C19 *2/*17 provisional) produced a
       response indistinguishable from a confident call. Fix: structured
       ambiguity travels with the 200 + present_candidates_for_clinical_review
       action (addendum §1; hard-block remains for indeterminate/G5).

  D5 — invalid gene/medication/phenotype strings were treated as "no
       interaction row" instead of being rejected. Fix: server-side
       whitelists derived from the reference tables (AGENTS.md Rule #8).

  D6 — malformed request bodies leaked pydantic field paths via FastAPI's
       default 422 handler. Fix: generic non-leaking error body
       (API_SPEC.md error-handling rules).

All tests run offline against the canonical CSV seed files.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Path setup + canonical CSV env (same convention as the other test files)
# ---------------------------------------------------------------------------
_TESTS_DIR = Path(__file__).resolve().parent
_BACKEND_DIR = _TESTS_DIR.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

_REPO_ROOT = _BACKEND_DIR.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
for _env_var, _csv_name in [
    ("VEDA_STAR_ALLELES_CSV", "star_alleles.csv"),
    ("VEDA_ENZYME_INTERACTIONS_CSV", "enzyme_interactions.csv"),
    ("VEDA_CPIC_GUIDELINES_CSV", "cpic_guidelines.csv"),
    ("VEDA_ANCESTRY_FREQUENCIES_CSV", "ancestry_frequencies.csv"),
    ("VEDA_KNOWN_CONFLICTS_CSV", "known_conflicts.csv"),
]:
    os.environ.setdefault(
        _env_var, str(_REPO_ROOT / "supabase" / "seed-data" / _csv_name)
    )

_SEED_MIGRATION = "20260910000001_seed_reference_data.sql"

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
from app.services.recommendation_composer import (  # noqa: E402
    indication_required,
)


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


# ===========================================================================
# D1 — indication_required contract (DATA_MODEL_ADDENDUM.md §3)
# ===========================================================================

class TestIndicationRequiredContract:
    """§3: required indication missing → 422 indication_required, never a
    silently-defaulted ACS/PCI branch."""

    def test_clopidogrel_pair_requires_indication(self):
        assert indication_required("CYP2C19", "clopidogrel") is True

    def test_codeine_pair_does_not_require_indication(self):
        assert indication_required("CYP2D6", "codeine") is False

    def test_missing_indication_returns_422_indication_required(self, client):
        resp = client.post("/api/v1/recommend", json={
            "gene": "CYP2C19",
            "genotype_input": "*1/*2",
            "target_drug": "clopidogrel",
            "active_medications": [],
        })
        assert resp.status_code == 422
        body = resp.json()
        assert body["error"] == "indication_required"
        # No clinical output of any kind leaks on the error path.
        for field in (
            "recommendation", "genetic_phenotype", "effective_phenotype",
            "evidence_level",
        ):
            assert field not in body

    def test_empty_indication_is_not_silently_defaulted(self, client):
        resp = client.post("/api/v1/recommend", json={
            "gene": "CYP2C19",
            "genotype_input": "*1/*2",
            "target_drug": "clopidogrel",
            "indication": "",
            "active_medications": [],
        })
        assert resp.status_code == 422
        assert resp.json()["error"] == "indication_required"

    def test_non_branch_indication_is_not_defaulted_to_acs_pci(self, client):
        """A sourced-but-different branch must NOT be silently swapped for
        the ACS/PCI recommendation; and an unsourced indication value must
        not resolve to any branch at all (unsupported)."""
        resp = client.post("/api/v1/recommend", json={
            "gene": "CYP2C19",
            "genotype_input": "*1/*2",
            "target_drug": "clopidogrel",
            "indication": "non-ACS/non-PCI",
            "active_medications": [],
        })
        # CPIC 2022 Table 2 sources intermediate + non-ACS/non-PCI as
        # "No recommendation." - the branch exists, so it resolves, and it
        # must never degrade to the ACS/PCI "avoid standard dose" text.
        assert resp.status_code == 200
        body = resp.json()
        assert body["recommendation"] == "No recommendation."
        assert body["evidence_level"] == "No recommendation"
        assert "Avoid standard dose" not in body["recommendation"]

        # An indication CPIC does not source must resolve to nothing at all.
        unsourced = client.post("/api/v1/recommend", json={
            "gene": "CYP2C19",
            "genotype_input": "*1/*2",
            "target_drug": "clopidogrel",
            "indication": "not-a-sourced-indication",
            "active_medications": [],
        })
        assert unsourced.status_code == 404
        assert unsourced.json()["error"] == "unsupported_combination"

    def test_ultrarapid_non_acs_branch_preserved_not_overwritten(self, client):
        """The exact historical corruption: ultrarapid + non-ACS/non-PCI must
        return the sourced 'No recommendation.' row, not the ACS/PCI
        standard-dose text that the old single-key lookup made win."""
        resp = client.post("/api/v1/recommend", json={
            "gene": "CYP2C19",
            "genotype_input": "*17/*17",
            "target_drug": "clopidogrel",
            "indication": "non-ACS/non-PCI",
            "active_medications": [],
        })
        assert resp.status_code == 200
        body = resp.json()
        assert body["recommendation"] == "No recommendation."
        assert body["evidence_level"] == "No recommendation"

    def test_ultrarapid_acs_branch_still_reachable(self, client):
        resp = client.post("/api/v1/recommend", json={
            "gene": "CYP2C19",
            "genotype_input": "*17/*17",
            "target_drug": "clopidogrel",
            "indication": "ACS/PCI",
            "active_medications": [],
        })
        assert resp.status_code == 200
        assert resp.json()["recommendation"] == (
            "If considering clopidogrel, use at standard dose (75 mg/day)."
        )

    def test_indication_follows_through_to_guideline_reasoning(self, client):
        """The composed recommendation must cite the branch row actually
        used (Rule #3), not a different indication's row."""
        resp = client.post("/api/v1/recommend", json={
            "gene": "CYP2C19",
            "genotype_input": "*2/*2",
            "target_drug": "clopidogrel",
            "indication": "ACS/PCI",
            "active_medications": [],
        })
        assert resp.status_code == 200
        joined = "\n".join(resp.json()["reasoning_path"])
        assert "cpic_guideline" in joined
        assert "source_class=cpic_guideline" in joined


# ===========================================================================
# D2 — CYP2D6 *1/*22 must never carry a fabricated standard phenotype
# ===========================================================================

class TestIndeterminateRowNotFabricated:
    """The authoritative CSV says *1/*22 is indeterminate. The migration
    previously stored 'intermediate' — a fabricated value (AGENTS.md Rule
    #1). verify_seed.py now fails on any recurrence; this test pins the
    service-level hard-block that must also hold."""

    def test_service_hard_blocks_on_1_22(self):
        result = call_diplotype("CYP2D6", "*1/*22")
        assert result.is_ambiguous is True
        assert result.ambiguity is not None
        assert result.ambiguity.ambiguity_type == "indeterminate"
        assert result.ambiguity.recommendation_action == "no_recommendation"

    def test_seed_loader_reads_indeterminate_not_intermediate(self):
        """The CSV-backed loader must surface the indeterminate state (never
        a guessed standard band) for *1/*22."""
        result = call_diplotype("CYP2D6", "*1/*22")
        assert result.genetic_phenotype.startswith("indeterminate")
        assert result.genetic_phenotype != "intermediate"


#: The migration that carries the seed INSERTs. Named explicitly rather than
#: globbed: `/supabase/migrations` also holds the baseline schema migration,
#: and `glob()` order is not guaranteed.
_SEED_MIGRATION = "20260910000001_seed_reference_data.sql"


# ===========================================================================
# D3 — seed integrity: the checker itself must be a real check
# ===========================================================================

class TestSeedIntegrityChecker:
    """verify_seed.py must PASS on the current migration and — more
    importantly — actually FAIL when the migration diverges from the CSVs.
    (A checker that cannot fail is a rubber stamp, not a check.)"""


    def test_migration_file_exists_and_is_loaded(self):
        import verify_seed as vs

        sql = vs.load_migration_sql()
        assert "INSERT INTO star_allele_reference" in sql
        assert "INSERT INTO warfarin_dosing_table" in sql

    def test_checker_detects_fabricated_phenotype(self):
        """Re-run of the historical failure mode: storing *1/*22 as
        'intermediate' must be caught, not passed."""
        import tempfile
        import shutil

        import verify_seed as vs

        real_migrations = vs.MIGRATIONS_DIR
        tmp = Path(tempfile.mkdtemp())
        try:
            # Target the seed migration by name: `glob()` order is
            # filesystem-dependent, and the migrations directory now also
            # holds the baseline schema migration (which carries no INSERTs).
            sql_text = (real_migrations / _SEED_MIGRATION).read_text(encoding="utf-8")
            corrupted = sql_text.replace(
                "('CYP2D6', '*1/*22',    'indeterminate'",
                "('CYP2D6', '*1/*22',    'intermediate'",
                1,
            )
            assert corrupted != sql_text, "mutation did not apply"
            (tmp / "20260910000001_seed_reference_data.sql").write_text(
                corrupted, encoding="utf-8"
            )
            vs.MIGRATIONS_DIR = tmp
            vs._failures.clear()
            rc = vs.main()
            assert rc == 1, "checker FAILED to detect the fabricated phenotype"
            assert any("indeterminate" in f or "mismatch" in f for f in vs._failures)
        finally:
            vs.MIGRATIONS_DIR = real_migrations
            vs._failures.clear()
            shutil.rmtree(tmp)

    def test_checker_detects_dropped_source_column(self):
        """Seeding without activity_score_text (the historical drop) must be
        caught as a CSV column with no destination."""
        import tempfile
        import shutil

        import verify_seed as vs

        real_migrations = vs.MIGRATIONS_DIR
        tmp = Path(tempfile.mkdtemp())
        try:
            # Target the seed migration by name: `glob()` order is
            # filesystem-dependent, and the migrations directory now also
            # holds the baseline schema migration (which carries no INSERTs).
            sql_text = (real_migrations / _SEED_MIGRATION).read_text(encoding="utf-8")
            # Replace the 8-column insert with a 7-column one (drop
            # activity_score_text from both the column list and the values).
            corrupted = sql_text.replace(
                "    (gene, diplotype, metabolizer_phenotype, activity_score_text, is_ambiguous,\n     candidate_diplotypes, candidate_phenotypes, source_citation)",
                "    (gene, diplotype, metabolizer_phenotype, is_ambiguous,\n     candidate_diplotypes, candidate_phenotypes, source_citation)",
                1,
            )
            assert corrupted != sql_text, "mutation did not apply"
            # Drop the corresponding value ('2.0', from row 1) — crude but
            # sufficient to exercise column-count/value detection.
            corrupted = corrupted.replace(
                "('CYP2D6', '*1/*1',     'normal',       '2.0',   false, '{}', '{}',",
                "('CYP2D6', '*1/*1',     'normal',       false, '{}', '{}',",
                1,
            )
            (tmp / "20260910000001_seed_reference_data.sql").write_text(
                corrupted, encoding="utf-8"
            )
            vs.MIGRATIONS_DIR = tmp
            vs._failures.clear()
            rc = vs.main()
            assert rc == 1, "checker FAILED to detect the dropped column"
        finally:
            vs.MIGRATIONS_DIR = real_migrations
            vs._failures.clear()
            shutil.rmtree(tmp)

    def test_current_migration_passes_checker(self):
        """The committed migration mirrors every CSV row/column/value 1:1
        (incl. all 26 warfarin rows). Run in-process so no subprocess or
        temp files are involved."""
        import verify_seed as vs

        vs._failures.clear()
        rc = vs.main()
        assert rc == 0, f"seed integrity violations: {vs._failures}"


# ===========================================================================
# D3b — schema and RLS live in committed migrations, not only in the docs
# ===========================================================================

_MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "supabase" / "migrations"
_BASELINE_SCHEMA = _MIGRATIONS_DIR / "20260910000000_baseline_schema.sql"
_SEED_SQL = _MIGRATIONS_DIR / "20260910000001_seed_reference_data.sql"


def _migration_sql() -> str:
    """Every migration file, concatenated in the order Supabase applies them."""
    return "\n".join(
        f.read_text(encoding="utf-8") for f in sorted(_MIGRATIONS_DIR.glob("*.sql"))
    )


def _created_tables(sql: str) -> set[str]:
    import re

    return {
        m.group(1).lower()
        for m in re.finditer(
            r"create\s+table\s+(?:if\s+not\s+exists\s+)?([a-z_][a-z0-9_]*)",
            sql,
            re.IGNORECASE,
        )
    }


class TestSchemaAndRlsAreCommittedMigrations:
    """AGENTS.md Rule #10 (schema changes only via committed migrations) and
    Rule #6 (never bypass RLS).

    Defect this covers: DATABASE_SCHEMA.md documented the baseline tables and
    the RLS policies, but no migration created them — the seed migration
    altered and inserted into tables that only existed if someone had built
    them by hand. A fresh `supabase db push` could not succeed, and the RLS
    policies existed only as prose.

    The acceptance criterion "reference-table reads respect RLS under a
    non-privileged user" needs a live PostgreSQL/Supabase instance, which this
    offline suite does not have. What IS verifiable offline — and is the part
    that actually regresses in code review — is that every table is created
    with RLS enabled and carries an explicit policy, and that reference tables
    are read-only. Those are asserted here.
    """

    def test_baseline_schema_migration_exists_and_runs_first(self):
        assert _BASELINE_SCHEMA.exists(), (
            "the baseline schema/RLS migration is missing: DATABASE_SCHEMA.md "
            "must be executable, not documentation-only"
        )
        assert _BASELINE_SCHEMA.name < _SEED_SQL.name, (
            "the baseline schema migration must apply before the seed migration"
        )

    def test_every_created_table_has_rls_enabled(self):
        import re

        sql = _migration_sql()
        tables = _created_tables(sql)
        assert tables, "no create table statements were found in the migrations"

        enabled = {
            m.group(1).lower()
            for m in re.finditer(
                r"alter\s+table\s+(?:only\s+)?([a-z_][a-z0-9_]*)\s+enable\s+row\s+level\s+security",
                sql,
                re.IGNORECASE,
            )
        }
        missing = sorted(tables - enabled)
        assert not missing, (
            f"these tables are created without RLS enablement, which exposes "
            f"them to the anon role: {missing} (AGENTS.md Rule #6)"
        )

    def test_every_created_table_carries_a_policy(self):
        import re

        sql = _migration_sql()
        tables = _created_tables(sql)
        policed = {
            m.group(1).lower()
            for m in re.finditer(
                r"create\s+policy\s+'?\"?[^'\"]+'?\"?\s+on\s+([a-z_][a-z0-9_]*)",
                sql,
                re.IGNORECASE,
            )
        }
        missing = sorted(tables - policed)
        assert not missing, (
            f"these tables have RLS enabled but no policy at all, so nothing "
            f"can read them: {missing}"
        )

    def test_reference_tables_are_read_only_policies(self):
        """Reference data is SELECT-only for clients; there must be no
        insert/update/delete policy on any reference table. The only writable
        table is the session-scoped query log."""
        import re

        sql = _migration_sql()
        reference_tables = {
            "star_allele_reference",
            "enzyme_interaction_reference",
            "cpic_guideline",
            "ancestry_allele_frequency",
            "warfarin_dosing_table",
        }
        found = 0
        for table in reference_tables:
            statements = re.findall(
                rf"create\s+policy[^;]*?on\s+{table}\b[^;]*;", sql, re.IGNORECASE
            )
            assert statements, f"no policy found for reference table {table}"
            found += len(statements)
            for statement in statements:
                assert re.search(r"\bfor\s+select\b", statement, re.IGNORECASE), (
                    f"reference table {table} has a non-SELECT policy, which would "
                    f"let a client write to sourced reference data: {statement!r}"
                )
                assert not re.search(
                    r"\bfor\s+(insert|update|delete|all)\b", statement, re.IGNORECASE
                ), f"reference table {table} exposes a write policy: {statement!r}"
        assert found >= len(reference_tables)

    def test_query_log_is_scoped_to_the_owning_session(self):
        """PRIVACY.md: a session may only read/append its own query rows."""
        import re

        sql = _migration_sql()
        policies = re.findall(
            r"create\s+policy[^;]*?on\s+query_log\b[^;]*;", sql, re.IGNORECASE
        )
        assert len(policies) >= 2, "query_log needs both a select and an insert policy"
        joined = " ".join(policies)
        assert "auth.uid() = user_id" in joined.replace("  ", " ")
        # A blanket policy would expose every user's queries.
        for statement in policies:
            assert not re.search(r"using\s*\(\s*true\s*\)", statement, re.IGNORECASE), (
                f"query_log has a blanket-true policy: {statement!r}"
            )


# ===========================================================================
# D4 — candidate_set ambiguity never looks like a confident answer
# ===========================================================================

class TestCandidateSetAmbiguityExposed:
    """Addendum §1: 'candidate_set' rows (CYP2C19 *2/*17 provisional) must
    carry the structured candidate set with the 200 — never collapse to a
    single confident-looking answer (AGENTS.md Rule #2)."""

    INPUT = {
        "gene": "CYP2C19",
        "genotype_input": "*2/*17",
        "target_drug": "clopidogrel",
        "indication": "ACS/PCI",
        "active_medications": [],
    }

    def test_candidate_set_flagged_in_200_response(self, client):
        resp = client.post("/api/v1/recommend", json=self.INPUT)
        assert resp.status_code == 200
        body = resp.json()
        assert body["is_ambiguous"] is True
        assert body["recommendation_action"] == "present_candidates_for_clinical_review"
        assert body["ambiguity"] is not None
        assert body["ambiguity"]["ambiguity_type"] == "candidate_set"
        assert body["ambiguity"]["candidate_diplotypes"] == ["*2/*17"]
        # The candidate phenotype keeps the source's provisional label.
        assert any("provisional" in p for p in body["ambiguity"]["candidate_phenotypes"])

    def test_provisional_status_disclosed_in_reasoning(self, client):
        resp = client.post("/api/v1/recommend", json=self.INPUT)
        joined = "\n".join(resp.json()["reasoning_path"])
        assert "candidate set presented for clinical review" in joined

    def test_indeterminate_still_hard_blocks(self, client):
        """The candidate_set softening must NOT weaken the G5 indeterminate
        hard-block."""
        resp = client.post("/api/v1/recommend", json={
            "gene": "CYP2D6",
            "genotype_input": "*1/*22",
            "target_drug": "codeine",
            "active_medications": [],
        })
        assert resp.status_code == 422
        body = resp.json()
        assert body["recommendation_action"] == "no_recommendation"
        assert body["recommendation"] is None


# ===========================================================================
# D5 — input whitelists (AGENTS.md Rule #8)
# ===========================================================================

class TestReferenceWhitelists:
    """Unknown gene/medication values must be rejected server-side, not
    silently treated as 'no interaction row'."""

    def test_unknown_gene_rejected_on_recommend(self, client):
        """Unknown gene → 404 `unsupported_combination`, unified with
        /diplotype (Prompt 7 §8). Still hard-rejected — never treated as
        'no interaction' — and no recommendation is fabricated."""
        resp = client.post("/api/v1/recommend", json={
            "gene": "CYP3A4",
            "genotype_input": "*1/*1",
            "target_drug": "codeine",
            "active_medications": [],
        })
        assert resp.status_code == 404
        body = resp.json()
        assert body["error"] == "unsupported_combination"
        assert "CYP3A4" in body["message"]
        assert not body.get("recommendation")
        assert not body.get("effective_phenotype")

    def test_unknown_medication_rejected_on_recommend(self, client):
        resp = client.post("/api/v1/recommend", json={
            "gene": "CYP2D6",
            "genotype_input": "*1/*1",
            "target_drug": "codeine",
            "active_medications": ["wonderdrug"],
        })
        assert resp.status_code == 400
        body = resp.json()
        assert body["error"] == "invalid_input"
        assert "wonderdrug" in body["message"]

    def test_medication_valid_for_other_gene_rejected_here(self, client):
        """fluvoxamine is a CYP2C19 inhibitor, not a CYP2D6 one — supplying
        it on a CYP2D6 query must be rejected, not ignored."""
        resp = client.post("/api/v1/recommend", json={
            "gene": "CYP2D6",
            "genotype_input": "*1/*1",
            "target_drug": "codeine",
            "active_medications": ["fluvoxamine"],
        })
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_input"

    def test_known_medication_still_accepted(self, client):
        resp = client.post("/api/v1/recommend", json={
            "gene": "CYP2D6",
            "genotype_input": "*1/*2",
            "target_drug": "codeine",
            "active_medications": ["bupropion"],
        })
        assert resp.status_code == 200

    def test_unknown_medication_rejected_on_phenoconvert(self, client):
        resp = client.post("/api/v1/phenoconvert", json={
            "gene": "CYP2D6",
            "genetic_phenotype": "normal",
            "genetic_activity_score": 2.0,
            "active_medications": ["notarealdrug"],
        })
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_input"

    def test_unknown_gene_rejected_on_phenoconvert(self, client):
        """Unknown gene → 404 `unsupported_combination`, unified with
        /diplotype and /recommend (Prompt 7 §8)."""
        resp = client.post("/api/v1/phenoconvert", json={
            "gene": "CYP999",
            "genetic_phenotype": "normal",
            "active_medications": [],
        })
        assert resp.status_code == 404
        body = resp.json()
        assert body["error"] == "unsupported_combination"
        assert "CYP999" in body["message"]
        assert not body.get("effective_phenotype")


# ===========================================================================
# Multi-medication combination behavior (phenoconversion audit item)
# ===========================================================================

class TestMultiMedicationCombination:
    """Polypharmacy: strong + moderate inhibitors on the same enzyme must
    combine deterministically and order-independently, with every
    contributing edge disclosed (PRD differentiator #3)."""

    def _run(self, meds):
        diplotype = call_diplotype("CYP2D6", "*1/*2")  # normal, AS 2.0
        return apply_phenoconversion(
            gene=diplotype.gene,
            genetic_phenotype=diplotype.genetic_phenotype,
            genetic_activity_score=diplotype.activity_score,
            active_medications=meds,
        )

    def test_strong_dominates_and_all_edges_listed(self):
        result = self._run(["bupropion", "duloxetine"])  # strong + moderate
        assert result.effective_activity_score == 0
        assert result.effective_phenotype == "poor"
        assert result.phenoconversion_applied is True
        drugs = {e.drug for e in result.contributing_edges}
        assert drugs == {"bupropion", "duloxetine"}

    def test_order_independent(self):
        r1 = self._run(["bupropion", "duloxetine"])
        r2 = self._run(["duloxetine", "bupropion"])
        assert r1.effective_phenotype == r2.effective_phenotype
        assert r1.effective_activity_score == r2.effective_activity_score

    def test_weak_does_not_suppress_contribution_disclosure(self):
        """A weak inhibitor alongside a strong one stays disclosure-only
        while the strong one still counts as applied."""
        result = self._run(["amiodarone", "bupropion"])
        assert result.phenoconversion_applied is True
        assert [e.drug for e in result.contributing_edges] == ["bupropion"]
        assert [e.drug for e in result.disclosure_only_edges] == ["amiodarone"]


# ===========================================================================
# D6 — generic validation-error contract (API_SPEC.md)
# ===========================================================================

class TestGenericValidationErrorContract:
    """Malformed bodies must return the generic non-leaking error body —
    no pydantic field paths, no internals."""

    def test_missing_fields_generic_422(self, client):
        resp = client.post("/api/v1/recommend", json={})
        assert resp.status_code == 422
        body = resp.json()
        assert body["error"] == "invalid_input"
        # No pydantic internals leak.
        assert "detail" not in body
        assert "loc" not in body

    def test_wrong_types_generic_422(self, client):
        resp = client.post("/api/v1/recommend", json={
            "gene": 123,
            "genotype_input": None,
            "target_drug": False,
        })
        assert resp.status_code == 422
        body = resp.json()
        assert body["error"] == "invalid_input"
        assert "detail" not in body

    def test_wrong_types_generic_422_on_diplotype(self, client):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP2D6",
            "genotype_input": ["not", "a", "string"],
        })
        assert resp.status_code == 422
        body = resp.json()
        assert body["error"] == "invalid_input"
        assert "detail" not in body

    def test_meds_wrong_type_generic_422(self, client):
        resp = client.post("/api/v1/recommend", json={
            "gene": "CYP2D6",
            "genotype_input": "*1/*1",
            "target_drug": "codeine",
            "active_medications": "bupropion",  # string, not list
        })
        assert resp.status_code == 422
        assert resp.json()["error"] == "invalid_input"
