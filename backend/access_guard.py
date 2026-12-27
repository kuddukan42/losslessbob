"""Request guard for the local API: loopback Host check, origin check, API token.

The backend listens on loopback only, but any web page open in the user's browser can
still send requests there. Three rules keep those out:

1. The ``Host`` header must name loopback. This stops DNS rebinding, and also any
   tunnel or proxy that forwards a public hostname to this port.
2. A request with an ``Origin`` header came from a browser. It must be one of the
   backend's own pages (same origin) or carry the API token in ``X-LB-Token``.
3. A request without ``Origin`` (curl, ``tools/``, ``cli.py``) needs no token. Browsers
   always send ``Origin`` on writes and on any response a page could read.

The Electron main process passes the token in ``LB_API_TOKEN``; it is kept in
``data/api_token`` (mode 0600) so a backend restarted by hand keeps the same one.
"""
import hmac
import logging
import os
import re
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, Response, jsonify, request

from backend.paths import DATA_DIR

logger = logging.getLogger(__name__)

TOKEN_HEADER = "X-LB-Token"
TOKEN_ENV = "LB_API_TOKEN"
TOKEN_FILENAME = "api_token"

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
# The packaged renderer is a file:// page ("null" or "file://"); dev is a loopback server.
_RENDERER_ORIGIN = re.compile(r"null|file://|http://(?:localhost|127\.0\.0\.1)(?::\d+)?")
# Pages that write to the API: never shown inside another page (clickjacking).
_NO_FRAME_PATHS = frozenset({"/admin", "/taper-review", "/taper-curation", "/qc-review"})


def load_token(token_path: Path | None = None) -> str:
    """Return the API token, creating and storing one on first use.

    Args:
        token_path: Token file; defaults to ``data/api_token``.

    Returns:
        The token from the environment, the file, or a new random one.
    """
    path = token_path or DATA_DIR / TOKEN_FILENAME
    try:
        stored = path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        stored = ""
    token = os.environ.get(TOKEN_ENV, "").strip() or stored or secrets.token_urlsafe(32)
    try:
        if token != stored:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="ascii") as fh:
                fh.write(token)
        path.chmod(0o600)
    except OSError as exc:
        logger.warning("access_guard: could not store the API token: %s", exc)
    return token


def _host_is_loopback(host: str) -> bool:
    """Return True if a ``Host`` header value names this machine's loopback."""
    try:
        return (urlsplit(f"//{host}").hostname or "") in _LOOPBACK_HOSTS
    except ValueError:
        return False


def install(app: Flask, token: str | None = None) -> None:
    """Attach the guard and the CORS headers to *app*.

    Args:
        app: The API application.
        token: Token to require; loaded with :func:`load_token` when omitted.
    """
    expected = (token or load_token()).encode()

    @app.before_request
    def _guard() -> "Response | tuple[Response, int] | None":
        if not _host_is_loopback(request.host):
            return jsonify({"error": "forbidden_host"}), 403
        origin = request.headers.get("Origin")
        if origin is None or origin == f"http://{request.host}":
            return None
        if not _RENDERER_ORIGIN.fullmatch(origin):
            return jsonify({"error": "forbidden_origin"}), 403
        if request.method == "OPTIONS":
            return Response(status=204)  # preflight: browsers never send the token here
        supplied = request.headers.get(TOKEN_HEADER, "").encode()
        if not hmac.compare_digest(supplied, expected):
            return jsonify({"error": "missing_or_bad_token"}), 403
        return None

    @app.after_request
    def _headers(resp: Response) -> Response:
        resp.headers["X-Content-Type-Options"] = "nosniff"
        if request.path in _NO_FRAME_PATHS:
            resp.headers["X-Frame-Options"] = "SAMEORIGIN"
        origin = request.headers.get("Origin")
        if origin and _RENDERER_ORIGIN.fullmatch(origin):
            resp.headers["Access-Control-Allow-Origin"] = origin
            resp.headers.add("Vary", "Origin")
            if request.method == "OPTIONS":
                resp.headers["Access-Control-Allow-Methods"] = (
                    "GET, HEAD, POST, PUT, PATCH, DELETE")
                resp.headers["Access-Control-Allow-Headers"] = f"Content-Type, {TOKEN_HEADER}"
                resp.headers["Access-Control-Allow-Private-Network"] = "true"
                resp.headers["Access-Control-Max-Age"] = "7200"
        return resp
