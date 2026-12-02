"""Serve the built frontend from the API process (single-image install, no nginx).

Mirrors deploy/nginx-common.conf: same security headers, SPA fallback, long-lived
/assets/ and no caching for index.html. /api/ is left to the application.
"""
from pathlib import Path

from starlette.responses import FileResponse, PlainTextResponse

HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; "
                               "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
                               "base-uri 'self'; form-action 'self'",
}


def install(app, directory):
    root = Path(directory).resolve()
    index = root / "index.html"

    def file(path):
        target = (root / path.lstrip("/")).resolve()
        if target != root and target.is_relative_to(root) and target.is_file():
            return target
        return None

    @app.middleware("http")
    async def frontend(request, call_next):
        path = request.url.path
        if path == "/healthz":
            response = PlainTextResponse("ok")
        elif path == "/api" or path.startswith("/api/") or request.method not in ("GET", "HEAD"):
            response = await call_next(request)
        elif path.startswith("/assets/"):
            target = file(path)
            response = (FileResponse(target, headers={"Cache-Control": "public, max-age=31536000"})
                        if target else PlainTextResponse("Not found", status_code=404))
        else:
            response = FileResponse(file(path) or index, headers={"Cache-Control": "no-cache"})
        response.headers.update(HEADERS)
        return response
