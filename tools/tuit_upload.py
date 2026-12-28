#!/usr/bin/env python3
"""Post a recording to TUIT and seed it.

Dry run by default: the payload is composed, the torrent, preview clip and
spectrogram are made and every gap is reported, but nothing is sent.
``--apply`` is the only flag that POSTs, and it refuses while anything is
listed under "Blocked".

Examples:
    # See exactly what would be submitted for LB-00707, no torrent hashing
    .venv/bin/python3 tools/tuit_upload.py 707 --no-torrent --no-media

    # Full dry run: build the .torrent, clip and spectrogram, list blockers
    .venv/bin/python3 tools/tuit_upload.py 707

    # Actually upload and hand it to qBittorrent
    .venv/bin/python3 tools/tuit_upload.py 707 --apply | tee tuit_upload.log
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import db as database  # noqa: E402
from backend import tracker_seed, tuit_api, tuit_upload  # noqa: E402

logger = logging.getLogger("tuit_upload")

#: Fields worth showing first in the dry-run dump — the ones a curator checks.
FIELD_ORDER = (
    "lb_number", "lb_verified", "show_id", "show_date", "venue", "city", "state",
    "country", "tour", "source_type", "format", "audio_quality", "bit_depth",
    "sample_rate", "taper", "mastered_by", "equipment", "recording_position",
    "lineage", "description", "tags", "allow_partial", "remaster",
)


def _build_parser() -> argparse.ArgumentParser:
    """Return the CLI argument parser."""
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("lb_number", type=int, help="LB number to upload.")
    p.add_argument("--apply", action="store_true",
                   help="Actually POST the upload. Without this nothing is sent.")
    p.add_argument("--folder", default="",
                   help="Override the source folder (default: the collection folder).")
    p.add_argument("--no-torrent", action="store_true",
                   help="Skip generating the .torrent (faster dry run; cannot --apply).")
    p.add_argument("--no-media", action="store_true",
                   help="Skip the preview clip and spectrogram.")
    p.add_argument("--no-seed", action="store_true",
                   help="Upload but do not hand the torrent to qBittorrent.")
    p.add_argument("--allow", action="append", default=[], metavar="CODE",
                   choices=sorted(tuit_upload.WAIVABLE),
                   help="Overrule one blocker; repeatable. One of: %(choices)s.")
    p.add_argument("--no-overlay", action="store_true",
                   help="Refuse to seed from an assembled overlay folder.")
    p.add_argument("--paused", action="store_true",
                   help="Add the torrent to qBittorrent stopped.")
    p.add_argument("--set", action="append", default=[], metavar="FIELD=VALUE",
                   help="Override or add one form field; repeatable.")
    p.add_argument("--json", action="store_true",
                   help="Print the payload as JSON instead of a table.")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def _parse_overrides(pairs: list[str]) -> dict[str, str]:
    """Split ``FIELD=VALUE`` strings from the CLI.

    Args:
        pairs: Raw ``--set`` values.

    Returns:
        Field name to value.

    Raises:
        ValueError: A value has no ``=``.
    """
    out = {}
    for raw in pairs:
        key, sep, value = raw.partition("=")
        if not sep:
            raise ValueError(f"--set {raw!r}: expected FIELD=VALUE")
        out[key.strip()] = value
    return out


def _print_payload(payload: tuit_upload.UploadPayload) -> None:
    """Print a composed payload as an aligned field table."""
    fields = payload.fields
    print(f"\n  LB-{payload.lb_number:05d}   {payload.source_folder}")
    show = payload.show
    if show:
        label = " — ".join(str(show[k]) for k in ("venue", "city", "set_label") if show.get(k))
        print(f"  show      /shows/{show['show_id']}  {label}")
    else:
        print("  show      not matched")
    print()
    ordered = [k for k in FIELD_ORDER if k in fields]
    ordered += [k for k in fields if k not in FIELD_ORDER]
    for key in ordered:
        value = str(fields[key]).replace("\n", " ⏎ ")
        if len(value) > 110:
            value = value[:107] + "…"
        print(f"    {key:20} {value}")
    print()
    for name, value in (("notes from", payload.info_path), ("torrent", payload.torrent_path),
                        ("info_hash", payload.info_hash), ("preview", payload.sample_path),
                        ("spectrogram", payload.spectrogram_path)):
        print(f"    {name:20} {value or '— none —'}")
    print(f"    {'images':20} {', '.join(p.name for p in payload.images) or '— none —'}")
    if payload.lb_check:
        check = payload.lb_check
        print(f"    {'lb check':20} {check['status']}, {check['matched']} track(s) match")


def main(argv: list[str] | None = None) -> int:
    """Compose, show and optionally post one TUIT upload.

    Args:
        argv: Argument vector; ``sys.argv[1:]`` when omitted.

    Returns:
        Process exit code — 0 on success, 1 on any refusal or failure.
    """
    args = _build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )

    if args.apply and args.no_torrent:
        logger.error("--apply needs a .torrent; drop --no-torrent")
        return 1

    # init_db also binds the write queue every DB write in this path goes through.
    database.init_db()

    try:
        api = tuit_api.TuitApi()
    except tuit_api.TuitApiError as exc:
        logger.warning("%s", exc)
        api = None

    try:
        payload = tuit_upload.prepare_upload(
            args.lb_number,
            api=api,
            source_folder=args.folder,
            make_torrent=not args.no_torrent,
            make_media=not args.no_media,
            overrides=_parse_overrides(args.set),
        )
    except (RuntimeError, ValueError) as exc:
        logger.error("%s", exc)
        return 1

    if args.json:
        print(json.dumps(payload.as_dict(), indent=2, ensure_ascii=False))
    else:
        _print_payload(payload)

    if payload.warnings and not args.json:
        print("\n  Warnings:")
        for warning in payload.warnings:
            print(f"    ! {warning}")
    if payload.blockers and not args.json:
        print("\n  Blocked:")
        for code, reason in payload.blockers.items():
            waived = "  (overruled)" if code in args.allow else ""
            print(f"    x {code}: {reason}{waived}")

    if not args.apply:
        if not args.json:
            print("\n  DRY RUN — nothing was sent. Re-run with --apply to upload.\n")
        return 0
    if api is None:
        logger.error("refusing to --apply without a passkey")
        return 1

    result = tuit_upload.post_upload(api, payload, allow=set(args.allow))
    if not result["ok"]:
        logger.error("upload refused: %s", result["error"])
        return 1
    print(f"\n  UPLOADED  {result['url']}")
    for note in result["notes"]:
        print(f"    ! {note}")

    if args.no_seed:
        return 0

    opts = tracker_seed.SeedOptions(
        tracker="tuit", overlay=not args.no_overlay, paused=args.paused,
    )
    seeded = tuit_upload.seed_uploaded(api, payload, result["rec_id"], opts)
    status = "SEEDING" if seeded.get("ok") else "NOT SEEDED"
    print(f"  {status}  {seeded.get('reason', '')} {seeded.get('error', '')}".rstrip())
    return 0 if seeded.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
