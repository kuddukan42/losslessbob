"""concert_ranker command-line surface.

    concert_ranker scan      --all | --lb N... | --family N
    concert_ranker calibrate --sample-size 30
    concert_ranker rerank    --scan-id N
    concert_ranker report    --family N | --lb N   [--format json|csv|text]

``rerank`` works entirely from stored ``metric_json`` — it never reads audio,
proving the scan-once guarantee. Run from the repo root:

    .venv/bin/python3 -m concert_ranker.cli rerank --scan-id 1
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import sys

from concert_ranker.config import default_config, extraction_fingerprint
from concert_ranker.lb import repo, source_type

# lb_category values that are definitively not concerts.
# 'unknown' and 'concert' are both kept — unknown is typically an uncategorised
# concert from older LB pages, not a genuinely non-concert recording.
_NON_CONCERT_CATEGORIES = frozenset({
    "studio", "interview", "tv", "compilation", "rehearsal", "radio", "soundcheck",
})

# Recordings shorter than this are almost certainly fragments, not full concerts.
_MIN_CONCERT_DURATION_SEC: int = 30 * 60  # 1800 s

def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )


# ─────────────────────────────────────────────────────────────────────────────
# Worklist construction
# ─────────────────────────────────────────────────────────────────────────────
def _worklist_from_where(lb_filter=None) -> tuple[str, list]:
    """Return the shared ``FROM ... WHERE ...`` fragment + params of the worklist.

    Split out of :func:`collection_worklist` so the eligibility rules (public
    concerts only) live in exactly one place and a *count* of the worklist can
    reuse them without materialising and source-classing 16k rows.

    Args:
        lb_filter: Optional explicit LB-number filter.

    Returns:
        ``(sql_fragment, params)`` — the fragment starts at ``FROM``.
    """
    cats_ph = ",".join("?" * len(_NON_CONCERT_CATEGORIES))
    sql = ("FROM my_collection c "
           "LEFT JOIN entries e ON c.lb_number = e.lb_number "
           "LEFT JOIN lb_master lm ON c.lb_number = lm.lb_number"
           f" WHERE (e.lb_category IS NULL OR e.lb_category NOT IN ({cats_ph}))"
           " AND (lm.lb_status IS NULL OR lm.lb_status = 'public')")
    params: list = list(_NON_CONCERT_CATEGORIES)
    if lb_filter:
        sql += " AND c.lb_number IN ({})".format(",".join("?" * len(lb_filter)))
        params.extend(lb_filter)
    return sql, params


def collection_backlog_count(conn, scan_ids) -> int:
    """Count eligible LBs with no stored metrics under any of *scan_ids*.

    The exact number of folders a ``mode='backlog'`` scan would compute, so the
    Home freshness card's pending pill can never disagree with the scan's own
    ``planned`` (TODO-311). Counting against raw ``my_collection`` instead
    over-reports by every non-concert/non-public row.

    Args:
        conn: An open connection.
        scan_ids: Scans whose measurements count as done — every scan sharing
            the current extraction config, since the planner adopts their rows
            rather than re-measuring. Empty (nothing scanned with this config)
            means everything eligible is pending.

    Returns:
        Number of LBs still to scan.
    """
    where, params = _worklist_from_where()
    ids = [scan_ids] if isinstance(scan_ids, int) else list(scan_ids or [])
    if not ids:
        return int(conn.execute(f"SELECT COUNT(*) {where}", params).fetchone()[0])
    sql = (f"SELECT COUNT(*) {where} AND NOT EXISTS ("
           "SELECT 1 FROM quality_recording_metrics m "
           "WHERE m.lb_number = c.lb_number AND m.scan_id IN ({}))".format(
               ",".join("?" * len(ids))))
    return int(conn.execute(sql, [*params, *ids]).fetchone()[0])


def collection_worklist(conn, lb_filter=None) -> list[tuple]:
    """Build ``(lb, disk_path, source_class)`` from my_collection.

    Non-concert entries (studio, interview, tv, compilation, rehearsal, radio,
    soundcheck) and non-public entries (private/missing/nonexistent in lb_master)
    are silently excluded — the ranker is designed for public concerts only.

    Public (promoted from ``_collection_worklist`` for TODO-306 Phase 2's
    ``backend/ranker_jobs.py``, which reuses this instead of duplicating the
    exclusion logic — duplicating it would drift).
    """
    where, params = _worklist_from_where(lb_filter)
    sql = ("SELECT c.lb_number AS lb, c.disk_path AS disk_path,"
           "       e.description AS description, e.source_chain AS source_chain,"
           "       e.source_type AS source_type " + where)
    out = []
    for r in conn.execute(sql, params):
        cls = source_type.derive_source_class(
            r["description"], r["source_chain"], r["source_type"])
        out.append((int(r["lb"]), r["disk_path"], cls))
    return out


_collection_worklist = collection_worklist  # back-compat alias


def _family_lbs(conn, fam_int_or_id) -> list[int]:
    """LB numbers belonging to a family (accepts the text fam_id)."""
    rows = conn.execute(
        "SELECT lb_number FROM recording_families WHERE fam_id = ?",
        (str(fam_int_or_id),),
    ).fetchall()
    return [int(r["lb_number"]) for r in rows]


# ─────────────────────────────────────────────────────────────────────────────
# Subcommands
# ─────────────────────────────────────────────────────────────────────────────
def cmd_scan(args) -> int:
    from concert_ranker.runner import scan_folders

    conn = repo.connect(args.db)
    repo.ensure_schema(conn)

    lb_filter = None
    if args.lb:
        lb_filter = args.lb
    elif args.family:
        lb_filter = _family_lbs(conn, args.family)
        if not lb_filter:
            print(f"no recordings in family {args.family}", file=sys.stderr)
            return 1
    elif not args.all:
        print("specify --all, --lb N..., or --family ID", file=sys.stderr)
        return 2

    worklist = collection_worklist(conn, lb_filter)
    if not worklist:
        print("no matching recordings in my_collection", file=sys.stderr)
        return 1

    scan_id = args.scan_id or repo.create_scan(
        conn, config=vars(default_config()), notes=args.notes)
    print(f"scan_id={scan_id}: scanning {len(worklist)} recording(s)"
          f"{' via staging' if args.staging_dir else ''}…")
    if args.staging_dir:
        from concert_ranker.runner import group_by_device, run_staged
        run_staged(group_by_device(worklist), args.staging_dir, scan_id,
                   db_path=args.db, n_consumers=args.workers)
        done = repo.done_lbs(conn, scan_id)
        print(f"scanned {len(done & {w[0] for w in worklist})}/{len(worklist)} ok")
    else:
        results = scan_folders(worklist, scan_id, db_path=args.db, workers=args.workers)
        ok = sum(1 for r in results if r["status"] == "done")
        print(f"scanned {ok}/{len(results)} ok")

    # Rank straight after scanning so scores are immediately available.
    rerank(conn, scan_id)
    print(f"ranked scan {scan_id}. Use: concert_ranker report --scan-id {scan_id}")
    return 0


def _inject_dff(conn, metrics: dict) -> None:
    """Augment metrics dicts in-place with dff_vert_occ = log1p(vert_occ).

    Looks up dff_reports for each LB; skips silently if the table doesn't exist
    yet or the LB has no DFF report (the model falls back to its training median).
    """
    import math
    lbs = list(metrics.keys())
    if not lbs:
        return
    try:
        placeholders = ",".join("?" * len(lbs))
        rows = conn.execute(
            "SELECT lb_number, vert_occ FROM dff_reports "
            f"WHERE xref = 0 AND lb_number IN ({placeholders})",
            lbs,
        ).fetchall()
    except Exception:
        return
    for row in rows:
        lb = row[0]
        vert = row[1]
        if lb in metrics and vert is not None:
            metrics[lb]["metrics"]["dff_vert_occ"] = math.log1p(float(vert))


def _inject_text(conn, metrics: dict) -> None:
    """Augment metrics dicts in-place with text features from entries text.

    Text features are DB-derived (no audio rescan needed). Looks up the
    description for each LB in the entries table and merges the result of
    extract_text_features() into the metrics dict. The lossy-lineage flag
    (C32 D1) also reads ``entries.source_chain``. Safe to call even when the
    entries table lacks either column.
    """
    from concert_ranker.features import extract_text
    from concert_ranker.text_features import LOSSY_LINEAGE_KEY, has_lossy_lineage
    lbs = list(metrics.keys())
    if not lbs:
        return
    placeholders = ",".join("?" * len(lbs))
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(entries)")}
        chain_col = "source_chain" if "source_chain" in cols else "NULL"
        rows = conn.execute(
            f"SELECT lb_number, description, {chain_col} FROM entries "
            f"WHERE lb_number IN ({placeholders})",
            lbs,
        ).fetchall()
    except Exception:
        return
    for row in rows:
        lb, description, chain = row[0], row[1], row[2]
        if lb in metrics:
            feats = extract_text(description)
            feats[LOSSY_LINEAGE_KEY] = 1.0 if has_lossy_lineage(chain, description) else 0.0
            metrics[lb]["metrics"].update(feats)


def _filter_non_concerts(conn, metrics: dict) -> int:
    """Remove non-concert LBs from metrics in-place. Returns count removed."""
    lbs = list(metrics.keys())
    if not lbs:
        return 0
    cats_ph = ",".join("?" * len(_NON_CONCERT_CATEGORIES))
    ph = ",".join("?" * len(lbs))
    rows = conn.execute(
        f"SELECT lb_number FROM entries"
        f" WHERE lb_number IN ({ph}) AND lb_category IN ({cats_ph})",
        lbs + list(_NON_CONCERT_CATEGORIES),
    ).fetchall()
    removed = 0
    for (lb,) in rows:
        if lb in metrics:
            del metrics[lb]
            removed += 1
    return removed


def _filter_short_recordings(metrics: dict) -> int:
    """Remove recordings shorter than _MIN_CONCERT_DURATION_SEC from metrics in-place."""
    to_remove = [
        lb for lb, data in metrics.items()
        if (data.get("duration_sec") or 0.0) < _MIN_CONCERT_DURATION_SEC
    ]
    for lb in to_remove:
        del metrics[lb]
    return len(to_remove)


def _filter_non_public(conn, metrics: dict) -> int:
    """Remove private/missing/nonexistent LBs from metrics in-place. Returns count removed."""
    lbs = list(metrics.keys())
    if not lbs:
        return 0
    ph = ",".join("?" * len(lbs))
    rows = conn.execute(
        f"SELECT lb_number FROM lb_master"
        f" WHERE lb_number IN ({ph}) AND lb_status != 'public'",
        lbs,
    ).fetchall()
    removed = 0
    for (lb,) in rows:
        if lb in metrics:
            del metrics[lb]
            removed += 1
    return removed


def count_unscored_rankable(conn, scan_id: int) -> int:
    """Recordings :func:`rerank` would score under *scan_id* but has not. Read-only.

    The SQL twin of rerank's three filters (``_filter_non_concerts``,
    ``_filter_non_public``, ``_filter_short_recordings``) -- keep them in step.
    Recordings rerank skips by design are never counted as unprocessed.

    Args:
        conn: An open ranker connection.
        scan_id: The scan to count against.

    Returns:
        Count of concert, public, >=30-min metrics rows with no score row.
    """
    cats = sorted(_NON_CONCERT_CATEGORIES)
    cats_ph = ",".join("?" * len(cats))
    row = conn.execute(
        "SELECT COUNT(*) FROM quality_recording_metrics m WHERE m.scan_id=? "
        "AND COALESCE(m.duration_sec, 0) >= ? "
        f"AND NOT EXISTS (SELECT 1 FROM entries e WHERE e.lb_number=m.lb_number "
        f"AND e.lb_category IN ({cats_ph})) "
        "AND NOT EXISTS (SELECT 1 FROM lb_master x WHERE x.lb_number=m.lb_number "
        "AND x.lb_status != 'public') "
        "AND NOT EXISTS (SELECT 1 FROM quality_recording_scores s "
        "WHERE s.lb_number=m.lb_number AND s.scan_id=m.scan_id)",
        [scan_id, _MIN_CONCERT_DURATION_SEC, *cats],
    ).fetchone()
    return int(row[0])


def rerank(conn, scan_id: int) -> int:
    """Re-band/rank from stored metrics only (no audio). Returns row count.

    Public (promoted from ``_rerank`` for TODO-306 Phase 2's
    ``backend/ranker_jobs.py`` — see :func:`collection_worklist`).
    """
    from concert_ranker import families

    metrics = repo.load_metrics(conn, scan_id)
    if not metrics:
        return 0
    log = logging.getLogger(__name__)
    skipped_cat = _filter_non_concerts(conn, metrics)
    skipped_priv = _filter_non_public(conn, metrics)
    skipped_dur = _filter_short_recordings(metrics)
    if skipped_cat or skipped_priv or skipped_dur:
        log.info("rerank: skipped %d non-concert, %d non-public, %d short (<30 min)",
                 skipped_cat, skipped_priv, skipped_dur)
    _inject_dff(conn, metrics)
    _inject_text(conn, metrics)
    family_map = families.load_family_map(conn, list(metrics.keys()))
    decades = families.load_decade_map(conn, list(metrics.keys()))
    rows = families.rank_scan(metrics, family_map, decades)
    repo.clear_scores(conn, scan_id)
    repo.write_scores(conn, scan_id, rows)
    return len(rows)


_rerank = rerank  # back-compat alias


def cmd_rerank(args) -> int:
    conn = repo.connect(args.db)
    repo.ensure_schema(conn)
    # Default to the scan backlog runs append to (as ranker_jobs.run_rerank does), not
    # the newest: reranking a small calibration/one-off scan would move the grades.
    scan_id = (args.scan_id
               or repo.reusable_scan_id(conn, extraction_fingerprint(vars(default_config())))
               or repo.latest_scan_id(conn))
    if scan_id is None:
        print("no scans exist", file=sys.stderr)
        return 1
    n = rerank(conn, scan_id)
    print(f"reranked scan {scan_id}: wrote {n} score row(s) from stored metrics")
    return 0


def cmd_calibrate(args) -> int:
    from concert_ranker.calibration import run_calibration

    conn = repo.connect(args.db)
    repo.ensure_schema(conn)
    per_cell = args.per_cell or max(1, args.sample_size // 8)
    classes = tuple(args.classes) if args.classes else None
    report = run_calibration(conn, db_path=args.db, per_cell=per_cell,
                             workers=args.workers, classes=classes,
                             staging_dir=args.staging_dir, by_decade=args.by_decade,
                             ratings=tuple(args.ratings) if args.ratings else None)
    print(json.dumps(report, indent=2, default=str))
    return 0 if "error" not in report else 1


def cmd_report(args) -> int:
    conn = repo.connect(args.db)
    repo.ensure_schema(conn)
    scan_id = args.scan_id or repo.latest_scan_id(conn)
    if scan_id is None:
        print("no scans exist", file=sys.stderr)
        return 1

    scores = repo.load_scores(conn, scan_id)
    if args.lb:
        scores = [s for s in scores if s["lb_number"] in args.lb]
    elif args.family is not None:
        scores = [s for s in scores if s["family_id"] == args.family]

    if args.format == "json":
        print(json.dumps(scores, indent=2, default=str))
    elif args.format == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=[
            "lb_number", "abs_grade", "abs_score", "family_id", "final_score",
            "rank_in_family", "vetoed", "verdict_text"])
        w.writeheader()
        w.writerows(scores)
        print(buf.getvalue(), end="")
    else:
        for s in scores:
            print(f"• {s['verdict_text']}")
    return 0


# ─────────────────────────────────────────────────────────────────────────────
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="concert_ranker", description=__doc__)
    p.add_argument("--db", default=None, help="path to losslessbob.db (default: app DB)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("scan", help="scan recordings → raw metrics + ranking")
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--all", action="store_true", help="scan the whole collection")
    g.add_argument("--lb", type=int, nargs="+", help="scan specific LB numbers")
    g.add_argument("--family", help="scan one family (fam_id)")
    sp.add_argument("--scan-id", type=int, default=None,
                    help="append to an existing scan instead of creating one")
    sp.add_argument("--workers", type=int, default=16)
    sp.add_argument("--staging-dir", default=None,
                    help="copy folders here (fast scratch) before decoding "
                         "(one producer per drive); recommended for the full corpus")
    sp.add_argument("--notes", default=None)
    sp.set_defaults(func=cmd_scan)

    cp = sub.add_parser("calibrate", help="fit thresholds against rated samples")
    cp.add_argument("--sample-size", type=int, default=30,
                    help="approx total recordings (per-cell derived as size//8)")
    cp.add_argument("--per-cell", type=int, default=None,
                    help="explicit max recordings per (rating, source_class) cell")
    cp.add_argument("--classes", nargs="+", default=None,
                    choices=("AUD", "SBD", "FM", "UNKNOWN"),
                    help="restrict sample to these source classes")
    cp.add_argument("--by-decade", action="store_true",
                    help="large decade × tier × class sample (all decades, all "
                         "bad-tier); --per-cell caps the good/mid cells")
    cp.add_argument("--ratings", nargs="+", default=None,
                    help="restrict to these exact ratings (e.g. C+ C C-), "
                         "stratified by decade × rating × class — fills a tier")
    cp.add_argument("--staging-dir", default=None,
                    help="copy folders here (fast scratch) before decoding")
    cp.add_argument("--workers", type=int, default=8)
    cp.set_defaults(func=cmd_calibrate)

    rp = sub.add_parser("rerank", help="re-band/rank from stored metrics (no rescan)")
    rp.add_argument("--scan-id", type=int, default=None)
    rp.set_defaults(func=cmd_rerank)

    rep = sub.add_parser("report", help="print scores/verdicts")
    rep.add_argument("--scan-id", type=int, default=None)
    rep.add_argument("--lb", type=int, nargs="+")
    rep.add_argument("--family", type=int, default=None)
    rep.add_argument("--format", choices=("text", "json", "csv"), default="text")
    rep.set_defaults(func=cmd_report)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    _setup_logging(getattr(args, "verbose", False))
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
