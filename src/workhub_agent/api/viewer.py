"""The stream viewer: a static page for watching /ask runs event by event (observability).

The page lives in `stream_viewer/` (HTML, CSS, JS; no build step) and is served only when
STREAM_VIEWER is on. It holds no data of its own: every call it makes needs a JWT.
"""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse

from workhub_agent.api.dependencies import RuntimeDep

ASSETS_DIR = Path(__file__).parent / "stream_viewer"
ASSETS = frozenset({"index.html", "viewer.css", "viewer.js"})


async def viewer_enabled(runtime: RuntimeDep) -> None:
    if not runtime.settings.stream_viewer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)


router = APIRouter(
    prefix="/viewer", include_in_schema=False, dependencies=[Depends(viewer_enabled)]
)


@router.get("/")
async def page() -> FileResponse:
    return FileResponse(ASSETS_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@router.get("/{name}")
async def asset(name: str) -> FileResponse:
    if name not in ASSETS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return FileResponse(ASSETS_DIR / name, headers={"Cache-Control": "no-cache"})
