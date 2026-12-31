#!/usr/bin/env python3
"""Daily quick check of the collection: missing, changed and new files.

Reads names, sizes and dates only; a file is opened only when those moved.
A desktop notification is shown while anything is wrong, or when the check
itself could not run. The File Integrity screen shows the same list.

  .venv/bin/python3 tools/collection_check.py                 # check, notify, report
  .venv/bin/python3 tools/collection_check.py --quiet         # no notification
  .venv/bin/python3 tools/collection_check.py --accept "LB-Public/1991/..."   # path or folder
"""
from __future__ import annotations

import argparse
import csv
import logging
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import collection_check as cc  # noqa: E402
from backend.paths import DATA_DIR  # noqa: E402

REPORT = DATA_DIR / "exports" / "collection_check" / "problems.csv"
logger = logging.getLogger("collection_check")


def notify(title: str, body: str) -> None:
    """Show a desktop notification that stays until dismissed."""
    try:
        subprocess.run(["notify-send", "-u", "critical", "-a", "LosslessBob", title, body],
                       check=False, timeout=10)
    except (OSError, subprocess.SubprocessError):
        logger.exception("notification failed")


def summary(result: dict) -> tuple[str, str] | None:
    """Return the notification's title and text, or None when all is well."""
    found = result["problems"]
    if not found:
        return None
    parts = [f"{result[k]} {k}" for k in ("missing", "changed") if result[k]]
    audio = sum(p["audio"] for p in found)
    folders = list(dict.fromkeys(p["rel"].rsplit("/", 1)[0].split("/")[-1] for p in found))
    lines = [f"{audio} audio file(s), {result['fresh']} new since the last check", *folders[:4]]
    if len(folders) > 4:
        lines.append(f"and {len(folders) - 4} more folder(s)")
    return "Collection: " + ", ".join(parts) + " file(s)", "\n".join(lines)


def write_report(found: list[dict], path: Path = REPORT) -> None:
    """Write the open problems as a CSV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Problem", "File", "Audio", "Detail", "First seen"])
        writer.writerows([p["kind"], p["rel"], "yes" if p["audio"] else "", p["detail"],
                          p["first_seen"]] for p in found)


def main() -> int:
    """Run the check, or accept files as they are now."""
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--quiet", action="store_true", help="no desktop notification")
    parser.add_argument("--accept", nargs="+", metavar="PATH",
                        help="take these files or folders as right in their present state")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.accept:
        wanted = [a.strip("/") for a in args.accept]
        rels = [p["rel"] for p in cc.problems()
                if any(p["rel"] == w or p["rel"].startswith(w + "/") for w in wanted)]
        logger.info("accepted %d file(s)", cc.accept(rels))
        write_report(cc.problems())
        return 0
    try:
        result = cc.check()
    except OSError as exc:
        logger.error("check not possible: %s", exc)
        cc.record_failure(str(exc))
        if not args.quiet:
            notify("Collection check could not run", str(exc))
        return 1
    write_report(result["problems"])
    logger.info("%d files in %.0f s: %d missing, %d changed, %d new, %d moved, %d re-dated",
                *(result[k] for k in ("files", "seconds", "missing", "changed", "new",
                                      "moved", "redated")))
    for problem in result["problems"][:50]:
        logger.warning("%s: %s (%s)", problem["kind"], problem["rel"], problem["detail"])
    if not args.quiet and (message := summary(result)):
        notify(*message)
    return 0


if __name__ == "__main__":
    sys.exit(main())
