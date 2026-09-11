"""
Pytest tests for the Diplotype Caller — covers every item in the
'Diplotype Caller' section of ACCEPTANCE_CRITERIA.md.

ACCEPTANCE_CRITERIA.md items verified here:
  AC-DC-1: Given a supported gene + valid genotype, returns correct diplotype
            and genetic phenotype matching the pre-validated reference table
            (verified against at least 3 known test cases).
  AC-DC-2: Given an ambiguous/unphaseable genotype, returns is_ambiguous: true
            with the full alternative set — never a single silently-guessed answer.
  AC-DC-3: Given an unsupported gene, returns an explicit 'unsupported' response,
            not a fabricated result.

Tests are split into:
  - Unit tests against diplotype_caller.call_diplotype() directly (no HTTP).
  - Integration tests against the FastAPI app via httpx TestClient.

Both layers run offline using the CSV seed file — no live Supabase required.
"""
from __future__ import annotations

import sys
import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Path setup — ensure 'backend' is on sys.path so 'app.*' imports resolve
# regardless of where pytest is invoked from.
# ---------------------------------------------------------------------------
_TESTS_DIR = Path(__file__).resolve().parent          # backend/tests/
_BACKEND_DIR = _TESTS_DIR.parent                       # backend/
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

# Point the service at the canonical CSV path (resolved relative to repo root)
_REPO_ROOT = _BACKEND_DIR.parent
_CSV_PATH = _REPO_ROOT / "supabase" / "seed-data" / "star_alleles.csv"
os.environ.setdefault("VEDA_STAR_ALLELES_CSV", str(_CSV_PATH))

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.diplotype_caller import DiplotypeResult, call_diplotype, _REFERENCE_CACHE

# Force cache to reload from CSV in case it was initialised elsewhere
import app.services.diplotype_caller as _svc
_svc._REFERENCE_CACHE = None  # reset so tests always load fresh from CSV


# ===========================================================================
# Fixtures
# ===========================================================================

@pytest.fixture(scope="module")
def client() -> TestClient:
    """HTTP test client for the FastAPI app."""
    return TestClient(app)


# ===========================================================================
# AC-DC-1: Supported gene + valid genotype → correct diplotype + phenotype
#          (at least 3 known test cases)
# ===========================================================================

class TestKnownDiplotypesService:
    """Unit tests: call_diplotype() with values directly from the seed CSV."""

    # --- Test case 1: CYP2D6 *1/*4  → intermediate metabolizer ---
    def test_cyp2d6_intermediate(self):
        result = call_diplotype("CYP2D6", "*4/*10")
        assert result.found is True, "Expected found=True for CYP2D6 *4/*10"
        assert result.is_ambiguous is False
        assert result.genetic_phenotype == "intermediate"
        assert result.confidence == "high"
        assert result.ambiguous_alternatives == []
        assert len(result.reasoning_path) > 0
        assert "star_allele_reference" in result.reasoning_path[0]

    # --- Test case 2: CYP2D6 *4/*4 → poor metabolizer ---
    def test_cyp2d6_poor_metabolizer(self):
        result = call_diplotype("CYP2D6", "*4/*4")
        assert result.found is True
        assert result.is_ambiguous is False
        assert result.genetic_phenotype == "poor"
        assert result.confidence == "high"
        assert len(result.reasoning_path) > 0

    # --- Test case 3: CYP2D6 *1/*1xN → ultrarapid ---
    def test_cyp2d6_ultrarapid(self):
        result = call_diplotype("CYP2D6", "*1/*1xN")
        assert result.found is True
        assert result.is_ambiguous is False
        assert result.genetic_phenotype == "ultrarapid"
        assert result.confidence == "high"
        assert len(result.reasoning_path) > 0

    # --- Test case 4: CYP2C19 *2/*2 → poor ---
    def test_cyp2c19_poor(self):
        result = call_diplotype("CYP2C19", "*2/*2")
        assert result.found is True
        assert result.is_ambiguous is False
        assert result.genetic_phenotype == "poor"
        assert result.confidence == "high"
        assert len(result.reasoning_path) > 0

    # --- Test case 5: CYP2C19 *17/*17 → ultrarapid ---
    def test_cyp2c19_ultrarapid(self):
        result = call_diplotype("CYP2C19", "*17/*17")
        assert result.found is True
        assert result.is_ambiguous is False
        assert result.genetic_phenotype == "ultrarapid"
        assert result.confidence == "high"

    # --- Test case 6: CYP2C9 *3/*3 → poor ---
    def test_cyp2c9_poor(self):
        result = call_diplotype("CYP2C9", "*3/*3")
        assert result.found is True
        assert result.is_ambiguous is False
        assert result.genetic_phenotype == "poor"
        assert result.confidence == "high"

    # --- Test case 7: CYP2D6 *1/*1 → normal ---
    def test_cyp2d6_normal(self):
        result = call_diplotype("CYP2D6", "*1/*1")
        assert result.found is True
        assert result.is_ambiguous is False
        assert result.genetic_phenotype == "normal"
        assert result.confidence == "high"

    # --- Test case 8: CYP2C19 *1/*17 → rapid ---
    def test_cyp2c19_rapid(self):
        result = call_diplotype("CYP2C19", "*1/*17")
        assert result.found is True
        assert result.is_ambiguous is False
        assert result.genetic_phenotype == "rapid"
        assert result.confidence == "high"

    def test_reasoning_path_references_seed_data(self):
        """reasoning_path must be non-empty and mention star_allele_reference."""
        result = call_diplotype("CYP2D6", "*1/*2")
        assert len(result.reasoning_path) >= 1
        assert any("star_allele_reference" in rp for rp in result.reasoning_path)

    def test_allele_order_normalisation(self):
        """*4/*10 and *10/*4 should both resolve (order-independent lookup)."""
        r1 = call_diplotype("CYP2D6", "*4/*10")
        r2 = call_diplotype("CYP2D6", "*10/*4")
        assert r1.found is True
        assert r2.found is True
        assert r1.genetic_phenotype == r2.genetic_phenotype

    def test_gene_name_case_insensitive(self):
        """Gene lookup should be case-insensitive."""
        r_lower = call_diplotype("cyp2d6", "*1/*1")
        r_upper = call_diplotype("CYP2D6", "*1/*1")
        assert r_lower.found == r_upper.found
        assert r_lower.genetic_phenotype == r_upper.genetic_phenotype


class TestKnownDiplotypesHTTP:
    """HTTP integration tests: POST /api/v1/diplotype with supported inputs."""

    def test_cyp2d6_poor_http(self, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP2D6",
            "genotype_input": "*4/*4",
        })
        assert resp.status_code == 200
        body = resp.json()
        assert body["gene"] == "CYP2D6"
        assert body["diplotype"] == "*4/*4"
        assert body["genetic_phenotype"] == "poor"
        assert body["confidence"] == "high"
        assert body["is_ambiguous"] is False
        assert body["ambiguous_alternatives"] == []
        assert len(body["reasoning_path"]) > 0

    def test_cyp2c19_intermediate_http(self, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP2C19",
            "genotype_input": "*1/*2",
        })
        assert resp.status_code == 200
        body = resp.json()
        assert body["genetic_phenotype"] == "intermediate"
        assert body["confidence"] == "high"
        assert body["is_ambiguous"] is False
        assert len(body["reasoning_path"]) >= 1

    def test_cyp2c9_normal_http(self, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP2C9",
            "genotype_input": "*1/*1",
        })
        assert resp.status_code == 200
        body = resp.json()
        assert body["genetic_phenotype"] == "normal"
        assert body["confidence"] == "high"

    def test_response_has_all_required_fields(self, client: TestClient):
        """200 response must have every field defined in API_SPEC.md."""
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP2D6",
            "genotype_input": "*5/*5",
        })
        assert resp.status_code == 200
        body = resp.json()
        for field in [
            "gene", "diplotype", "genetic_phenotype",
            "confidence", "is_ambiguous", "ambiguous_alternatives",
            "reasoning_path",
        ]:
            assert field in body, f"Missing field: {field}"

    def test_reasoning_path_non_empty_http(self, client: TestClient):
        """reasoning_path must be non-empty on a successful call."""
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP2D6",
            "genotype_input": "*1/*2",
        })
        assert resp.status_code == 200
        assert len(resp.json()["reasoning_path"]) >= 1


# ===========================================================================
# AC-DC-2: Ambiguous / unphaseable genotype →
#          is_ambiguous: true + full alternative set, never a silent guess
# ===========================================================================

class TestAmbiguousDiplotypeService:
    """Unit tests for the ambiguous row (*1/*22 in the seed CSV)."""

    def test_ambiguous_row_returns_ambiguous_flag(self):
        result = call_diplotype("CYP2D6", "*1/*22")
        assert result.found is True
        assert result.is_ambiguous is True

    def test_ambiguous_alternatives_non_empty(self):
        result = call_diplotype("CYP2D6", "*1/*22")
        assert len(result.ambiguous_alternatives) > 0, (
            "ambiguous_alternatives must be non-empty for an ambiguous row"
        )

    def test_ambiguous_reasoning_path_non_empty(self):
        result = call_diplotype("CYP2D6", "*1/*22")
        assert len(result.reasoning_path) >= 1

    def test_ambiguous_confidence_not_high(self):
        """Confidence must NOT be 'high' for an ambiguous row."""
        result = call_diplotype("CYP2D6", "*1/*22")
        assert result.confidence != "high", (
            "An ambiguous diplotype must not report confidence='high'"
        )


class TestAmbiguousDiplotypeHTTP:
    """HTTP tests: ambiguous input → 422 with is_ambiguous=true."""

    def test_ambiguous_returns_422(self, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP2D6",
            "genotype_input": "*1/*22",
        })
        assert resp.status_code == 422

    def test_ambiguous_body_has_is_ambiguous_true(self, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP2D6",
            "genotype_input": "*1/*22",
        })
        body = resp.json()
        assert body["is_ambiguous"] is True

    def test_ambiguous_alternatives_present_and_non_empty(self, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP2D6",
            "genotype_input": "*1/*22",
        })
        body = resp.json()
        assert "ambiguous_alternatives" in body
        assert len(body["ambiguous_alternatives"]) > 0, (
            "ambiguous_alternatives must not be empty in a 422 response"
        )

    def test_ambiguous_has_message_field(self, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP2D6",
            "genotype_input": "*1/*22",
        })
        body = resp.json()
        assert "message" in body
        assert len(body["message"]) > 0

    def test_ambiguous_never_returns_200_with_single_answer(self, client: TestClient):
        """
        For a known-ambiguous genotype, we must NEVER get a 200 with a single
        confident genetic_phenotype — that would violate AGENTS.md Rule #2.
        """
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP2D6",
            "genotype_input": "*1/*22",
        })
        # Must not be a confident 200
        if resp.status_code == 200:
            body = resp.json()
            assert body.get("is_ambiguous") is True, (
                "If a 200 is returned for an ambiguous diplotype, "
                "is_ambiguous must be true"
            )


# ===========================================================================
# AC-DC-3: Unsupported gene → explicit 'unsupported' response, no fabrication
# ===========================================================================

class TestUnsupportedGeneService:
    """Unit tests: unsupported gene/diplotype → found=False."""

    def test_unsupported_gene_returns_not_found(self):
        result = call_diplotype("CYP9Z99", "*1/*2")
        assert result.found is False

    def test_unsupported_diplotype_for_known_gene(self):
        # CYP2D6 is known but *99/*99 is not in the CSV
        result = call_diplotype("CYP2D6", "*99/*99")
        assert result.found is False

    def test_unsupported_does_not_fabricate_phenotype(self):
        result = call_diplotype("FAKEGENE", "*1/*1")
        assert result.found is False
        # genetic_phenotype must be empty/falsy — no fabricated value
        assert not result.genetic_phenotype


class TestUnsupportedGeneHTTP:
    """HTTP tests: unsupported gene/diplotype → 404 with error='unsupported_combination'."""

    def test_unsupported_gene_returns_404(self, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP9Z99",
            "genotype_input": "*1/*2",
        })
        assert resp.status_code == 404

    def test_unsupported_error_field(self, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP9Z99",
            "genotype_input": "*1/*2",
        })
        body = resp.json()
        assert body.get("error") == "unsupported_combination"

    def test_unsupported_diplotype_for_known_gene_404(self, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP2D6",
            "genotype_input": "*99/*99",
        })
        assert resp.status_code == 404
        assert resp.json().get("error") == "unsupported_combination"

    def test_unsupported_response_has_message(self, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP9Z99",
            "genotype_input": "*1/*2",
        })
        body = resp.json()
        assert "message" in body
        assert len(body["message"]) > 0

    def test_unsupported_does_not_return_fabricated_phenotype(self, client: TestClient):
        """
        The 404 body must NOT contain a genetic_phenotype field with a value,
        ensuring AGENTS.md Rule #1 is upheld.
        """
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP9Z99",
            "genotype_input": "*1/*2",
        })
        body = resp.json()
        # Should not have a non-empty genetic_phenotype
        assert not body.get("genetic_phenotype"), (
            "Unsupported response must not include a fabricated genetic_phenotype"
        )


# ===========================================================================
# Input validation (API_SPEC.md: strict schema validation)
# ===========================================================================

class TestInputValidation:
    """HTTP tests: malformed input must be rejected cleanly."""

    def test_missing_gene_field_rejected(self, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "genotype_input": "*1/*2",
        })
        # FastAPI raises 422 for missing required field
        assert resp.status_code == 422

    def test_missing_genotype_input_rejected(self, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP2D6",
        })
        assert resp.status_code == 422

    def test_empty_body_rejected(self, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={})
        assert resp.status_code == 422

    def test_empty_gene_string_rejected(self, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "",
            "genotype_input": "*1/*2",
        })
        assert resp.status_code == 422

    def test_empty_genotype_string_rejected(self, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP2D6",
            "genotype_input": "",
        })
        assert resp.status_code == 422


# ===========================================================================
# Reasoning path contract (AGENTS.md Rule #3)
# ===========================================================================

class TestReasoningPathContract:
    """Every successful call must return a non-empty reasoning_path."""

    @pytest.mark.parametrize("gene,diplotype,expected_phenotype", [
        ("CYP2D6",  "*1/*1",   "normal"),
        ("CYP2D6",  "*4/*4",   "poor"),
        ("CYP2D6",  "*1/*1xN", "ultrarapid"),
        ("CYP2C19", "*2/*2",   "poor"),
        ("CYP2C19", "*1/*17",  "rapid"),
        ("CYP2C9",  "*1/*1",   "normal"),
        ("CYP2C9",  "*2/*3",   "poor"),
    ])
    def test_reasoning_path_populated(self, gene, diplotype, expected_phenotype,
                                      client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": gene,
            "genotype_input": diplotype,
        })
        assert resp.status_code == 200
        body = resp.json()
        assert body["genetic_phenotype"] == expected_phenotype
        assert len(body["reasoning_path"]) >= 1, (
            f"reasoning_path is empty for {gene} {diplotype}"
        )


# ===========================================================================
# Repeated-run consistency (ACCEPTANCE_CRITERIA.md General #1)
# ===========================================================================

class TestReproducibility:
    """Same inputs must always produce the same outputs (deterministic)."""

    @pytest.mark.parametrize("run", [1, 2, 3])
    def test_cyp2d6_normal_reproducible(self, run, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP2D6",
            "genotype_input": "*1/*1",
        })
        assert resp.status_code == 200
        assert resp.json()["genetic_phenotype"] == "normal"

    @pytest.mark.parametrize("run", [1, 2, 3])
    def test_cyp2c19_poor_reproducible(self, run, client: TestClient):
        resp = client.post("/api/v1/diplotype", json={
            "gene": "CYP2C19",
            "genotype_input": "*2/*2",
        })
        assert resp.status_code == 200
        assert resp.json()["genetic_phenotype"] == "poor"
