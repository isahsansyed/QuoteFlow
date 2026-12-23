"""Serve the built React SPA, mirroring Node's production serving.

Node (server.ts, production only) mounts ``express.static(dist)`` and
answers every remaining GET with ``dist/index.html``. This module is
the Python counterpart: real files under ``dist`` are served as-is,
every other non-API GET/HEAD falls back to ``index.html`` so client
routes deep-link, and unknown ``/api/*`` paths keep an API-shaped 404
instead of being swallowed by the fallback (Node returns index.html
there; flagged as a deliberate deviation in the architecture doc).

When ``dist`` (or its ``index.html``) is missing — a backend-only dev
checkout — nothing is mounted and the API still boots; the frontend
is then served by Vite separately, exactly as in Node development.
"""

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse

from app.core.constants import API_PREFIX

logger = logging.getLogger(__name__)

# express.static's default: revalidate every time (etag/last-modified
# still let unchanged files answer 304). Hashed asset names would
# allow immutable caching, but Phase 1 mirrors Node.
CACHE_CONTROL = "public, max-age=0"


def register_frontend(app: FastAPI, dist_path: Path) -> bool:
    """Mount SPA serving when a frontend build exists; report if mounted."""
    dist = dist_path.resolve()
    index = dist / "index.html"
    if not index.is_file():
        logger.warning(
            "Frontend build not found at %s; serving API only. "
            "Run `npm run build` or set FRONTEND_DIST_PATH.",
            dist,
        )
        return False

    @app.api_route(
        "/{path:path}",
        methods=["GET", "HEAD"],
        include_in_schema=False,
        response_model=None,
    )
    def serve_frontend(request: Request, path: str) -> FileResponse | JSONResponse:
        """Static file if it exists under dist, else the SPA shell."""
        if path == API_PREFIX.lstrip("/") or path.startswith(
            f"{API_PREFIX.lstrip('/')}/"
        ):
            return JSONResponse(
                status_code=404, content={"ok": False, "error": "Not found."}
            )
        candidate = (dist / path).resolve()
        if candidate.is_relative_to(dist) and candidate.is_file():
            return FileResponse(candidate, headers={"Cache-Control": CACHE_CONTROL})
        if path and not candidate.is_relative_to(dist):
            # Traversal attempt (../, encoded or via symlink): never
            # serve outside dist, and do not mask it as a deep link.
            return JSONResponse(
                status_code=404, content={"ok": False, "error": "Not found."}
            )
        return FileResponse(index, headers={"Cache-Control": CACHE_CONTROL})

    return True
