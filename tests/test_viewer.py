"""The stream viewer page: served only when STREAM_VIEWER is on, and only its own files."""

import re
from collections.abc import Callable, Iterator
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from workhub_agent.api.app import app
from workhub_agent.api.dependencies import get_runtime
from workhub_agent.api.viewer import ASSETS, ASSETS_DIR
from workhub_agent.settings import Settings


@pytest.fixture
def client_with(settings: Settings) -> Iterator[Callable[[bool], TestClient]]:
    """A client whose runtime has the viewer on or off. The lifespan does not run, so no DB."""

    def make(enabled: bool) -> TestClient:
        runtime = SimpleNamespace(settings=settings.model_copy(update={"stream_viewer": enabled}))
        app.dependency_overrides[get_runtime] = lambda: runtime
        return TestClient(app)

    yield make
    app.dependency_overrides.clear()


@pytest.mark.parametrize("path", ["/viewer/", "/viewer/viewer.js"])
def test_viewer_is_hidden_when_disabled(
    client_with: Callable[[bool], TestClient], path: str
) -> None:
    assert client_with(False).get(path).status_code == 404


@pytest.mark.parametrize(
    ("path", "content_type"),
    [
        ("/viewer/", "text/html"),
        ("/viewer/viewer.css", "text/css"),
        ("/viewer/viewer.js", "javascript"),
    ],
)
def test_viewer_files_are_served_when_enabled(
    client_with: Callable[[bool], TestClient], path: str, content_type: str
) -> None:
    response = client_with(True).get(path)

    assert response.status_code == 200
    assert content_type in response.headers["content-type"]


def test_viewer_without_trailing_slash_redirects_to_the_page(
    client_with: Callable[[bool], TestClient],
) -> None:
    response = client_with(True).get("/viewer")

    assert response.status_code == 200
    assert str(response.url).endswith("/viewer/")


@pytest.mark.parametrize("name", ["viewer.py", "..%2Fviewer.py", "__init__.py", "nope.js"])
def test_only_the_viewer_files_are_served(
    client_with: Callable[[bool], TestClient], name: str
) -> None:
    assert client_with(True).get(f"/viewer/{name}").status_code == 404


def test_the_page_references_only_files_that_are_served() -> None:
    html = (ASSETS_DIR / "index.html").read_text(encoding="utf-8")
    local = {
        ref for ref in re.findall(r'(?:src|href)="([^"]+)"', html) if not ref.startswith("https://")
    }

    assert local and local <= ASSETS
    assert {p.name for p in ASSETS_DIR.iterdir()} == ASSETS
