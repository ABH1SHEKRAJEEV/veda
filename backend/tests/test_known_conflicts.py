"""
Tests for evidence conflict detection (known_conflicts lookup table).

Tests requirements:
  (1) a terbinafine query returns conflict_detected: true with both sources shown side by side
  (2) normal G1-G4 queries are completely unaffected
  (3) schema, CSV data, and migration fidelity
"""
from __future__ import annotations

import csv
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.known_conflicts import (
    check_diplotype_conflict,
    check_medication_conflict,
    get_all_active_conflicts,
    reset_cache,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CSV_PATH = _REPO_ROOT / "supabase" / "seed-data" / "known_conflicts.csv"
_MIGRATION_PATH = _REPO_ROOT / "supabase" / "migrations" / "20260920000001_known_conflicts.sql"


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


# ===========================================================================
# 1. Terbinafine conflict detection (Medication entity)
# ===========================================================================

class TestTerbinafineConflictDetection:
    """Requirement 1: a terbinafine query returns conflict_detected with both sources shown."""

    PAYLOAD = {
        "gene": "CYP2D6",
        "genotype_input": "*1/*1",
        "target_drug": "codeine",
        "active_medications": ["terbinafine"],
    }

    def test_terbinafine_returns_409_conflict_detected(self, client: TestClient):
        resp = client.post("/api/v1/recommend", json=self.PAYLOAD)
        assert resp.status_code == 409
        body = resp.json()
        assert body["error"] == "conflicting_source_data"
        assert body["conflict_detected"] is True
        assert body["gene"] == "CYP2D6"
        assert body["entity"] == "terbinafine"
        assert body["recommendation"] is None

    def test_terbinafine_shows_both_conflicting_sources_side_by_side(self, client: TestClient):
        resp = client.post("/api/v1/recommend", json=self.PAYLOAD)
        body = resp.json()
        # Source A: clinical trial protocol (strong)
        assert "NCT04886518" in body["source_a"]
        assert "strong" in body["source_a_position"].lower()

        # Source B: Flockhart-derived (moderate)
        assert "PMC12246248" in body["source_b"] or "Flockhart" in body["source_b"]
        assert "moderate" in body["source_b_position"].lower()

        # Human-readable description
        assert "conflict" in body["conflict_description"].lower() or "disputed" in body["conflict_description"].lower()


# ===========================================================================
# 2. Normal G1-G4 queries are completely unaffected
# ===========================================================================

class TestGoldenCasesUnaffected:
    """Requirement 2: normal G1-G4 queries are completely unaffected."""

    def test_g1_cyp2d6_codeine_poor_unaffected(self, client: TestClient):
        """G1: CYP2D6 *4/*4 + codeine -> poor -> avoid codeine."""
        resp = client.post(
            "/api/v1/recommend",
            json={
                "gene": "CYP2D6",
                "genotype_input": "*4/*4",
                "target_drug": "codeine",
                "active_medications": [],
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["genetic_phenotype"] == "poor"
        assert body["effective_phenotype"] == "poor"
        assert body["phenoconversion_applied"] is False
        assert body["recommendation_action"] == "recommendation_provided"
        assert "Avoid codeine" in body["recommendation"]
        assert "conflict_detected" not in body

    def test_g2_cyp2d6_codeine_bupropion_unaffected(self, client: TestClient):
        """G2: CYP2D6 *1/*2 + codeine + bupropion (strong inhibitor) -> poor."""
        resp = client.post(
            "/api/v1/recommend",
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*2",
                "target_drug": "codeine",
                "active_medications": ["bupropion"],
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["genetic_phenotype"] == "normal"
        assert body["effective_phenotype"] == "poor"
        assert body["phenoconversion_applied"] is True
        assert "Avoid codeine" in body["recommendation"]
        assert "conflict_detected" not in body

    def test_g3_cyp2d6_codeine_duloxetine_unaffected(self, client: TestClient):
        """G3: CYP2D6 *1/*10 + codeine + duloxetine (moderate inhibitor) -> intermediate."""
        resp = client.post(
            "/api/v1/recommend",
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*10",
                "target_drug": "codeine",
                "active_medications": ["duloxetine"],
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["genetic_phenotype"] == "normal"
        assert body["effective_phenotype"] == "intermediate"
        assert body["phenoconversion_applied"] is True
        assert body["recommendation_action"] == "recommendation_provided"
        assert "conflict_detected" not in body

    def test_g4_cyp2d6_codeine_amiodarone_unaffected(self, client: TestClient):
        """G4: CYP2D6 *1/*1 + codeine + amiodarone (weak inhibitor disclosure)."""
        resp = client.post(
            "/api/v1/recommend",
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*1",
                "target_drug": "codeine",
                "active_medications": ["amiodarone"],
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["genetic_phenotype"] == "normal"
        assert body["effective_phenotype"] == "normal"
        assert body["phenoconversion_applied"] is False
        assert "conflict_detected" not in body


# ===========================================================================
# 3. Reference Data Schema and CSV Integrity
# ===========================================================================

class TestKnownConflictsDataIntegrity:
    """Validate schema, CSV structure, and migration contents."""

    REQUIRED_HEADERS = [
        "gene",
        "entity",
        "conflict_description",
        "source_a",
        "source_a_position",
        "source_b",
        "source_b_position",
        "status",
        "date_flagged",
    ]

    def test_csv_file_exists_and_has_required_headers(self):
        assert _CSV_PATH.exists(), f"Missing {_CSV_PATH}"
        with open(_CSV_PATH, newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            assert reader.fieldnames == self.REQUIRED_HEADERS
            rows = list(reader)
            assert len(rows) == 1

    def test_csv_seeded_rows_match_specification(self):
        with open(_CSV_PATH, newline="", encoding="utf-8") as fh:
            rows = {r["entity"]: r for r in csv.DictReader(fh)}

        # Row 1: terbinafine
        assert "terbinafine" in rows
        tb = rows["terbinafine"]
        assert tb["gene"] == "CYP2D6"
        assert tb["status"] == "unresolved"
        assert "NCT04886518" in tb["source_a"]
        assert "PMC12246248" in tb["source_b"] or "Flockhart" in tb["source_b"]

    def test_migration_file_exists_and_contains_table_and_rls(self):
        assert _MIGRATION_PATH.exists(), f"Missing {_MIGRATION_PATH}"
        sql = _MIGRATION_PATH.read_text(encoding="utf-8")
        assert "create table known_conflicts" in sql.lower()
        assert "alter table known_conflicts enable row level security" in sql.lower()
        assert "create policy \"reference_read_only\" on known_conflicts" in sql.lower()
        assert "insert into known_conflicts" in sql.lower()
        assert "'terbinafine'" in sql

    def test_service_lookup_functions(self):
        reset_cache()
        active = get_all_active_conflicts()
        assert len(active) == 1

        # Medication lookup
        assert check_medication_conflict("CYP2D6", "terbinafine") is not None
        assert check_medication_conflict("CYP2D6", "bupropion") is None
        assert check_medication_conflict("CYP2C19", "terbinafine") is None

        # Diplotype lookup — no diplotype entity remains in the table, so every
        # genotype query resolves to None rather than a conflict.
        assert check_diplotype_conflict("CYP2C19", "*1/*1") is None
