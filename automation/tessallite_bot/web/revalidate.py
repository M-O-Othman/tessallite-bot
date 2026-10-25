"""Pages and static assets are always revalidated by the browser.

The frontend is native ES modules with no build step, so file names never change
between releases.  Without a Cache-Control header a browser may reuse a cached
module after a deploy and mix old and new modules; the page then fails silently.
``no-cache`` keeps the browser cache but forces a conditional request (ETag), so
an unchanged file still costs only a 304.
"""

from __future__ import annotations

from fastapi import FastAPI, Request

__all__ = ["require_revalidation"]


def require_revalidation(app: FastAPI) -> None:
    @app.middleware("http")
    async def revalidate(request: Request, call_next):
        response = await call_next(request)
        if not request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response
