from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from starlette.middleware.cors import CORSMiddleware

from app.config import Settings

WRITE_METHODS = {"POST", "PATCH"}
APP_HEADER = "x-evidence-request"
APP_HEADER_VALUE = "review"


def protect(app: FastAPI, settings: Settings, error):
    hosts = {urlsplit(origin).netloc for origin in settings.origins}
    hosts.add(f"127.0.0.1:{settings.port}")
    if settings.mode == "synthetic":
        hosts.add(f"localhost:{settings.port}")
    # Test clients use configured origins. The production server disables proxy headers.
    @app.middleware("http")
    async def access(request: Request, call_next):
        path = request.url.path
        private = path == "/api" or path.startswith("/api/")
        origin_headers = request.headers.getlist("origin")
        origin = request.headers.get("origin")
        if request.headers.get("host") not in hosts:
            return error(403, "host_denied")
        if private:
            if len(origin_headers) > 1 or (origin is not None and origin not in settings.origins):
                return error(403, "origin_denied")
            if origin is None and request.headers.get("sec-fetch-site") == "cross-site":
                return error(403, "origin_denied")
            peer = request.client.host if request.client else None
            if peer not in {"127.0.0.1", "::1"}:
                return error(403, "not_authorised")
            if settings.auth_mode == "tailscale_serve":
                identities = request.headers.getlist("tailscale-user-login")
                if len(identities) != 1 or identities[0] not in settings.logins:
                    return error(403, "not_authorised")
                request.state.actor = identities[0]
            else:
                request.state.actor = "synthetic-reviewer"
            if request.method in WRITE_METHODS:
                media = request.headers.get("content-type", "").split(";")[0].strip().lower()
                if origin is None or media != "application/json" or request.headers.get(APP_HEADER) != APP_HEADER_VALUE:
                    return error(403, "write_origin_required")
                length = request.headers.get("content-length", "")
                if not length.isascii() or not length.isdecimal() or len(length) > 5 or int(length) > 32768:
                    return error(413, "request_too_large")

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if private:
            response.headers["Cache-Control"] = "no-store"
            response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        return response

    app.add_middleware(
        CORSMiddleware, allow_origins=list(settings.origins), allow_methods=["GET", *sorted(WRITE_METHODS)],
        allow_headers=[APP_HEADER, "Content-Type"], allow_credentials=True,
    )
