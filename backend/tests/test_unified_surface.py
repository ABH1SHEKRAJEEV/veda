"""Unified single-origin surface — the backend serving the built frontend.

A local VEDA run presents ONE origin: FastAPI serves the built SPA at `/` and
the API at `/api/v1` (see the "Unified single-origin serving" section of
`app/main.py`). The risk this module guards is that such a mount silently
changes the public API contract, because a mount at `/` matches *every* path
regardless of method and would otherwise answer API requests with the static
app's own 404/405.

So two things are pinned here:

  1. **The mount never speaks for `/api`.** An unknown `/api` path is still the
     API's own 404, a documented endpoint called with the wrong method is still
     405, and the documented endpoint surface is byte-identical with and
     without a build on disk.
  2. **The mount is opt-in on the presence of a build.** A clone with no
     `frontend/dist` (it is git-ignored) leaves the app API-only rather than
     serving a broken UI.

Nothing here asserts a clinical value; every expectation is about routing.
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Path setup — ensure 'backend' is on sys.path so 'app.*' imports resolve
# regardless of where pytest is invoked from.
# ---------------------------------------------------------------------------
_TESTS_DIR = Path(__file__).resolve().parent
_BACKEND_DIR = _TESTS_DIR.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

import pytest  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from starlette.routing import Match  # noqa: E402

import app.main as _main_module  # noqa: E402
from app.main import UnifiedFrontendMount, resolve_frontend_dist  # noqa: E402

MARKER = "VEDA-UNIFIED-MOUNT-MARKER"


def _dist_with_index(parent: Path) -> Path:
    """A minimal stand-in for a real `frontend/dist` build."""
    dist = parent / "dist"
    dist.mkdir()
    (dist / "index.html").write_text(
        f"<!doctype html><html><body>{MARKER}</body></html>", encoding="utf-8"
    )
    return dist


@pytest.fixture
def mounted(tmp_path, monkeypatch):
    """The real app, rebuilt with a temporary frontend build present.

    Rebuilt via `importlib.reload` (the convention used by
    `test_api_contract.py::TestCorsPolicy`) because the mount is wired at import
    time. Yields the app and the mount's marker text; module state is restored
    afterwards so no other test observes this configuration.
    """
    dist = _dist_with_index(tmp_path)
    monkeypatch.setenv("FRONTEND_DIST", str(dist))
    monkeypatch.delenv("SERVE_FRONTEND", raising=False)

    app_obj = importlib.reload(_main_module).app
    try:
        yield app_obj
    finally:
        importlib.reload(_main_module)


class TestMountDoesNotSpeakForTheApi:
    """The API answers exactly as it would with no frontend build."""

    def test_api_paths_are_never_matched_by_the_mount(self, tmp_path):
        """The mechanism itself: `/api` is `Match.NONE`, not a static hit.

        This is the guard that keeps the contract in the tests below; it fails
        if someone 'simplifies' the mount back to a plain prefix mount.
        """
        mount = UnifiedFrontendMount(
            "/", app=StaticFiles(directory=str(_dist_with_index(tmp_path)), html=True)
        )

        for api_path in ("/api", "/api/v1/recommend", "/api/v1/ghost", "/api/v1/recommend/x"):
            scope = {"type": "http", "path": api_path, "method": "GET", "root_path": ""}
            assert mount.matches(scope)[0] is Match.NONE, (
                f"{api_path} was matched by the frontend mount — the static app "
                "would answer an API path"
            )

        ui_scope = {"type": "http", "path": "/", "method": "GET", "root_path": ""}
        assert mount.matches(ui_scope)[0] is Match.FULL

    def test_root_serves_the_frontend_build(self, mounted):
        client = TestClient(mounted)
        resp = client.get("/")
        assert resp.status_code == 200
        assert MARKER in resp.text
        assert resp.headers["content-type"].startswith("text/html")

    def test_unknown_api_path_is_still_the_api_404(self, mounted):
        client = TestClient(mounted)
        for path in ("/api/v1/ghost", "/api/v1/recommend/extra"):
            resp = client.get(path)
            assert resp.status_code == 404, f"{path} -> {resp.status_code}"
            assert resp.json() == {"detail": "Not Found"}, (
                "an unknown API path must get the API's own 404 body, not the "
                f"static app's: {resp.text[:120]}"
            )

    def test_documented_endpoint_with_the_wrong_method_is_still_405(self, mounted):
        """`test_api_contract.py` requires 405; a root mount defaults to 404."""
        client = TestClient(mounted)
        assert client.get("/api/v1/recommend").status_code == 405
        assert client.post("/api/v1/recommendx", json={}).status_code == 404

    def test_the_mount_cannot_expose_files_under_the_api_namespace(self, tmp_path, monkeypatch):
        """Defence in depth: a file at `dist/api/...` must not become reachable.

        Even if a build ever contained an `/api` directory, the namespace stays
        the API's — otherwise a stray artifact could shadow an endpoint.
        """
        dist = tmp_path / "dist"
        (dist / "api" / "v1").mkdir(parents=True)
        (dist / "index.html").write_text("<html>ok</html>", encoding="utf-8")
        (dist / "api" / "v1" / "shadow.txt").write_text("leaked", encoding="utf-8")

        monkeypatch.setenv("FRONTEND_DIST", str(dist))
        monkeypatch.delenv("SERVE_FRONTEND", raising=False)
        app_obj = importlib.reload(_main_module).app
        try:
            client = TestClient(app_obj)
            resp = client.get("/api/v1/shadow.txt")
            assert resp.status_code == 404
            assert "leaked" not in resp.text
        finally:
            importlib.reload(_main_module)

    def test_documented_endpoint_surface_is_unchanged_by_the_mount(self, mounted, monkeypatch):
        """The mount adds no documented route and removes none."""
        mounted_paths = set(mounted.openapi()["paths"])

        monkeypatch.setenv("SERVE_FRONTEND", "0")
        api_only = importlib.reload(_main_module).app
        api_only_paths = set(api_only.openapi()["paths"])

        assert mounted_paths == api_only_paths, (
            f"mount changed the documented surface: "
            f"extra={sorted(mounted_paths - api_only_paths)}, "
            f"missing={sorted(api_only_paths - mounted_paths)}"
        )
        assert mounted_paths, "no documented paths at all — the app did not build"


class TestMountActivation:
    """The mount exists only when there is a build to serve."""

    def test_no_build_leaves_the_api_only(self, tmp_path, monkeypatch):
        """A fresh clone has no `dist/` (it is git-ignored) — that must be fine."""
        monkeypatch.setenv("FRONTEND_DIST", str(tmp_path / "missing"))
        assert resolve_frontend_dist() is None

    def test_a_build_is_used_when_present(self, tmp_path, monkeypatch):
        dist = _dist_with_index(tmp_path)
        monkeypatch.setenv("FRONTEND_DIST", str(dist))
        monkeypatch.delenv("SERVE_FRONTEND", raising=False)
        assert resolve_frontend_dist() == dist

    def test_serve_frontend_zero_disables_the_mount(self, tmp_path, monkeypatch):
        """API-only mode for backend work, even with a build on disk."""
        dist = _dist_with_index(tmp_path)
        monkeypatch.setenv("FRONTEND_DIST", str(dist))
        for value in ("0", "false", "no", "off", "OFF"):
            monkeypatch.setenv("SERVE_FRONTEND", value)
            assert resolve_frontend_dist() is None, f"SERVE_FRONTEND={value!r}"

    def test_an_api_only_app_serves_no_ui(self, tmp_path, monkeypatch):
        """Disabling the mount must not leave a half-served root."""
        dist = _dist_with_index(tmp_path)
        monkeypatch.setenv("FRONTEND_DIST", str(dist))
        monkeypatch.setenv("SERVE_FRONTEND", "0")

        app_obj = importlib.reload(_main_module).app
        try:
            client = TestClient(app_obj)
            assert client.get("/").status_code == 404
            assert client.post("/api/v1/recommendx", json={}).status_code == 404
            assert client.get("/api/v1/recommend").status_code == 405
        finally:
            importlib.reload(_main_module)
