"""File-sharing module: ephemeral token-based share state, streaming, and Cloudflare Tunnel."""

import io
import json
import logging
import os
import queue
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
import zipfile
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from html import escape
from pathlib import Path
from urllib.parse import quote

from flask import Flask
from werkzeug.exceptions import HTTPException
from werkzeug.serving import BaseWSGIServer, make_server

from backend import paths

logger = logging.getLogger(__name__)

SHARE_STATE_FILE = Path("data/active_share.json")
AUDIO_EXTENSIONS = {".flac", ".shn", ".ape", ".wav", ".mp3", ".ogg", ".m4a", ".wv"}
DEFAULT_TTL_HOURS = 24
# Shares have their own listener so a tunnel never exposes the main API.
SHARE_PORT = 5180
_REAPER_INTERVAL = 300  # seconds
_TUNNEL_START_TIMEOUT = 15.0  # seconds
_TUNNEL_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")

_active_shares: dict[str, dict] = {}
_shares_lock = threading.Lock()
_tunnel_pid: int | None = None
_tunnel_url: str | None = None
_tunnel_started: str | None = None  # start time of _tunnel_pid, see _tunnel_identity()
_tunnel_proc: "subprocess.Popen | None" = None  # set when this process started the tunnel
_tunnel_start_lock = threading.Lock()
_share_server: "BaseWSGIServer | None" = None
_share_server_lock = threading.Lock()


# ── Share server ──────────────────────────────────────────────────────────────

def create_share_app() -> Flask:
    """Return the minimal app a tunnel points at: the share download routes, nothing else."""
    from backend.routes.share_public import bp

    app = Flask("losslessbob_share", static_folder=None)
    app.register_blueprint(bp)

    @app.errorhandler(Exception)
    def _hide_details(exc: Exception) -> "tuple[str, int] | HTTPException":
        # Strangers see these pages: no message, which could name a local path.
        if isinstance(exc, HTTPException):
            return exc
        logger.error("sharing: request failed", exc_info=exc)
        return "Internal error", 500

    return app


def start_share_server(port: int = SHARE_PORT) -> None:
    """Start the share listener on loopback, once per process.

    Args:
        port: Local port to listen on.

    Raises:
        OSError: If the port is already in use.
    """
    global _share_server
    with _share_server_lock:
        if _share_server is not None:
            return
        # Bound here first: werkzeug exits the process when its own bind fails.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
            sock.listen(128)
            server = make_server("127.0.0.1", port, create_share_app(), threaded=True,
                                 fd=sock.fileno())
        threading.Thread(target=server.serve_forever, name="share-server", daemon=True).start()
        _share_server = server
        logger.info("sharing: share server listening on 127.0.0.1:%d", port)


# ── Persistence ───────────────────────────────────────────────────────────────

def _persist() -> None:
    """Write current share + tunnel state to disk (must be called under _shares_lock)."""
    payload: dict = {
        "tunnel_pid": _tunnel_pid,
        "tunnel_url": _tunnel_url,
        "tunnel_started": _tunnel_started,
        "shares": {},
    }
    for token, share in _active_shares.items():
        payload["shares"][token] = {
            "folder_path": share["folder_path"],
            "files": share["files"],
            "expires_at": share["expires_at"],
            "lb_number": share.get("lb_number"),
        }
    try:
        SHARE_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        SHARE_STATE_FILE.write_text(json.dumps(payload, indent=2))
    except OSError as exc:
        logger.warning("sharing: failed to persist state: %s", exc)


def load_persisted_shares() -> None:
    """Re-load share state from disk on app startup; drop expired entries."""
    global _tunnel_pid, _tunnel_started, _tunnel_url
    if not SHARE_STATE_FILE.exists():
        return
    try:
        payload = json.loads(SHARE_STATE_FILE.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("sharing: could not read state file: %s", exc)
        return

    now = datetime.now(UTC)
    with _shares_lock:
        _tunnel_pid = payload.get("tunnel_pid")
        _tunnel_url = payload.get("tunnel_url")
        _tunnel_started = payload.get("tunnel_started")

        if _tunnel_pid and not is_tunnel_alive():
            logger.info("sharing: saved tunnel PID %s is dead; clearing tunnel state", _tunnel_pid)
            _tunnel_pid = None
            _tunnel_url = None
            _tunnel_started = None

        for token, share in payload.get("shares", {}).items():
            try:
                exp = datetime.fromisoformat(share["expires_at"])
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=UTC)
                if exp <= now:
                    continue
                _active_shares[token] = {
                    "folder_path": share["folder_path"],
                    "files": share["files"],
                    "expires_at": share["expires_at"],
                    "lb_number": share.get("lb_number"),
                    "tunnel_url": _tunnel_url,
                }
            except (KeyError, ValueError):
                continue

        logger.info("sharing: loaded %d active share(s) from disk", len(_active_shares))
        have_shares = bool(_active_shares)

    if have_shares:
        try:
            start_share_server()
        except OSError as exc:
            logger.warning("sharing: share server not started: %s", exc)


# ── Share CRUD ────────────────────────────────────────────────────────────────

def create_share(folder_path: str, ttl_hours: int = DEFAULT_TTL_HOURS,
                 lb_number: int | None = None) -> dict:
    """Create a new share for the given folder path.

    Args:
        folder_path: Absolute path to the folder to share.
        ttl_hours: How long the share should remain valid.
        lb_number: LB number for display purposes.

    Returns:
        Share dict with token, files, expires_at, tunnel_url.
    """
    path = Path(folder_path)
    files = sorted(
        f.name for f in path.iterdir()
        if f.is_file() and f.suffix.lower() in AUDIO_EXTENSIONS
    )
    token = secrets.token_urlsafe(16)
    expires_at = (datetime.now(UTC) + timedelta(hours=ttl_hours)).isoformat()
    share = {
        "folder_path": folder_path,
        "files": files,
        "expires_at": expires_at,
        "lb_number": lb_number,
        "tunnel_url": _tunnel_url,
    }
    with _shares_lock:
        _active_shares[token] = share
        _persist()
    logger.info("sharing: created share %s (%d files, TTL %dh)", token[:8], len(files), ttl_hours)
    return {"token": token, **share}


def get_share(token: str) -> dict | None:
    """Return the share dict if the token is valid and not expired, else None."""
    with _shares_lock:
        share = _active_shares.get(token)
    if share is None:
        return None
    exp = datetime.fromisoformat(share["expires_at"])
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=UTC)
    if exp <= datetime.now(UTC):
        revoke_share(token)
        return None
    return share


def revoke_share(token: str) -> None:
    """Remove a share and persist state. Stops tunnel if no shares remain."""
    with _shares_lock:
        _active_shares.pop(token, None)
        _persist()
        remaining = len(_active_shares)
    logger.info("sharing: revoked share %s; %d remaining", token[:8], remaining)
    if remaining == 0:
        stop_cloudflare_tunnel()


def list_shares() -> list[dict]:
    """Return all active (non-expired) shares for GUI status display."""
    now = datetime.now(UTC)
    result = []
    expired = []
    with _shares_lock:
        for token, share in list(_active_shares.items()):
            exp = datetime.fromisoformat(share["expires_at"])
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=UTC)
            if exp > now:
                result.append({"token": token, **share})
            else:
                expired.append(token)
    # Revoke outside the lock — revoke_share persists state and stops the
    # tunnel when the last share is gone, which a bare pop() would skip.
    for token in expired:
        revoke_share(token)
    return result


# ── Streaming ─────────────────────────────────────────────────────────────────

def stream_file(folder_path: str, filename: str) -> Generator[bytes, None, None]:
    """Yield 1 MB chunks of a single audio file. Rejects path-traversal attempts.

    Args:
        folder_path: Base directory of the share.
        filename: Bare filename (no path components).

    Yields:
        1 MB byte chunks.
    """
    if Path(filename).name != filename:
        raise ValueError("path traversal rejected")
    full = Path(folder_path) / filename
    with full.open("rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            yield chunk


def stream_zip(folder_path: str, files: list[str]) -> Generator[bytes, None, None]:
    """Stream a ZIP archive of the share files without buffering the whole archive in memory.

    Uses a producer thread writing into a queue-backed writer; the generator
    dequeues and yields chunks so memory usage stays bounded.

    Args:
        folder_path: Base directory of the share.
        files: List of bare filenames to include.

    Yields:
        Raw ZIP byte chunks.
    """
    buf_queue: queue.SimpleQueue[bytes | None] = queue.SimpleQueue()

    class _QueueWriter(io.RawIOBase):
        def write(self, b: bytes | bytearray) -> int:
            buf_queue.put(bytes(b))
            return len(b)

    def _zip_thread() -> None:
        try:
            writer = _QueueWriter()
            with zipfile.ZipFile(writer, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
                for fname in files:
                    zf.write(Path(folder_path) / fname, arcname=fname)
        finally:
            buf_queue.put(None)

    threading.Thread(target=_zip_thread, daemon=True).start()
    while True:
        chunk = buf_queue.get()
        if chunk is None:
            break
        yield chunk


# ── Cloudflare Tunnel ─────────────────────────────────────────────────────────

def cloudflared_available() -> bool:
    """Return True if the cloudflared binary is on PATH."""
    return shutil.which("cloudflared") is not None


def named_tunnel_running() -> bool:
    """Return True if cloudflared is installed as a systemd service and active."""
    try:
        result = subprocess.run(
            ["systemctl", "is-active", "cloudflared"],
            capture_output=True, text=True, timeout=3,
        )
        return result.stdout.strip() == "active"
    except Exception:
        return False


def _tunnel_identity(pid: int) -> str | None:
    """Return the start time of *pid* if it is a running cloudflared, else None.

    Read from /proc, so always None on other systems than Linux: a tunnel saved by an
    earlier run cannot be told from an unrelated process there and is not trusted.
    """
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    # "pid (comm) state ppid …": comm may itself hold spaces or parentheses.
    name = stat[stat.find("(") + 1:stat.rfind(")")]
    fields = stat[stat.rfind(")") + 2:].split()
    if name != "cloudflared" or fields[0] == "Z":
        return None
    return fields[19]


def is_tunnel_alive() -> bool:
    """Return True if the saved tunnel PID is still our running cloudflared."""
    if _tunnel_pid is None:
        return False
    if _tunnel_proc is not None and _tunnel_proc.pid == _tunnel_pid:
        return _tunnel_proc.poll() is None
    identity = _tunnel_identity(_tunnel_pid)
    # State files written before the start time was saved have none to compare.
    return identity is not None and _tunnel_started in (None, identity)


def _stop_process(proc: subprocess.Popen) -> None:
    """Terminate *proc*, kill it if it ignores that, and reap it."""
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def _wait_for_tunnel_url(proc: subprocess.Popen, log_path: Path) -> str | None:
    """Return the public URL cloudflared logs, or None on exit or timeout."""
    deadline = time.monotonic() + _TUNNEL_START_TIMEOUT
    while True:
        exited = proc.poll() is not None
        match = _TUNNEL_URL_RE.search(log_path.read_text(errors="replace"))
        if exited:
            return None
        if match:
            return match.group(0)
        if time.monotonic() > deadline:
            return None
        time.sleep(0.1)


def start_cloudflare_tunnel(port: int = SHARE_PORT) -> str | None:
    """Launch a quick Cloudflare Tunnel and return the public URL.

    cloudflared writes to ``data/logs/cloudflared.log`` rather than a pipe: a pipe
    nobody reads fills up and stalls the tunnel, and one whose reader exits kills it.
    Saves the PID to state so the tunnel survives across GUI restarts within a session.

    Args:
        port: Local share-server port to expose.

    Returns:
        Public HTTPS URL string, or None if cloudflared is not available or gave no URL
        in time; it is stopped in that case.
    """
    global _tunnel_pid, _tunnel_proc, _tunnel_started, _tunnel_url
    if not cloudflared_available():
        logger.warning("sharing: cloudflared not found on PATH")
        return None
    with _tunnel_start_lock:
        if is_tunnel_alive():
            logger.info("sharing: tunnel already alive (PID %s)", _tunnel_pid)
            return _tunnel_url

        log_path = paths.LOGS_DIR / "cloudflared.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("wb") as log:
            proc = subprocess.Popen(
                ["cloudflared", "tunnel", "--url", f"http://127.0.0.1:{port}",
                 "--no-autoupdate"],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        url: str | None = None
        try:
            url = _wait_for_tunnel_url(proc, log_path)
        finally:
            if url is None:
                _stop_process(proc)
        if url is None:
            logger.warning("sharing: cloudflared gave no tunnel URL; stopped it, see %s",
                           log_path)
            return None

        with _shares_lock:
            _tunnel_proc = proc
            _tunnel_pid = proc.pid
            _tunnel_started = _tunnel_identity(proc.pid)
            _tunnel_url = url
            for share in _active_shares.values():
                share["tunnel_url"] = url
            _persist()
        logger.info("sharing: tunnel started PID=%s url=%s", proc.pid, url)
        return url


def stop_cloudflare_tunnel() -> None:
    """Stop the saved tunnel process, if it is still ours."""
    global _tunnel_pid, _tunnel_proc, _tunnel_started, _tunnel_url
    if _tunnel_pid is None:
        return
    if is_tunnel_alive():
        if _tunnel_proc is not None and _tunnel_proc.pid == _tunnel_pid:
            _stop_process(_tunnel_proc)
        else:
            try:
                os.kill(_tunnel_pid, 15)
            except OSError:
                pass
        logger.info("sharing: stopped tunnel PID %s", _tunnel_pid)
    with _shares_lock:
        _tunnel_proc = None
        _tunnel_pid = None
        _tunnel_started = None
        _tunnel_url = None
        _persist()


# ── Expiry reaper ─────────────────────────────────────────────────────────────

def _reaper_loop() -> None:
    while True:
        time.sleep(_REAPER_INTERVAL)
        # The loop body must never raise: this thread is started once at import
        # and has no restart path, so an uncaught exception (e.g. a corrupt
        # expires_at) would silently disable share expiry for the whole session.
        try:
            now = datetime.now(UTC)
            expired = []
            with _shares_lock:
                for token, share in list(_active_shares.items()):
                    try:
                        exp = datetime.fromisoformat(share["expires_at"])
                    except (KeyError, TypeError, ValueError):
                        logger.warning("sharing: share %s has invalid expires_at; reaping it",
                                    token[:8])
                        expired.append(token)
                        continue
                    if exp.tzinfo is None:
                        exp = exp.replace(tzinfo=UTC)
                    if exp <= now:
                        expired.append(token)
            for token in expired:
                revoke_share(token)
            if expired:
                logger.info("sharing: reaped %d expired share(s)", len(expired))
        except Exception:
            logger.exception("sharing: reaper iteration failed; retrying next interval")


threading.Thread(target=_reaper_loop, name="share-reaper", daemon=True).start()


# ── HTML file listing page ────────────────────────────────────────────────────

_LISTING_HTML = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LosslessBob Share</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:system-ui,sans-serif;background:#111;color:#ddd;padding:24px}}
h1{{font-size:1.2rem;margin-bottom:4px;color:#fff}}
.meta{{font-size:.82rem;color:#888;margin-bottom:20px}}
.expired{{color:#f87171;font-weight:600}}
.dl-all{{display:inline-block;margin-bottom:18px;padding:8px 18px;background:#3b82f6;
  color:#fff;border-radius:6px;text-decoration:none;font-weight:600;font-size:.9rem}}
.dl-all:hover{{background:#2563eb}}
table{{width:100%;border-collapse:collapse;font-size:.85rem}}
th{{text-align:left;padding:8px 12px;color:#888;border-bottom:1px solid #333;
  font-size:.75rem;text-transform:uppercase;letter-spacing:.06em}}
td{{padding:8px 12px;border-bottom:1px solid #222;vertical-align:middle}}
td.sz{{color:#888;text-align:right;font-variant-numeric:tabular-nums}}
a.dl{{color:#60a5fa;text-decoration:none}}
a.dl:hover{{text-decoration:underline}}
</style>
</head>
<body>
<h1>LosslessBob Share — LB-{lb_number}</h1>
<div class="meta">
  Expires: <span id="exp"></span>
  &nbsp;·&nbsp; {file_count} files
</div>
<a class="dl-all" href="zip">⬇ Download All as ZIP</a>
<table>
<thead><tr><th>File</th><th style="text-align:right">Size</th></tr></thead>
<tbody>
{rows}
</tbody>
</table>
<script>
const exp=new Date("{expires_at}");
function fmt(){{
  const s=Math.floor((exp-Date.now())/1000);
  if(s<=0){{document.getElementById('exp').textContent='Expired';
    document.getElementById('exp').className='expired';return;}}
  const h=Math.floor(s/3600),m=Math.floor((s%3600)/60);
  document.getElementById('exp').textContent=h+'h '+m+'m';
}}
fmt();setInterval(fmt,60000);
</script>
</body>
</html>"""


def render_listing(token: str, share: dict, base_url: str) -> str:
    """Render the self-contained HTML file listing for a share.

    Args:
        token: Share token.
        share: Share dict from _active_shares.
        base_url: Absolute URL prefix for this share (no trailing slash).

    Returns:
        HTML string.
    """
    folder = Path(share["folder_path"])
    lb = share.get("lb_number") or "?????"

    def _human(n: int) -> str:
        for unit in ("B", "KB", "MB", "GB"):
            if n < 1024:
                return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
            n //= 1024
        return f"{n:.1f} TB"

    rows = []
    for fname in share["files"]:
        fpath = folder / fname
        try:
            sz = _human(fpath.stat().st_size)
        except OSError:
            sz = "?"
        row = (
            f'<tr><td><a class="dl" href="file/{quote(fname)}">{escape(fname)}</a></td>'
            f'<td class="sz">{sz}</td></tr>'
        )
        rows.append(row)

    return _LISTING_HTML.format(
        lb_number=lb,
        file_count=len(share["files"]),
        expires_at=share["expires_at"],
        rows="\n".join(rows),
    )
