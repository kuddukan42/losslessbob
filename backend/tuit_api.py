"""Client for TUIT's uploader API (``/api/v1/*``).

This is the API the tracker's own Windows app uses (read from v0.5.83 on
2026-12-27). Every call is authorised by the account's 32-hex passkey in an
``X-Passkey`` header, so no web login or CSRF token is involved.

The passkey is a bearer secret: it goes only to :data:`BASE_URL`, redirects are
never followed (``requests`` would carry the header to the new host), and it is
never logged.
"""
from __future__ import annotations

import logging
import re
import time

import requests

from backend.credentials import SERVICE_TUIT_RSS, get_credentials
from backend.tuit_scraper import BASE_URL, DEFAULT_DELAY, USER_AGENT

logger = logging.getLogger(__name__)

API_ROOT = f"{BASE_URL}/api/v1"
MAX_RETRIES = 3
MAX_WAIT_S = 120
DEFAULT_WAIT_S = 20

_PASSKEY_RE = re.compile(r"[0-9a-fA-F]{32}")


class TuitApiError(RuntimeError):
    """A TUIT API call that gave no usable answer."""


def stored_passkey() -> str:
    """Return the account passkey from the keyring, or "" when none is stored."""
    for value in get_credentials(SERVICE_TUIT_RSS):
        if value and _PASSKEY_RE.fullmatch(value.strip()):
            return value.strip()
    return ""


class TuitApi:
    """One account's view of the uploader API.

    Args:
        passkey: 32-hex account passkey; read from the keyring when empty.
        delay: Seconds to leave between two requests.

    Raises:
        TuitApiError: No usable passkey.
    """

    def __init__(self, passkey: str = "", delay: float = DEFAULT_DELAY) -> None:
        passkey = passkey or stored_passkey()
        if not _PASSKEY_RE.fullmatch(passkey):
            raise TuitApiError(
                "no TUIT passkey stored — run tools/tuit_sync.py --set-rss-key"
            )
        self._session = requests.Session()
        self._session.headers.update({
            "User-Agent": USER_AGENT, "Accept": "application/json", "X-Passkey": passkey,
        })
        self._delay = delay
        self._last = 0.0

    def _request(self, method: str, path: str, **kwargs) -> requests.Response:
        """Send one request, waiting out HTTP 429 the way the official app does."""
        kwargs.setdefault("timeout", 30)
        for attempt in range(MAX_RETRIES + 1):
            pause = self._delay - (time.monotonic() - self._last)
            if pause > 0:
                time.sleep(pause)
            try:
                resp = self._session.request(
                    method, f"{API_ROOT}/{path}", allow_redirects=False, **kwargs)
            except requests.RequestException as exc:
                raise TuitApiError(f"{path}: {type(exc).__name__}") from exc
            finally:
                self._last = time.monotonic()
            if resp.status_code != 429 or attempt == MAX_RETRIES:
                return resp
            after = resp.headers.get("Retry-After", "")
            wait = min(int(after), MAX_WAIT_S) if after.isdigit() and int(after) \
                else DEFAULT_WAIT_S
            logger.info("TUIT is rate-limiting; waiting %ds", wait)
            time.sleep(wait)
        raise AssertionError("unreachable")

    def _get_json(self, path: str, params: dict) -> dict:
        resp = self._request("GET", path, params=params)
        if resp.status_code != 200:
            raise TuitApiError(f"{path}: HTTP {resp.status_code}")
        try:
            body = resp.json()
        except ValueError as exc:
            raise TuitApiError(f"{path}: unreadable reply") from exc
        if not isinstance(body, dict) or not body.get("ok"):
            raise TuitApiError(f"{path}: the tracker did not answer ok")
        return body

    def show_lookup(self, **params) -> dict:
        """Identify a recording and check whether the tracker already has it.

        Args:
            **params: Any of ``date``, ``ffp_hash``, ``md5_hash``, ``lb_number``,
                ``size`` and ``city``; empty values are left out.

        Returns:
            Dict with ``existing`` (shows on the date), ``suggestion``, ``lb``
            (the catalogue row), ``on_tracker`` (the same audio) and
            ``lb_on_tracker`` (the same LB number).
        """
        return self._get_json("show-lookup", {k: v for k, v in params.items() if v})

    def lb_files(self, lb_number: int) -> list[dict]:
        """Return the file hashes Lossless Bob holds for an LB number."""
        return self._get_json("lb-files", {"lb_number": lb_number}).get("files") or []

    def upload(self, fields: dict, files: list[tuple]) -> tuple[int, dict]:
        """POST a recording. The only call here that writes to the tracker.

        Args:
            fields: Text fields.
            files: ``requests`` multipart tuples, with their content as bytes so
                that a rate-limited attempt can be repeated.

        Returns:
            ``(status_code, body)``; ``body`` is {} when the reply is not JSON.
        """
        resp = self._request("POST", "upload", data=fields, files=files, timeout=120)
        try:
            body = resp.json()
        except ValueError:
            body = {}
        return resp.status_code, body if isinstance(body, dict) else {}

    def torrent(self, rec_id: int) -> bytes:
        """Download the tracker's own personalised ``.torrent`` for a recording."""
        resp = self._request("GET", f"torrent/{int(rec_id)}", timeout=60)
        if resp.status_code != 200:
            raise TuitApiError(f"torrent/{rec_id}: HTTP {resp.status_code}")
        if not resp.content.startswith(b"d"):
            raise TuitApiError(f"torrent/{rec_id}: reply is not a .torrent")
        return resp.content
