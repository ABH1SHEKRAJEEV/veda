"""
API contract, validation and error-handling tests (Prompt 7).

This module is the executable form of `API_SPEC.md`'s public contract. It
covers the endpoint inventory, the request-validation matrix, the error
taxonomy, response-schema conformance, HTTP status semantics, CORS, leakage,
and OpenAPI/runtime agreement.

Defects found during this audit and pinned below
-----------------------------------------------
**P7-1 — a misspelled clinical field was silently ignored (clinical safety).**
Pydantic's default (`extra="ignore"`) dropped unknown fields. Sending
`"active_medication"` (singular) instead of `"active_medications"` therefore
removed the caller's *entire* medication list while still returning HTTP 200:

    {"genotype_input": "*1/*2", ..., "active_medication": ["bupropion"]}
      → effective_phenotype = "normal", phenoconversion_applied = False
    {"genotype_input": "*1/*2", ..., "active_medications": ["bupropion"]}
      → effective_phenotype = "poor",   phenoconversion_applied = True

For codeine that is the difference between "use label-recommended dosing" and
"avoid codeine" — a *confident recommendation computed from the wrong clinical
state*, with no signal to the caller. All three request models now set
`extra="forbid"`, so an unrecognised field is a 422.

**P7-2 — unknown gene returned a different status on different endpoints.**
`/diplotype` returned 404 `unsupported_combination` (pinned by existing tests)
while `/recommend` and `/phenoconvert` returned 400 `invalid_input` for the same
input class. API_SPEC.md documents `unsupported_combination` for unsupported
genes, so all three now return **404 `unsupported_combination`**; a value
outside the vocabulary (phenotype, medication, ancestry) remains 400.

**P7-3 — `ALLOWED_ORIGIN="*"` produced a wildcard CORS policy.**
`access-control-allow-origin: *` was emitted for any origin, contradicting
SECURITY.md ("restrictively to only the deployed frontend origin, not
wildcard") and main.py's own "never a wildcard" comment. Wildcard/`null` values
now disable CORS exactly like an unset or placeholder value.

**P7-4 — the OpenAPI document disagreed with runtime behaviour.**
`/phenoconvert` advertised FastAPI's default `HTTPValidationError` for 422 while
main.py overrides that handler to the generic `{error, message}` body; 404/500
were undocumented on every endpoint; and `GenericErrorResponse` /
`ConflictingSourceDataResponse` were declared three/two times, surfacing as
separate components (`app__routers__phenoconvert__ConflictingSourceDataResponse`
vs `app__schemas__recommend__ConflictingSourceDataResponse`) for one contract.
The error models now live once in `app/schemas/errors.py` and every endpoint
declares its real response set.

**P7-5 — unexpected errors were undiagnosable server-side.**
Every endpoint returned a generic 500 with no server-side record. Failures are
now logged (`logger.exception`) while the client body stays generic.

Every expected value here is read from the seed CSVs or derived from the live
OpenAPI document — no clinical value is invented, and no endpoint is asserted
to exist merely because a spec mentions future functionality.
"""
from __future__ import annotations

import importlib
import json
import os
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

import app.main as _main_module
from app.main import app
from app.schemas.diplotype import DiplotypeRequest, DiplotypeResponse
from app.schemas.phenoconvert import PhenoconvertRequest, PhenoconvertResponse
from app.schemas.recommend import RecommendRequest, RecommendationResponse

DIPLOTYPE = "/api/v1/diplotype"
PHENOCONVERT = "/api/v1/phenoconvert"
RECOMMEND = "/api/v1/recommend"

#: The complete implemented endpoint surface. §2 of the prompt requires not
#: inventing endpoints from future PRD/ARCHITECTURE mentions, so this is the
#: full list — asserted against the live app so an accidental new route fails.
ENDPOINTS = {
    ("POST", DIPLOTYPE): ("DiplotypeRequest", "DiplotypeResponse"),
    ("POST", PHENOCONVERT): ("PhenoconvertRequest", "PhenoconvertResponse"),
    ("POST", RECOMMEND): ("RecommendRequest", "RecommendationResponse"),
}

REQUEST_MODELS = {
    DIPLOTYPE: DiplotypeRequest,
    PHENOCONVERT: PhenoconvertRequest,
    RECOMMEND: RecommendRequest,
}


def _required_fields(path: str) -> list:
    """Required field names, read from the schema itself (never hardcoded)."""
    return sorted(
        name
        for name, field in REQUEST_MODELS[path].model_fields.items()
        if field.is_required()
    )


#: (path, required field) pairs — the validation matrix below is derived from
#: the declared schemas so it cannot silently drift behind them.
_REQUIRED_FIELD_CASES = [
    (path, field) for path in sorted(REQUEST_MODELS) for field in _required_fields(path)
]

VALID_BODIES = {
    DIPLOTYPE: {"gene": "CYP2D6", "genotype_input": "*4/*4"},
    PHENOCONVERT: {
        "gene": "CYP2D6",
        "genetic_phenotype": "normal",
        "genetic_activity_score": 1.25,
        "active_medications": ["duloxetine"],
    },
    RECOMMEND: {
        "gene": "CYP2D6",
        "genotype_input": "*1/*1",
        "target_drug": "codeine",
        "active_medications": [],
    },
}

#: Substrings that must never appear in a client-facing body (API_SPEC.md
#: error handling; SECURITY.md "safe error handling").
_LEAK_PATTERNS = (
    "Traceback (most recent call last)",
    'File "',
    "app.services",
    "app.routers",
    "site-packages",
    ".py\", line",
    str(_REPO_ROOT),
    str(_REPO_ROOT).replace("\\", "/"),
    "C:\\",
    "/home/",
    "/Users/",
    "pydantic",
    "ValueError",
    "KeyError",
    "AttributeError",
    "TypeError",
    "Input should be",
    '"loc":',
    "'loc':",
    "sqlalchemy",
    "psycopg",
    "postgres",
    "SELECT ",
    "password",
    "SERVICE_ROLE",
    "ANON_KEY",
    "supabase.co",
)


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


def _assert_no_leak(body: object, where: str) -> None:
    text = json.dumps(body)
    for pattern in _LEAK_PATTERNS:
        assert pattern not in text, f"{where}: leaked {pattern!r}"


#: Keys any error body may carry. `error`/`message` are the generic contract;
#: the remainder are caller-supplied context echoed by the endpoint-specific
#: `unsupported_combination` schemas (`UnsupportedDiplotypeResponse`,
#: `UnsupportedRecommendationResponse`, `UnsupportedGeneResponse`) and by the
#: structured ambiguity bodies. Nothing else may ever appear.
_ALLOWED_ERROR_KEYS = {
    "error",
    "message",
    "gene",
    "genotype_input",
    "target_drug",
    "is_ambiguous",
    "ambiguity_type",
    "candidate_diplotypes",
    "candidate_phenotypes",
    "recommendation_action",
    "ambiguous_alternatives",
    "genetic_phenotype",
    "effective_phenotype",
    "recommendation",
    "evidence_level",
    "conflict_detected",
    "entity",
    "conflict_description",
    "source_a",
    "source_a_position",
    "source_b",
    "source_b_position",
}


def _assert_generic_error(body: object, where: str) -> None:
    """A purely generic error body is exactly {error, message}, both strings."""
    assert isinstance(body, dict), f"{where}: error body is not an object"
    assert set(body) == {"error", "message"}, f"{where}: unexpected keys {sorted(body)}"
    assert isinstance(body["error"], str) and body["error"]
    assert isinstance(body["message"], str) and body["message"]


def _assert_declared_error_shape(body: object, where: str) -> None:
    """An error body carries only allow-listed keys and a populated error."""
    assert isinstance(body, dict), f"{where}: error body is not an object"
    assert set(body) <= _ALLOWED_ERROR_KEYS, (
        f"{where}: unexpected keys {sorted(set(body) - _ALLOWED_ERROR_KEYS)}"
    )
    if "error" in body:
        assert isinstance(body["error"], str) and body["error"]
        assert isinstance(body.get("message"), str) and body["message"]


# ===========================================================================
# §2 — endpoint inventory
# ===========================================================================


class TestEndpointInventory:
    """The implemented surface is exactly what API_SPEC.md documents."""

    def test_only_the_documented_endpoints_are_mounted(self):
        """Enumerated from the generated document — this FastAPI version wraps
        included routers, so `app.routes` does not expose their paths."""
        api_paths = {
            (method.upper(), path)
            for path, ops in app.openapi()["paths"].items()
            if path.startswith("/api/")
            for method in ops
        }
        assert api_paths == set(ENDPOINTS), (
            f"endpoint surface drifted: extra={sorted(api_paths - set(ENDPOINTS))}, "
            f"missing={sorted(set(ENDPOINTS) - api_paths)}"
        )
        assert api_paths and all(m == "POST" for m, _ in api_paths)

    def test_no_non_api_business_route_is_exposed(self):
        """SECURITY.md: no admin/debug endpoints in the deployed build."""
        non_api = {
            path
            for path in app.openapi()["paths"]
            if not path.startswith("/api/")
        }
        assert non_api == set(), f"unexpected non-API routes: {sorted(non_api)}"

    @pytest.mark.parametrize("method,path", sorted(ENDPOINTS))
    def test_unknown_paths_are_404_not_html_or_tracebacks(self, client, method, path):
        resp = client.request(method, path + "x", json={})
        assert resp.status_code == 404
        _assert_no_leak(resp.text, "unknown path")

    @pytest.mark.parametrize("method,path", sorted(ENDPOINTS))
    def test_wrong_http_method_is_405(self, client, method, path):
        other = "GET" if method == "POST" else "POST"
        resp = client.request(other, path)
        assert resp.status_code == 405

    def test_no_documented_but_unimplemented_endpoint_is_asserted(self):
        """The prompt forbids inventing endpoints from future-facing docs."""
        for speculative in ("/api/v1/fhir", "/api/v1/query-log", "/api/v1/warfarin"):
            assert speculative not in {p for _, p in ENDPOINTS}


# ===========================================================================
# §3 — request validation matrix
# ===========================================================================


class TestRequestValidation:
    """Malformed, missing, null, wrong-typed and extra input are all rejected."""

    @pytest.mark.parametrize("path", sorted(VALID_BODIES))
    def test_valid_body_succeeds(self, client, path):
        assert client.post(path, json=VALID_BODIES[path]).status_code == 200

    @pytest.mark.parametrize("path,drop", _REQUIRED_FIELD_CASES)
    def test_missing_required_field_is_422(self, client, path, drop):
        body = dict(VALID_BODIES[path])
        body.pop(drop)
        resp = client.post(path, json=body)
        assert resp.status_code == 422
        _assert_generic_error(resp.json(), f"{path} missing {drop}")
        _assert_no_leak(resp.json(), f"{path} missing {drop}")

    @pytest.mark.parametrize("path,field", _REQUIRED_FIELD_CASES)
    def test_null_field_is_422(self, client, path, field):
        body = dict(VALID_BODIES[path])
        body[field] = None
        assert client.post(path, json=body).status_code == 422

    @pytest.mark.parametrize("path,field", _REQUIRED_FIELD_CASES)
    def test_wrong_type_is_422(self, client, path, field):
        body = dict(VALID_BODIES[path])
        body[field] = 123
        assert client.post(path, json=body).status_code == 422

    @pytest.mark.parametrize("path", sorted(VALID_BODIES))
    @pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
    def test_empty_or_whitespace_string_is_422(self, client, path, blank):
        body = dict(VALID_BODIES[path])
        body["gene"] = blank
        assert client.post(path, json=body).status_code == 422

    @pytest.mark.parametrize("path", [PHENOCONVERT, RECOMMEND])
    def test_medication_list_of_wrong_type_is_422(self, client, path):
        body = dict(VALID_BODIES[path])
        body["active_medications"] = "bupropion"  # string, not array
        assert client.post(path, json=body).status_code == 422

    @pytest.mark.parametrize("path", [PHENOCONVERT, RECOMMEND])
    def test_medication_list_of_non_strings_is_422(self, client, path):
        body = dict(VALID_BODIES[path])
        body["active_medications"] = [{"drug": "bupropion"}]
        assert client.post(path, json=body).status_code == 422

    @pytest.mark.parametrize("path", [PHENOCONVERT, RECOMMEND])
    def test_medication_list_with_empty_entry_is_422(self, client, path):
        body = dict(VALID_BODIES[path])
        body["active_medications"] = [""]
        assert client.post(path, json=body).status_code == 422

    @pytest.mark.parametrize("path", [PHENOCONVERT, RECOMMEND])
    def test_null_medication_list_is_422(self, client, path):
        body = dict(VALID_BODIES[path])
        body["active_medications"] = None
        assert client.post(path, json=body).status_code == 422

    @pytest.mark.parametrize("path", sorted(VALID_BODIES))
    def test_body_that_is_not_an_object_is_422(self, client, path):
        assert client.post(path, json=["not", "an", "object"]).status_code == 422

    @pytest.mark.parametrize("path", sorted(VALID_BODIES))
    def test_body_that_is_not_json_is_422(self, client, path):
        resp = client.post(path, content=b"<not json>")
        assert resp.status_code == 422
        _assert_generic_error(resp.json(), f"{path} non-json")
        _assert_no_leak(resp.json(), f"{path} non-json")

    @pytest.mark.parametrize("path", sorted(VALID_BODIES))
    def test_empty_body_is_422(self, client, path):
        assert client.post(path, json={}).status_code == 422

    # --- P7-1: the misspelled-clinical-field regression ---------------------

    @pytest.mark.parametrize("path", sorted(VALID_BODIES))
    def test_unknown_field_is_rejected_not_silently_ignored(self, client, path):
        body = dict(VALID_BODIES[path])
        body["totally_unknown_field"] = "x"
        resp = client.post(path, json=body)
        assert resp.status_code == 422
        _assert_generic_error(resp.json(), f"{path} extra field")
        _assert_no_leak(resp.json(), f"{path} extra field")

    def test_misspelled_medications_field_can_no_longer_drop_the_drug_list(self, client):
        """P7-1, the exact regression.

        The singular typo must NOT return a confident recommendation computed
        with an empty medication list.
        """
        correct = client.post(
            RECOMMEND,
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*2",
                "target_drug": "codeine",
                "active_medications": ["bupropion"],
            },
        )
        assert correct.status_code == 200
        assert correct.json()["effective_phenotype"] == "poor"
        assert correct.json()["phenoconversion_applied"] is True

        typo = client.post(
            RECOMMEND,
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*2",
                "target_drug": "codeine",
                "active_medication": ["bupropion"],  # singular — the typo
            },
        )
        assert typo.status_code == 422, (
            "a misspelled active_medications field was accepted, silently "
            "dropping the medication list and returning a wrong phenotype"
        )
        body = typo.json()
        assert body["error"] == "invalid_input"
        # No clinical output of any kind may accompany the rejection.
        assert not body.get("recommendation")
        assert not body.get("effective_phenotype")
        assert "diminished analgesia" not in typo.text

    def test_misspelled_genotype_field_is_rejected(self, client):
        resp = client.post(DIPLOTYPE, json={"gene": "CYP2D6", "genotype": "*4/*4"})
        assert resp.status_code == 422

    def test_misspelled_target_drug_field_is_rejected(self, client):
        resp = client.post(
            RECOMMEND,
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*1",
                "targt_drug": "codeine",
                "active_medications": [],
            },
        )
        assert resp.status_code == 422

    def test_misspelled_indication_field_is_rejected_not_defaulted(self, client):
        """A plural 'indications' typo must not read as 'no indication'."""
        resp = client.post(
            RECOMMEND,
            json={
                "gene": "CYP2C19",
                "genotype_input": "*2/*2",
                "target_drug": "clopidogrel",
                "indications": "ACS/PCI",
                "active_medications": [],
            },
        )
        assert resp.status_code == 422
        assert resp.json()["error"] == "invalid_input"


# ===========================================================================
# §3/§8 — value vocabulary and whitelists
# ===========================================================================


class TestValueWhitelists:
    """Value checks agree across endpoints and never contradict the seed data."""

    @pytest.mark.parametrize(
        "path,body",
        [
            (DIPLOTYPE, {"gene": "CYP3A4", "genotype_input": "*1/*1"}),
            (RECOMMEND, {"gene": "CYP3A4", "genotype_input": "*1/*1", "target_drug": "codeine"}),
            (PHENOCONVERT, {"gene": "CYP3A4", "genetic_phenotype": "normal"}),
        ],
    )
    def test_unknown_gene_is_404_unsupported_combination_everywhere(self, client, path, body):
        """P7-2: one input class, one status code, on every endpoint."""
        resp = client.post(path, json=body)
        assert resp.status_code == 404, f"{path} returned {resp.status_code}"
        assert resp.json()["error"] == "unsupported_combination"
        _assert_no_leak(resp.json(), f"{path} unknown gene")

    @pytest.mark.parametrize("gene", ["cyp2d6", "Cyp2D6", " CYP2D6 "])
    def test_gene_matching_is_case_and_whitespace_insensitive(self, client, gene):
        resp = client.post(DIPLOTYPE, json={"gene": gene, "genotype_input": "*4/*4"})
        assert resp.status_code == 200

    def test_unknown_phenotype_is_400(self, client):
        resp = client.post(
            PHENOCONVERT, json={"gene": "CYP2D6", "genetic_phenotype": "banana"}
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_input"

    @pytest.mark.parametrize(
        "phenotype",
        ["poor", "intermediate", "normal", "rapid", "ultrarapid", "indeterminate"],
    )
    def test_every_sourced_phenotype_is_accepted(self, client, phenotype):
        """The accepted vocabulary is the seed table's own vocabulary."""
        resp = client.post(
            PHENOCONVERT,
            json={
                "gene": "CYP2D6",
                "genetic_phenotype": phenotype,
                "genetic_activity_score": 2.0,
            },
        )
        assert resp.status_code == 200, (
            f"{phenotype} is a star_alleles metabolizer_phenotype value but was "
            f"rejected: {resp.text[:160]}"
        )

    @pytest.mark.parametrize("med", ["aspirin", "wonderdrug", "codeine", "warfarin"])
    def test_unknown_medication_is_400(self, client, med):
        resp = client.post(
            PHENOCONVERT,
            json={
                "gene": "CYP2D6",
                "genetic_phenotype": "normal",
                "genetic_activity_score": 2.0,
                "active_medications": [med],
            },
        )
        assert resp.status_code == 400, f"{med} unexpectedly accepted"
        assert resp.json()["error"] == "invalid_input"

    def test_missing_activity_score_for_cyp2d6_is_400(self, client):
        resp = client.post(
            PHENOCONVERT,
            json={
                "gene": "CYP2D6",
                "genetic_phenotype": "normal",
                "active_medications": ["bupropion"],
            },
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_input"

    def test_poor_phenotype_needs_no_activity_score(self, client):
        """The strong-inhibitor rule is base-independent, so AS is derivable."""
        resp = client.post(
            PHENOCONVERT,
            json={
                "gene": "CYP2D6",
                "genetic_phenotype": "poor",
                "active_medications": [],
            },
        )
        assert resp.status_code == 200
        assert resp.json()["genetic_activity_score"] == 0.0

    @pytest.mark.parametrize("label", ["Martian", "", "  "])
    def test_invalid_ancestry_label_is_400(self, client, label):
        body = dict(VALID_BODIES[RECOMMEND])
        body["self_reported_ancestry"] = label
        resp = client.post(RECOMMEND, json=body)
        assert resp.status_code in (400, 422)
        assert resp.json()["error"] == "invalid_input"

    def test_unsupported_diplotype_for_a_known_gene_is_404(self, client):
        resp = client.post(DIPLOTYPE, json={"gene": "CYP2D6", "genotype_input": "*99/*99"})
        assert resp.status_code == 404
        assert resp.json()["error"] == "unsupported_combination"

    def test_unknown_target_drug_is_404_unsupported_combination(self, client):
        """G11's contract: an out-of-scope gene-drug pair is never approximated."""
        resp = client.post(
            RECOMMEND,
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*1",
                "target_drug": "also-not-a-drug",
                "active_medications": [],
            },
        )
        assert resp.status_code == 404
        assert resp.json()["error"] == "unsupported_combination"


# ===========================================================================
# §4 — error contract and information leakage
# ===========================================================================


class TestErrorContractAndLeakage:
    """Errors are generic, non-leaking, and use the documented taxonomy."""

    MALFORMED = [
        ("/diplotype", {}),
        ("/diplotype", {"gene": None, "genotype_input": None}),
        ("/diplotype", {"gene": "CYP2D6"}),
        ("/diplotype", {"gene": "CYP3A4", "genotype_input": "*1/*1"}),
        ("/diplotype", {"gene": "CYP2D6", "genotype_input": "*99/*99"}),
        ("/diplotype", {"gene": "CYP2D6", "genotype_input": "*1/*22"}),
        ("/phenoconvert", {}),
        ("/phenoconvert", {"gene": "NOTAGENE", "genetic_phenotype": "normal"}),
        ("/phenoconvert", {"gene": "CYP2D6", "genetic_phenotype": "banana"}),
        ("/recommend", {}),
        ("/recommend", {"gene": "CYP3A4", "genotype_input": "*1/*1", "target_drug": "codeine"}),
        ("/recommend", {"gene": "CYP2D6", "genotype_input": "*99/*99", "target_drug": "codeine"}),
        (
            "/recommend",
            {"gene": "CYP2D6", "genotype_input": "*1/*10", "target_drug": "codeine",
             "active_medications": ["terbinafine"]},
        ),
        (
            "/recommend",
            {"gene": "CYP2C19", "genotype_input": "*2/*2", "target_drug": "clopidogrel"},
        ),
    ]

    @pytest.mark.parametrize("path,body", MALFORMED)
    def test_error_bodies_are_generic_and_leak_nothing(self, client, path, body):
        resp = client.post("/api/v1" + path, json=body)
        assert resp.status_code >= 400
        _assert_no_leak(resp.text, f"{path} {sorted(body)}")
        body_json = resp.json()
        _assert_declared_error_shape(body_json, f"{path} {sorted(body)}")
        if "error" not in body_json:
            # Structured ambiguity body: no internal detail either.
            assert "is_ambiguous" in body_json

    @pytest.mark.parametrize(
        "path,body,status,expected_keys",
        [
            (DIPLOTYPE, {}, 422, {"error", "message"}),
            (
                PHENOCONVERT,
                {"gene": "NOTAGENE", "genetic_phenotype": "normal"},
                404,
                {"gene", "error", "message"},
            ),
            (
                RECOMMEND,
                {"gene": "CYP2D6", "genotype_input": "*99/*99", "target_drug": "codeine"},
                404,
                {"gene", "target_drug", "genotype_input", "error", "message"},
            ),
            (
                RECOMMEND,
                {"gene": "CYP2D6", "genotype_input": "*1/*1", "target_drug": "codeine",
                 "active_medications": ["wonderdrug"]},
                400,
                {"error", "message"},
            ),
        ],
    )
    def test_every_error_body_uses_a_declared_shape(self, client, path, body, status, expected_keys):
        """No endpoint returns an arbitrary dictionary for an expected error."""
        resp = client.post(path, json=body)
        assert resp.status_code == status
        assert set(resp.json()) == expected_keys

    def test_unsupported_404_bodies_carry_only_caller_supplied_context(self, client):
        resp = client.post(
            RECOMMEND,
            json={
                "gene": "CYP3A4",
                "genotype_input": "*1/*1",
                "target_drug": "codeine",
                "active_medications": [],
            },
        )
        body = resp.json()
        assert set(body) == {"gene", "target_drug", "genotype_input", "error", "message"}
        assert body["gene"] == "CYP3A4"


# ===========================================================================
# §5 — response validation against declared schemas
# ===========================================================================


class TestResponseSchemaConformance:
    """Observed bodies validate against the models the OpenAPI document declares."""

    def test_diplotype_200_validates_against_declared_model(self, client):
        body = client.post(DIPLOTYPE, json={"gene": "CYP2D6", "genotype_input": "*4/*4"}).json()
        DiplotypeResponse.model_validate(body)

    def test_phenoconvert_200_validates_against_declared_model(self, client):
        body = client.post(PHENOCONVERT, json=VALID_BODIES[PHENOCONVERT]).json()
        PhenoconvertResponse.model_validate(body)

    def test_recommend_200_validates_against_declared_model(self, client):
        body = client.post(RECOMMEND, json=VALID_BODIES[RECOMMEND]).json()
        RecommendationResponse.model_validate(body)

    def test_recommend_200_validates_with_ancestry_supplied(self, client):
        body = client.post(
            RECOMMEND,
            json={**VALID_BODIES[RECOMMEND], "self_reported_ancestry": "European"},
        ).json()
        RecommendationResponse.model_validate(body)
        assert body["ancestry_coverage"]["status"] in {"covered", "sparse", "no_data"}

    def test_recommend_200_with_ambiguity_validates(self, client):
        body = client.post(
            RECOMMEND,
            json={
                "gene": "CYP2C19",
                "genotype_input": "*2/*17",
                "target_drug": "clopidogrel",
                "indication": "ACS/PCI",
                "active_medications": [],
            },
        ).json()
        RecommendationResponse.model_validate(body)

    def test_ancestry_coverage_is_omitted_not_null_when_not_supplied(self, client):
        body = client.post(RECOMMEND, json=VALID_BODIES[RECOMMEND]).json()
        assert "ancestry_coverage" not in body

    def test_activity_score_nullability_is_honoured(self, client):
        """Range-valued diplotypes serialise as null, not a fabricated number."""
        body = client.post(DIPLOTYPE, json={"gene": "CYP2D6", "genotype_input": "*1/*1xN"}).json()
        assert body["genetic_phenotype"] == "ultrarapid"
        detail = client.post(
            RECOMMEND,
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*1xN",
                "target_drug": "codeine",
                "active_medications": [],
            },
        ).json()
        RecommendationResponse.model_validate(detail)
        assert detail["genetic_activity_score"] is None

    @pytest.mark.parametrize("path", sorted(VALID_BODIES))
    def test_success_bodies_contain_no_error_key(self, client, path):
        body = client.post(path, json=VALID_BODIES[path]).json()
        assert "error" not in body
        assert "detail" not in body  # FastAPI's raw validation field must not appear


# ===========================================================================
# §6 — HTTP status semantics
# ===========================================================================


class TestHttpSemantics:
    """Each documented outcome maps to the documented status code."""

    def test_success_is_200(self, client):
        assert client.post(DIPLOTYPE, json=VALID_BODIES[DIPLOTYPE]).status_code == 200

    def test_malformed_request_is_422(self, client):
        assert client.post(DIPLOTYPE, json={"gene": "CYP2D6"}).status_code == 422

    def test_unsupported_request_is_404(self, client):
        assert client.post(DIPLOTYPE, json={"gene": "CYP3A4", "genotype_input": "*1/*1"}).status_code == 404

    def test_ambiguous_result_is_422_with_structured_body(self, client):
        resp = client.post(DIPLOTYPE, json={"gene": "CYP2D6", "genotype_input": "*1/*22"})
        assert resp.status_code == 422
        body = resp.json()
        assert body["is_ambiguous"] is True
        assert body["ambiguity_type"] == "indeterminate"
        assert not body.get("genetic_phenotype")

    def test_missing_required_indication_is_422_indication_required(self, client):
        resp = client.post(
            RECOMMEND,
            json={
                "gene": "CYP2C19",
                "genotype_input": "*2/*2",
                "target_drug": "clopidogrel",
                "active_medications": [],
            },
        )
        assert resp.status_code == 422
        assert resp.json()["error"] == "indication_required"

    def test_conflicting_reference_data_is_409(self, client):
        resp = client.post(
            RECOMMEND,
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*10",
                "target_drug": "codeine",
                "active_medications": ["terbinafine"],
            },
        )
        assert resp.status_code == 409
        assert resp.json()["error"] == "conflicting_source_data"

    def test_not_found_data_is_404(self, client):
        resp = client.post(
            RECOMMEND,
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*1",
                "target_drug": "warfarin",
                "active_medications": [],
            },
        )
        assert resp.status_code == 404

    def test_internal_failure_is_generic_500(self, client, monkeypatch):
        """§10: internal-error-safe response. A raised error must not leak."""
        def _boom(*_args, **_kwargs):
            raise RuntimeError("internal detail that must never reach a client")

        monkeypatch.setattr("app.routers.diplotype.call_diplotype", _boom)
        resp = client.post(DIPLOTYPE, json={"gene": "CYP2D6", "genotype_input": "*4/*4"})
        assert resp.status_code == 500
        _assert_generic_error(resp.json(), "internal error")
        assert resp.json()["error"] == "internal_error"
        assert "internal detail" not in resp.text
        _assert_no_leak(resp.text, "internal error")

    def test_internal_failures_are_logged_server_side(self, client, monkeypatch, caplog):
        """§4: generic to the client, diagnosable server-side."""
        def _boom(*_args, **_kwargs):
            raise RuntimeError("diagnostic marker 5f3a")

        monkeypatch.setattr("app.routers.recommend.call_diplotype", _boom)
        with caplog.at_level("ERROR"):
            resp = client.post(RECOMMEND, json=VALID_BODIES[RECOMMEND])
        assert resp.status_code == 500
        assert "diagnostic marker 5f3a" in caplog.text
        assert "Unhandled error in /recommend" in caplog.text
        # ...while the client body remains generic.
        assert "diagnostic marker" not in resp.text


# ===========================================================================
# §7 — CORS
# ===========================================================================


class TestCorsPolicy:
    """CORS is restrictive, and convenience cannot become a wildcard."""

    EVIL = "https://evil.example"

    def _app_for_origin(self, value):
        """Rebuild the real app with a given ALLOWED_ORIGIN (restored after)."""
        saved = os.environ.get("ALLOWED_ORIGIN")
        try:
            if value is None:
                os.environ.pop("ALLOWED_ORIGIN", None)
            else:
                os.environ["ALLOWED_ORIGIN"] = value
            return importlib.reload(_main_module).app
        finally:
            if saved is None:
                os.environ.pop("ALLOWED_ORIGIN", None)
            else:
                os.environ["ALLOWED_ORIGIN"] = saved
            importlib.reload(_main_module)

    def _acao(self, app_obj, origin):
        client = TestClient(app_obj)
        resp = client.post(
            DIPLOTYPE,
            json=VALID_BODIES[DIPLOTYPE],
            headers={"Origin": origin},
        )
        return resp.headers.get("access-control-allow-origin")

    @pytest.mark.parametrize("value", [None, "", "your-frontend-origin", "*", "null", "  "])
    def test_no_permissive_default_when_unset_placeholder_or_wildcard(self, value):
        app_obj = self._app_for_origin(value)
        for origin in (self.EVIL, "https://veda.example"):
            assert self._acao(app_obj, origin) is None, (
                f"ALLOWED_ORIGIN={value!r} granted cross-origin access to "
                f"{origin} — a wildcard must never be reachable from the "
                f"environment (SECURITY.md)"
            )

    def test_configured_origin_is_honoured_and_others_are_not(self):
        app_obj = self._app_for_origin("https://veda.example")
        assert self._acao(app_obj, "https://veda.example") == "https://veda.example"
        assert self._acao(app_obj, self.EVIL) is None

    def test_wildcard_never_appears_in_any_configuration(self):
        for value in (None, "*", "https://veda.example"):
            app_obj = self._app_for_origin(value)
            assert self._acao(app_obj, self.EVIL) != "*"


# ===========================================================================
# §11 — OpenAPI / runtime agreement
# ===========================================================================


class TestOpenApiConsistency:
    """The generated document matches what the application actually returns."""

    @pytest.fixture(scope="class")
    def spec(self):
        return app.openapi()

    def test_every_implemented_endpoint_is_documented(self, spec):
        documented = {
            (method.upper(), path)
            for path, ops in spec["paths"].items()
            for method in ops
        }
        for method, path in ENDPOINTS:
            assert (method, path) in documented

    def test_no_duplicate_mangled_component_names(self, spec):
        """P7-4: one contract must produce exactly one component."""
        components = list(spec["components"]["schemas"])
        mangled = [c for c in components if "__" in c]
        assert not mangled, (
            f"duplicated schema classes produced separate OpenAPI components: {mangled}"
        )
        assert len(components) == len(set(components))

    def test_error_contracts_have_exactly_one_component_each(self, spec):
        components = spec["components"]["schemas"]
        for name in ("GenericErrorResponse", "ConflictingSourceDataResponse"):
            assert name in components
            assert sum(1 for c in components if c.endswith(name)) == 1

    def test_422_is_never_the_default_validation_schema(self, spec):
        """The app overrides FastAPI's 422 handler, so HTTPValidationError
        must not be advertised anywhere."""
        assert "HTTPValidationError" not in spec["components"]["schemas"]
        for path, ops in spec["paths"].items():
            for method, op in ops.items():
                for code, response in op.get("responses", {}).items():
                    schema = (
                        response.get("content", {})
                        .get("application/json", {})
                        .get("schema", {})
                    )
                    assert schema.get("$ref", "").split("/")[-1] != "HTTPValidationError", (
                        f"{method.upper()} {path} {code} advertises the default "
                        f"validation schema, which the runtime never returns"
                    )

    def test_every_endpoint_declares_a_500_contract(self, spec):
        for path, ops in spec["paths"].items():
            for method, op in ops.items():
                assert "500" in op["responses"], f"{method.upper()} {path} has no 500"

    @pytest.mark.parametrize("method,path", sorted(ENDPOINTS))
    def test_declared_success_model_name_is_the_exported_model(self, spec, method, path):
        _, expected = ENDPOINTS[(method, path)]
        ref = (
            spec["paths"][path][method.lower()]["responses"]["200"]
            ["content"]["application/json"]["schema"]["$ref"]
        )
        assert ref.split("/")[-1] == expected

    def test_request_schemas_declare_additional_properties_false(self, spec):
        """P7-1 must be visible in the contract, not just in behaviour."""
        for path, ops in spec["paths"].items():
            for method, op in ops.items():
                rb = op.get("requestBody")
                if not rb:
                    continue
                ref = rb["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
                schema = spec["components"]["schemas"][ref]
                assert schema.get("additionalProperties") is False, (
                    f"{ref} does not forbid unknown fields, so a misspelled "
                    f"clinical field would be undocumented behaviour"
                )

    def test_declared_404_schema_matches_the_actual_404_body_keys(self, spec, client):
        resp = client.post(
            DIPLOTYPE, json={"gene": "CYP3A4", "genotype_input": "*1/*1"}
        )
        ref = (
            spec["paths"][DIPLOTYPE]["post"]["responses"]["404"]
            ["content"]["application/json"]["schema"]["$ref"]
        ).split("/")[-1]
        declared = set(spec["components"]["schemas"][ref].get("properties", {}))
        assert declared == set(resp.json()), (
            f"declared 404 schema {ref} has {sorted(declared)} but the response "
            f"has {sorted(resp.json())}"
        )

    def test_declared_409_schema_matches_the_actual_409_body_keys(self, spec, client):
        resp = client.post(
            RECOMMEND,
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*10",
                "target_drug": "codeine",
                "active_medications": ["terbinafine"],
            },
        )
        ref = (
            spec["paths"][RECOMMEND]["post"]["responses"]["409"]
            ["content"]["application/json"]["schema"]["$ref"]
        ).split("/")[-1]
        declared = set(spec["components"]["schemas"][ref].get("properties", {}))
        assert declared == set(resp.json())

    def test_no_documented_example_is_asserted_here_that_the_spec_lacks(self, spec):
        """Guards the check above from silently covering a missing path."""
        assert set(spec["paths"]) == {p for _, p in ENDPOINTS}


# ===========================================================================
# §10 — every example printed in API_SPEC.md must actually run
# ===========================================================================


class TestDocumentedExamplesAreExecutable:
    """API_SPEC.md examples are executable verbatim.

    Previously the document's examples did not run: `/diplotype` and
    `/recommend` used `*1/*4`, which is not a row in `star_alleles.csv`, and
    `/phenoconvert` passed `codeine` (the target drug) as an active medication
    and omitted the activity score its own rule requires. Each case below
    executes the documented payload and asserts the documented status.
    """

    def test_diplotype_example(self, client):
        resp = client.post(DIPLOTYPE, json={"gene": "CYP2D6", "genotype_input": "*4/*10"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["diplotype"] == "*4/*10"
        assert body["genetic_phenotype"] == "intermediate"
        assert body["confidence"] == "high"
        assert body["is_ambiguous"] is False
        assert body["ambiguous_alternatives"] == []
        assert body["reasoning_path"]

    def test_phenoconvert_example(self, client):
        resp = client.post(
            PHENOCONVERT,
            json={
                "gene": "CYP2D6",
                "genetic_phenotype": "normal",
                "genetic_activity_score": 1.25,
                "active_medications": ["duloxetine"],
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["genetic_phenotype"] == "normal"
        assert body["effective_phenotype"] == "intermediate"
        assert body["effective_state"] == "resolved"
        assert body["genetic_activity_score"] == 1.25
        assert body["effective_activity_score"] == 0.625
        assert body["phenoconversion_applied"] is True
        assert body["contributing_edges"] == [
            {"drug": "duloxetine", "interaction_type": "inhibitor", "strength": "moderate"}
        ]
        assert body["reasoning_path"]

    def test_recommend_example(self, client):
        resp = client.post(
            RECOMMEND,
            json={
                "gene": "CYP2D6",
                "genotype_input": "*1/*1",
                "target_drug": "codeine",
                "active_medications": ["bupropion"],
                "self_reported_ancestry": "South Asian",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["genetic_phenotype"] == "normal"
        assert body["effective_phenotype"] == "poor"
        assert body["recommendation"] == (
            "Avoid codeine use because of possibility of diminished analgesia. "
            "If opioid use is warranted, consider a non-tramadol option."
        )
        assert body["ancestry_coverage"]["self_reported_ancestry"] == "South Asian"
        assert body["ancestry_coverage"]["status"] in {"covered", "sparse", "no_data"}
        assert body["reasoning_path"]

    def test_diplotype_ambiguous_example(self, client):
        resp = client.post(DIPLOTYPE, json={"gene": "CYP2D6", "genotype_input": "*1/*22"})
        assert resp.status_code == 422
        body = resp.json()
        assert body["is_ambiguous"] is True
        assert body["ambiguous_alternatives"]
        assert "message" in body

    def test_every_example_genotype_exists_in_the_reference_table(self):
        """The examples must be sourced rows, not plausible-looking genotypes."""
        import csv

        with open(_SEED_DIR / "star_alleles.csv", newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(l for l in fh if not l.startswith("#")))
        sourced = {(r["gene"], r["diplotype"]) for r in rows}
        for gene, diplotype in (("CYP2D6", "*4/*10"), ("CYP2D6", "*1/*1"), ("CYP2D6", "*1/*22")):
            assert (gene, diplotype) in sourced

    def test_recommend_example_medication_is_in_the_interaction_reference(self):
        import csv

        with open(
            _SEED_DIR / "enzyme_interactions.csv", newline="", encoding="utf-8"
        ) as fh:
            rows = list(csv.DictReader(l for l in fh if not l.startswith("#")))
        pairs = {(r["enzyme"].strip().upper(), r["drug_name"].strip().lower()) for r in rows}
        assert ("CYP2D6", "bupropion") in pairs


# ===========================================================================
# §8 — the documented env-var contract
# ===========================================================================


class TestEnvVarContract:
    """`.env.example` lists the variables the code actually reads (Rule #5)."""

    def test_env_example_documents_every_variable_the_code_reads(self):
        import re

        code = "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((_BACKEND_DIR / "app").rglob("*.py"))
        )
        read_vars = set(re.findall(r'os\.environ\.get\(\s*"([A-Z0-9_]+)"', code))
        assert read_vars, "no environment variables detected in the app code"
        example = (_BACKEND_DIR / ".env.example").read_text(encoding="utf-8")
        documented = set(re.findall(r"^([A-Z0-9_]+)=", example, re.M))
        missing = read_vars - documented
        assert not missing, (
            f".env.example is missing the required variable names {sorted(missing)} "
            f"(AGENTS.md Rule #5)"
        )

    def test_env_example_contains_no_real_looking_values(self):
        example = (_BACKEND_DIR / ".env.example").read_text(encoding="utf-8")
        for line in example.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            # Placeholders only: empty, or an obvious placeholder token.
            assert value == "" or value.startswith("your-"), (
                f"{key} carries a value that may be a real secret"
            )
