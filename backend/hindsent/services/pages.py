"""Hands out the built pages, and tells the browser what they may do."""

import base64
import hashlib
import re
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles

INLINE_SCRIPT = re.compile(r"<script(?![^>]*\ssrc=)[^>]*>(.*?)</script>", re.DOTALL)


def policy(site: Path) -> str:
    """Only our own files run. Next puts small scripts inside each page, so each of those is allowed by its hash."""
    inline = {
        script for page in site.rglob("*.html") for script in INLINE_SCRIPT.findall(page.read_text("utf-8"))
    }
    hashes = sorted(
        f"'sha256-{base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()}'" for script in inline
    )
    return "; ".join(
        [
            "default-src 'none'",
            " ".join(["script-src 'self'", *hashes]),
            "style-src 'self' 'unsafe-inline'",  # Fleur's drawing carries its own styles
            "img-src 'self' data:",
            "font-src 'self'",
            "connect-src 'self'",
            "base-uri 'none'",
            "form-action 'none'",
            "frame-ancestors 'none'",
        ]
    )


def serve_pages(app: FastAPI, site: Path) -> None:
    """Call it last: it answers every address that nothing else has claimed."""
    headers = {
        "Content-Security-Policy": policy(site),
        "Cross-Origin-Opener-Policy": "same-origin",
        "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
    }

    @app.middleware("http")
    async def add_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(headers)
        response.headers["Cache-Control"] = "no-cache"
        # Next names these files after their contents, so they never change. Everything else is checked each time.
        if request.url.path.startswith("/_next/static/") and response.status_code in (200, 206, 304):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response

    @app.exception_handler(Exception)  # these are answered outside the middleware above
    async def our_fault(request: Request, error: Exception):
        return PlainTextResponse("Something went wrong here.", 500, headers | {"Cache-Control": "no-store"})

    if site.is_dir():
        app.mount("/", StaticFiles(directory=site, html=True))
