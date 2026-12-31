"""Taper attribution engine — Phase 1: schema seeding via Layer 0 (direct
extraction) and Layer 1 (same-source propagation).

See ``archive/specs/FABLE_TAPER_ATTRIBUTION.md`` for the design and
``instructions/SPEC_INTEGRATION_NOTES.md`` findings F2/F3/F5/F6, which amend
and override the spec where noted:

- F2: ``taper_attributions`` is USER-tier (recomputed locally, never exported).
  Curator decisions live in the MASTER-tier ``taper_confirmations`` table
  instead, which :func:`recompute` reads first every run.
- F3: evidence records share a common core ``{"kind": str, "detail": str}``
  plus optional extras (``via_lb``, ``fam_id``, ``score``). ``kind`` is free
  text, no CHECK constraint.
- F5: freshening ``entry_lineage`` (via ``tools/parse_lineage.py``) is the
  caller's responsibility — see ``tools/attribute_tapers.py``, which always
  refreshes lineage before calling :func:`recompute`.
- F6: the same-source graph traversal here is local to this module by design;
  it is intentionally NOT shared with the (differently-semantic) ranking
  spec's derived_from traversal.

Confidence tiers (spec §3):
    confirmed  — curator-approved (``taper_confirmations`` 'confirm' row), or
                 direct evidence from the entry's own text: an explicit
                 "Taper:" label, or a legendary/net-taper series code
                 (lta-ltz, nta-ntz).
    propagated — inherited from a confirmed (or already-propagated) node via
                 a same-source edge (a recording family merged at conf >= 0.5
                 and not review-flagged, or entry_lineage same_as_lb /
                 derived_from_lb), or a handle in the entry's own description
                 bound to a taper-context phrase ("recorded by X"). A handle
                 anywhere else in the text is not evidence (BUG-344).
    inferred   — vocabulary fingerprints (Layer 2, ``backend.taper_fingerprints``).
                 Implemented but gated OFF in :func:`recompute` via
                 ``taper_fingerprints.LAYER2_ENABLED`` (2026-07-15 calibration
                 verdict — see that flag's comment); no rows are produced
                 until it is flipped after sign-off.

Entry point is :func:`recompute`.
"""
from __future__ import annotations

import heapq
import json
import logging
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from backend import db as _db
from backend.db import (
    _KNOWN_TAPER_ALIASES,
    _normalise_alias_key,
    _normalise_taper,
    get_connection,
    get_write_queue,
    init_db,
)

log = logging.getLogger(__name__)

# NOTE: taper_fingerprints (Layer 2) is imported further down this file,
# after _DSU / _evidence / _row are defined, not here alongside the other
# imports. taper_fingerprints imports *this* module back (as a module object,
# not specific names) to reuse those helpers, so importing it before they
# exist would break at import time; see taper_fingerprints.py's module
# docstring for the full explanation.

# _TAPER_UNIVERSE (locked decision, defined in backend.db so the Library grid's
# is_known_taper() check shares the exact same set): canonical values of
# _KNOWN_TAPER_ALIASES, excluding anything in _NOT_TAPER (e.g. dolphinsmile —
# an uploader/curator, not a taper; mentions of him are uploader credit, not
# taper evidence). Deliberately NOT imported by name here (unlike
# _KNOWN_TAPER_ALIASES, a dict mutated in place): backend.db.reload_taper_aliases
# (TODO-241) reassigns _TAPER_UNIVERSE to a new frozenset on every reload, and a
# `from ... import` binding would keep pointing at the stale object. Every use
# below goes through the `_db` module reference instead so a reload always
# propagates; module-level __getattr__ at the bottom of this file forwards the
# same way for external attribute access (e.g. existing tests referencing
# taper_attribution._TAPER_UNIVERSE).

# Legendary Taper (lta..ltz) / Net Taper (net taper a..z) series codes, in the
# canonical form _normalise_taper() produces. These are unambiguous formal
# designations, so Layer 0 always treats them as 'confirmed' regardless of
# whether an explicit "Taper:" label is also present.
_SERIES_CODE_RE = re.compile(r'^(?:lt[a-z]|net taper [a-z])$')

# Pulls the candidate taper name out of a conflict evidence record's detail
# string, e.g. "component candidate taper 'net taper j' via LB-6083" -> "net
# taper j". Used to classify a conflict as series-vs-series (§ list_attributions).
_CONFLICT_CAND_RE = re.compile(r"candidate taper '([^']+)'")

# A taper-context phrase that must sit directly before a handle for a Layer-0
# mention to count (QC rule R-T1, BUG-344). An optional article or "the
# legendary"-style adjective may sit between phrase and handle.
_TAPER_CONTEXT_PREFIX = (
    r'(?:\b(?:taped|recorded|recording|master)\s+by|\btaper\s*[:\-]?)'
    r'\s*(?:the\s+)?(?:["\']?legendary["\']?\s+)?'
)

# Ordinary first names in the vocabulary: with a surname behind them they are someone else.
_FIRST_NAMES = frozenset({"steve", "jonathan", "elliot", "sebastian", "alejandro", "oscar",
                          "armin", "ronny", "billie", "theodore", "duckman", "remnant"})

# Whose tapes these are, not who recorded them: LB's text puts "cb", "jf", "pl", "mk",
# "gs" or "sm" in front of the series taper ("cb, legendary taper D"), and cb's 1987 tapes
# are LTB's, his 1986 ones LTD's. Such a credit yields to a series taper on the same
# recording unless the text states it (TODO-339).
SOURCE_HANDLES = frozenset({"cb", "jf", "pl", "mk", "gs", "sm"})

# Two names of one person (tj, 2026-12-31): credits are stored under the second. Not an
# alias, because LB's bare "cb" stays a label that yields to another series taper.
SAME_PERSON = {"cb": "ltd"}

# "lta 48k", "LTA remaster" and "transfer by lta" name the person who made that transfer
# (some 85 entries, most of them "taper: unknown"). LTA the taper counts only when stated.
_TRANSFER_HANDLES = frozenset({"lta"})

# Layer 1 floods a taper only through a family TapeMatch merged at this
# confidence or better, and never through a review-flagged one (QC rule R-T2,
# BUG-344). Families with NULL conf are singletons, which never propagate anyway.
FAMILY_MIN_CONF = 0.5

# Reverse index: canonical taper -> raw alias keys, used to find a snippet of
# description text around a bare handle mention for Layer-0 'mention' evidence.
_ALIAS_KEYS_BY_CANONICAL: dict[str, list[str]] = defaultdict(list)


def _rebuild_alias_index() -> None:
    """Rebuild :data:`_ALIAS_KEYS_BY_CANONICAL` from the current
    :data:`_KNOWN_TAPER_ALIASES`.

    Called once at import time (below) and again at the top of every
    :func:`recompute`, so a user alias add/remove (TODO-241,
    ``backend.db.reload_taper_aliases``) is reflected in mention-snippet
    lookups without this module needing to be reloaded.
    """
    _ALIAS_KEYS_BY_CANONICAL.clear()
    for _key, _canonical in _KNOWN_TAPER_ALIASES.items():
        _ALIAS_KEYS_BY_CANONICAL[_canonical].append(_key)
    # Longest keys first so multi-word phrases are preferred over short substrings.
    for _canonical in _ALIAS_KEYS_BY_CANONICAL:
        _ALIAS_KEYS_BY_CANONICAL[_canonical].sort(key=len, reverse=True)


_rebuild_alias_index()


def __getattr__(name: str):
    """PEP 562 module attribute fallback for ``_TAPER_UNIVERSE``.

    ``_TAPER_UNIVERSE`` lives in :mod:`backend.db` and is reassigned (not
    mutated) on every :func:`backend.db.reload_taper_aliases` call. Forwarding
    external attribute access here — rather than binding a name at import time
    that would go stale after a reload — keeps ``taper_attribution._TAPER_UNIVERSE``
    (used by existing tests/consumers) always current.
    """
    if name == "_TAPER_UNIVERSE":
        return _db._TAPER_UNIVERSE
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# ── Small helpers ─────────────────────────────────────────────────────────────

def _run_write(fn, db_path: str | None):
    """Route a write callable through the write queue, matching the BUG-246
    guard used elsewhere (song_index.py, setlist_fingerprint.py): the write
    queue singleton is first-caller-wins, so under pytest (each test its own
    temp DB) it may be bound to a different DB than *db_path*.
    """
    queue = get_write_queue()
    if db_path is not None and str(Path(db_path).resolve()) != str(Path(queue.db_path).resolve()):
        log.warning(
            "taper_attribution: write queue bound to %s but this write targets %s"
            " — writing directly", queue.db_path, db_path,
        )
        conn = get_connection(db_path)
        with conn:
            return fn(conn)
    return queue.execute(fn)


def _log_decision(
    c: sqlite3.Connection,
    lb: int,
    action: str,
    taper: str | None,
    source: str,
    note: str | None,
) -> None:
    """Append one ``taper_decision_log`` row, capturing the pre-write state.

    Must be called *before* the ``taper_confirmations`` upsert in the same
    transaction — it reads that table to fill prev_action/prev_taper, which is
    what makes :func:`revert_decision` possible without a full recompute.

    Args:
        c: The write connection for the enclosing transaction.
        lb: LB number the decision applies to.
        action: 'confirm' / 'reject' / 'unresolved' / 'revert'.
        taper: Canonical taper the decision applies to, if one was resolved.
        source: Origin of the write — 'ui' / 'bulk' / 'cli' / 'revert'.
        note: Optional free-text curator note.
    """
    prev = c.execute(
        "SELECT action, taper_normalised FROM taper_confirmations WHERE lb_number=?",
        (lb,),
    ).fetchone()
    c.execute(
        """INSERT INTO taper_decision_log
               (lb_number, action, taper_normalised, prev_action, prev_taper, source, note)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (lb, action, taper,
         prev["action"] if prev else None,
         prev["taper_normalised"] if prev else None,
         source, note),
    )


def _evidence(kind: str, detail: str, **extras) -> dict:
    """Build one evidence record: common core + optional non-None extras (F3)."""
    rec: dict = {"kind": kind, "detail": detail}
    for k, v in extras.items():
        if v is not None:
            rec[k] = v
    return rec


def _is_series_vs_series(taper_normalised: str, evidence: list[dict]) -> bool:
    """Whether a conflict pits only formal taper *series* against each other.

    Series-vs-series conflicts (e.g. ``net taper f`` vs ``net taper i``, ``ltg``
    vs ``net taper a``) are two *legitimate* tapers landing on one over-merged
    ``recording_families`` family — a TapeMatch family-split problem (TODO-234),
    not something the curator can resolve in the hand-review queue (rejecting
    either candidate discards a real taper). The mention-vs-mention conflicts are
    the genuine hand queue. Classification: the row's own taper plus every
    contesting candidate parsed from the conflict evidence all match
    :data:`_SERIES_CODE_RE`.

    Args:
        taper_normalised: The row's canonical taper (one candidate in the contest).
        evidence: Parsed evidence records; conflict details name the others.

    Returns:
        True if every candidate in the conflict is a series code.
    """
    candidates = {taper_normalised}
    for rec in evidence:
        if rec.get("kind") == "conflict":
            m = _CONFLICT_CAND_RE.search(rec.get("detail", ""))
            if m:
                candidates.add(m.group(1))
    return bool(candidates) and all(_SERIES_CODE_RE.match(c) for c in candidates)


def _row(taper: str, tier: str, evidence: list[dict]) -> dict:
    """Build an in-memory attribution row (mirrors the taper_attributions columns)."""
    return {"taper": taper, "tier": tier, "conflict": 0, "evidence": evidence, "confirmed_at": None}


def _mention_snippet(description: str, canonical_taper: str, radius: int = 40) -> str | None:
    """Find a short context snippet around a bare mention of *canonical_taper*.

    Args:
        description: Entry description text.
        canonical_taper: Canonical taper name (a value in _KNOWN_TAPER_ALIASES).
        radius: Characters of context on each side of the match.

    Returns:
        A trimmed snippet, or None if no alias for this taper appears in the
        first 600 chars (the same window extract_taper_and_source scans).
    """
    window = (description or "")[:600]
    for key in _ALIAS_KEYS_BY_CANONICAL.get(canonical_taper, ()):
        pattern = re.compile(r'\b' + re.escape(key) + r'\b', re.IGNORECASE)
        m = pattern.search(window)
        if m:
            start = max(0, m.start() - radius)
            end = min(len(window), m.end() + radius)
            return re.sub(r'\s+', ' ', window[start:end]).strip()
    return None


def mention_has_taper_context(description: str, canonical_taper: str) -> bool:
    """Whether a mention of *canonical_taper* is bound to a taping claim (QC rule R-T1).

    A handle that merely appears in the text is not taper evidence: 'mm' matches
    the gear name 'MM-EBM-1' and 'spot' matches 'another spot of discontinuity'.
    The mention counts only when a taper-context phrase sits directly before the
    alias — 'taped by', 'recorded by', 'recording by', 'master by', or 'taper'
    ('Taper: X', 'legendary taper jf'). 'mastered by' and 'transferred by' name
    whoever worked the tape later, not the taper, so they don't count.

    Args:
        description: Entry description text; only the first 600 chars are read,
            the same window extract_taper_and_source scans.
        canonical_taper: Canonical taper name (a value in _KNOWN_TAPER_ALIASES).

    Returns:
        True if any alias of the taper follows a taper-context phrase.
    """
    window = (description or "")[:600]
    for key in _ALIAS_KEYS_BY_CANONICAL.get(canonical_taper, ()):
        pattern = re.compile(
            _TAPER_CONTEXT_PREFIX + r'\b' + re.escape(key) + r'\b', re.IGNORECASE
        )
        if any(not _QUOTED_SET_RE.search(window[:m.end()][:-len(key)])
               for m in pattern.finditer(window)):
            return True
    return False


# "recorded by X" / "recording by X" / "a X recording" -- the bound forms of an
# explicit credit (plan E5). Unlike "Taper:" and "taped ... by", these phrases
# also appear around other people's work ("mixed by", "a different recording"),
# so they confirm a taper only when the handle itself is the one they name.
# "Recorded by: soomlos" is the same credit with a label colon, and
# "Source: soomlos" names the taper directly (tj, 2026-12-14) -- both only when
# the handle itself follows.
# The credit may name a second job ("Recorded and compiled by", "taped + mastered
# by"), the page's line break may have left a comma after the label, and the handle
# may stand in quotes ('Source:, "Hide" recording').
_LABEL_END = r'\s*,?\s*["\']?(?:the\s+)?'
_BOUND_CREDIT_PREFIX = (
    r'\b(?:recording|(?:recorded|taped)(?:\s*(?:,|&|\+|\band\b)\s*[a-z]+){0,2})\s+by\s*[:\-]?'
    + _LABEL_END)
_SOURCE_CREDIT_PREFIX = r'\bsource\s*[:\-]' + _LABEL_END
# A handle glued to a model number is gear, not a taper: "Source: MM-HLSC-2
# cardioids", "Source: Radio Shack 33-1065 stereo mic".
# "mis-described as 'Source: BW version'" (LB-01630) talks about another copy.
_NOT_GEAR = r'(?!\s*-?\s*\d|-\w|\s+version\b)'
# "most likely a Schubert recording" is a guess, not a credit.
_HEDGE_RE = re.compile(r'\b(?:likely|probably|possibly|maybe|perhaps|presumably)\s*$',
                       re.IGNORECASE)


# "hv recording ... taper hv confirmed this is NOT his recording" (LB-01542).
_DISOWNED_RE = re.compile(
    r"\bnot\s+(?:his|her|their|my|the\s+taper'?s)\s+(?:own\s+)?recording\b", re.IGNORECASE)


def explicit_credit(description: str, canonical_taper: str) -> bool:
    """Whether *description* explicitly credits *canonical_taper* as the taper.

    A "Taper:" label or "taped ... by" anywhere in the first 600 chars counts
    (the long-standing rule); "recorded by" / "recording by" / "a <handle>
    recording" count only when bound to one of the taper's aliases, and the
    last never after a hedge ("most likely a Schubert recording").

    Args:
        description: Entry description text.
        canonical_taper: Canonical taper name (a value in _KNOWN_TAPER_ALIASES).

    Returns:
        True for an explicit credit.
    """
    window = (description or "")[:600]
    for key in _ALIAS_KEYS_BY_CANONICAL.get(canonical_taper, ()):
        alias = r'\b' + re.escape(key) + r'\b'
        # "All recorded by CB" is an uploader's word about a whole set of discs (LB-08431).
        if (any(not _QUOTED_SET_RE.search(window[:m.start()])
                for m in re.finditer(_BOUND_CREDIT_PREFIX + alias, window, re.IGNORECASE))
                or re.search(_SOURCE_CREDIT_PREFIX + alias + _NOT_GEAR, window, re.IGNORECASE)):
            return True
        for m in re.finditer(r'\ban?\s+' + alias + r'\s+recording\b', window, re.IGNORECASE):
            if not _HEDGE_RE.search(window[max(0, m.start() - 20):m.start()]):
                return True
        # Golden review 3 (LB-03808): an entry that opens "M&A Recording, MBHO 603a
        # > ..." credits its own taper as plainly as "an M&A recording" would.
        # "Cedar version 2", "JT series" and "MJS Master" are LB's label for a tape too.
        if (re.match(r'\s*["\']?' + alias + r'["\']?\s+(?:recording|version|series|master)\b',
                     window, re.IGNORECASE)
                and not _DISOWNED_RE.search(window)):
            return True
    return False


# "net taper D ?", "legendary taper C (?)", "legendary taper G?": the entry's own
# text doubts the code.
_SERIES_HEDGE_SUFFIX_RE = re.compile(r'\s*\(?\s*\?')


def series_code_hedged(description: str, canonical_taper: str) -> bool:
    """Whether *description* writes *canonical_taper*'s series code with a question mark.

    61 of the corpus's 1,783 series-code credits read "net taper A ?" or
    "legendary taper F (?)". tj's ruling (2026-10-01, silver review C): such a
    credit is shown with its "?" but is not a confirmed one.

    Args:
        description: Entry description text.
        canonical_taper: Canonical series code (``ltc``, ``net taper d``).

    Returns:
        True when any spelling of the code in the first 600 chars is followed by "?".
    """
    window = (description or "")[:600]
    for key in _ALIAS_KEYS_BY_CANONICAL.get(canonical_taper, ()):
        pattern = r'\b' + r'\s*'.join(re.escape(part) for part in key.split()) + r'\b'
        for m in re.finditer(pattern, window, re.IGNORECASE):
            if _SERIES_HEDGE_SUFFIX_RE.match(window, m.end()):
                return True
    return False


class _DSU:
    """Minimal union-find with path compression, used for the strong-edge graph."""

    def __init__(self) -> None:
        self.parent: dict[int, int] = {}

    def find(self, x: int) -> int:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[ra] = rb


# Layer 2 (vocabulary fingerprints, TODO-214). Placed here — after _DSU,
# _evidence, _row exist — rather than with the other top-of-file imports; see
# the NOTE near those imports.
from backend import taper_fingerprints  # noqa: E402

# ── Data loading ──────────────────────────────────────────────────────────────

def _load_taper_confirmations(conn: sqlite3.Connection) -> dict[int, sqlite3.Row]:
    """Return MASTER-tier curator decisions keyed by lb_number (locked decision, F2)."""
    rows = conn.execute(
        "SELECT lb_number, taper_normalised, action, decided_at FROM taper_confirmations"
    ).fetchall()
    return {row["lb_number"]: row for row in rows}


def _load_lineage_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Return every entry_lineage row joined to its entries.description."""
    return conn.execute(
        """SELECT el.lb_number, el.taper_name, el.taper_normalised,
                  el.same_as_lb, el.derived_from_lb, e.description
           FROM entry_lineage el
           LEFT JOIN entries e ON e.lb_number = el.lb_number"""
    ).fetchall()


def _load_families(conn: sqlite3.Connection) -> tuple[dict[str, list[int]], dict[str, bool]]:
    """Return (fam_id -> member lb_numbers, fam_id -> is_weak).

    A family is weak — never a propagation edge — when it is review-flagged or
    TapeMatch merged it below :data:`FAMILY_MIN_CONF` (NULL conf counts as weak).
    """
    fam_members: dict[str, list[int]] = defaultdict(list)
    for row in conn.execute("SELECT lb_number, fam_id FROM recording_families"):
        fam_members[row["fam_id"]].append(row["lb_number"])
    fam_weak: dict[str, bool] = {}
    for row in conn.execute("SELECT fam_id, conf, review_flag FROM tapematch_family_meta"):
        conf = row["conf"]
        fam_weak[row["fam_id"]] = (
            bool(row["review_flag"]) or conf is None or conf < FAMILY_MIN_CONF
        )
    return dict(fam_members), fam_weak


def _build_adjacency(rows: list[sqlite3.Row]) -> tuple[dict[int, list[int]], dict[int, list[int]]]:
    """Build bidirectional same_as / derived_from adjacency from entry_lineage rows.

    Both edge types are treated as undirected for graph connectivity: taper
    spec §4.1 lists derived_from_lb as directed parent→child for the "child
    inherits parent's taper" rule, but since Layer 1 only ever propagates a
    single taper value that is already uncontested within its component (see
    _propagate_strong), undirected traversal reaches the identical fixed
    point — everyone in the component ends up with that one taper regardless
    of which direction the edge was declared in.
    """
    same_as_adj: dict[int, list[int]] = defaultdict(list)
    derived_from_adj: dict[int, list[int]] = defaultdict(list)
    for row in rows:
        lb = row["lb_number"]
        for other in json.loads(row["same_as_lb"] or "[]"):
            if other == lb:
                continue
            same_as_adj[lb].append(other)
            same_as_adj[other].append(lb)
        for parent in json.loads(row["derived_from_lb"] or "[]"):
            if parent == lb:
                continue
            derived_from_adj[lb].append(parent)
            derived_from_adj[parent].append(lb)
    return dict(same_as_adj), dict(derived_from_adj)


# ── Layer 0 — direct extraction ────────────────────────────────────────────────

# ── What LB's text states (tj, 2026-12-29: that is fact) ──────────────────────

# A job list between the verb and "by": "Recorded, mastered and posted by".
_JOBS = r'(?:\s*(?:,|&|\+|/|\band\b)\s*(?!asm\b)[a-z]+){0,3}(?:\s+on\s+(?:a\s+)?(?:dat|cassette)(?:\s+and\s+[a-z]+(?:\s+to\s+cd)?)?)?'
_STATEMENT_RE = re.compile(
    r'\b(?P<by>(?:taped|recorded|captured|recording)' + _JOBS + r'\s+by\b\s*[:\-]?)'
    r"|\b(?P<label>taper(?:'s name|\s+name)?(?:\s*(?:/|&|and)\s*[a-z]+)?\s*[:=])"
    r"|(?:^|[,:;]\s*|\n)(?P<bare>taper\s+(?=[\"']?\w[\w&.' -]{0,24}[\"']?\s*(?:,|\n|$)))"
    r'|\b(?P<series>(?:le?gendary|net)\s+taper\b(?![\'\u2019]s)\s*[:\-]?\s*(?=["\'(]?[a-z]\b))',
    re.IGNORECASE)
_SERIES_LETTER_RE = re.compile(r'["\'(]?([a-z])\b', re.IGNORECASE)
# The words before a statement that take it back or make it about someone else.
_STATEMENT_VOID_RE = re.compile(
    r"(?:\b(?:not|also|never|n't|than|unlike|as|vs\.?|versus|matrix|mix|original|soundboard|"
    r"from the|different|other|better|compared (?:to|with)|comparison (?:to|with)(?: ssrc)?)"
    r"\s*(?:been\s+|the\s+|a\s+|recording\s+(?:than|then|from)\s+)*)$", re.IGNORECASE)
# "net taper A LB-2911 ..." names the taper of that other LB, not of this one.
_OTHER_LB_RE = re.compile(r'[\s"\')(,]*(?:recording\s+|version\s+)?\(?LB-?\s*\d', re.IGNORECASE)
_DOUBT_BEFORE_RE = re.compile(
    r'\b(?:likely|probably|possibly|maybe|perhaps|presumably|could be|might be)\W*$', re.IGNORECASE)
_DOUBT_AFTER_RE = re.compile(
    r'["\')\]]*\s*(?:\(?\s*\?|and there is some possib|did tape this|,?\s*\(?or\b)', re.IGNORECASE)
_NOBODY_RE = re.compile(
    r"^(?:(?:is|was|an?|the|some|still|currently)\s+)*(?:unid|unk|no\b|not\b|none|n a\b|anon|"
    r"uncredited|undisclosed|withheld|identi|does not|who\b|friend|buddy|person|member|audience|"
    r"same\b|different|another|this\b|me\b|my\b|myself|i\b|him\b|lineage|source|equipment|"
    r"location|transfer|taper\b|various|uncertain|at time|free trade|cassette|dat\b|low gen|"
    r"probably|identified|my source|upload|supposedly|front of|mics\b|ballpark|sony|cdr\b|hi\b|"
    r"in 20|d7|die wal|lt de|some(?:one|body)|hce|hec|local|dolphin)", re.IGNORECASE)
_STATED_WORDS = 5
_LT_CODE_RE = re.compile(r'^lt[a-z]$')
# LB's own label in front of the entry. It corrects what the uploader wrote: "LTF; ...
# original incorrect torrent description: legendary taper D".
_HEAD_CODE_RE = re.compile(
    r'^\W*(?!lta\b)(lt|nt)([a-z])\b(?!\s*(?:\(?\?|remaster|collection))', re.IGNORECASE)
# "described as 'All recorded by CB' with filenames like ...": an uploader's word about a
# whole set of discs, not LB's about this recording.
_QUOTED_SET_RE = re.compile(r'\ball recorded by\W*$|\ball\W*$', re.IGNORECASE)
# "Taper: unknown": LB knows of no taper, so a name used as a label is not one either.
_TAPER_UNKNOWN_RE = re.compile(
    r"\btape[rd](?:\s*:|\s+by\s*:?)?\s*(?:is\s+)?"
    r"(?:unk\w*|unidentified|not identified|no info|\?)", re.IGNORECASE)
_LOCAL_TAPER_RE = re.compile(r'\blocal taper\b', re.IGNORECASE)


def _named_taper(text: str) -> tuple[str | None, str]:
    """The taper whose alias *text* starts with, and the text behind that alias.

    Args:
        text: What follows "taped by", "Taper:" and the like.

    Returns:
        ``(taper, rest)``; ``(None, text)`` when no alias we know starts it.
    """
    words = _normalise_alias_key(text[:80]).split()[:_STATED_WORDS]
    for skip in ((), ("the",), ("legendary", "taper"), ("taper",)):
        if tuple(words[:len(skip)]) != skip:
            continue
        for n in range(len(words), len(skip), -1):
            key = " ".join(words[len(skip):n])
            name = (_KNOWN_TAPER_ALIASES.get(key) or _db._STATED_TAPERS.get(key)
                    or (key if _LT_CODE_RE.match(key) else None))
            if not name:
                continue
            m = re.match(r"[^a-z0-9]*" + r"[^a-z0-9]+".join(words[:n]), text, re.IGNORECASE)
            rest = text[m.end():] if m else ""
            if key in _FIRST_NAMES and re.match(r'\s+["\'(]?[A-Z]', rest):
                return None, text                    # "Steve Brothers" is not "Steve"
            return name, rest
    return None, text


def stated_taper(description: str) -> tuple[str | None, bool, str] | None:
    """The taper LB's own text states for this recording, read over the whole text.

    A statement is "Taper: X", "taped / recorded / captured by X" or "legendary /
    net taper X". One about another LB ("different than net taper A LB-2911"), a
    denied one ("not taped by m&a") and one that names nobody ("Taper: unknown",
    "taped by a friend") are passed over. The first that is left counts.

    Args:
        description: Entry description text.

    Returns:
        ``(taper, doubted, snippet)``: *taper* is None when a name is stated that we
        do not know, *doubted* is True for "probably X" and "X (?)". None when the
        text states no taper.
    """
    text = description or ""
    for m in _STATEMENT_RE.finditer(text):
        before, after = text[max(0, m.start() - 50):m.start()], text[m.end():]
        if _STATEMENT_VOID_RE.search(before) or _QUOTED_SET_RE.search(before):
            continue
        letter = _SERIES_LETTER_RE.match(after) if m.group("series") else None
        if letter:
            code = letter.group(1).lower()
            name: str | None = (f"lt{code}" if m.group(0).lower().startswith("l")
                                else f"net taper {code}")
            rest = after[letter.end():]
        else:
            after = after.lstrip(" \t,\"'*[(\u201c\u2018")
            by = re.match(r'(?:taped|recorded)\s+by\s+', after, re.IGNORECASE)
            after = after[by.end():] if by else after
            words = _normalise_alias_key(after[:60]).split()
            if not words or _NOBODY_RE.match(" ".join(words)):
                continue
            name, rest = _named_taper(after)
            if name is None and (m.group("by") or m.group("bare") or len(words[0]) == 1):
                # "recorded by Solomon Burke" is a song; "taped by C with ..." a private code.
                continue
            if name in _db._NOT_TAPER:
                continue
            # Dolphinsmile hides his tapers behind private codes (BP, MPH, AG, JV).
            if (name and len(name) <= 3 and name not in _KNOWN_TAPER_ALIASES.values()
                    and "dolphinsmile" in text.lower()):
                continue
        if _OTHER_LB_RE.match(rest):
            continue
        head = _HEAD_CODE_RE.match(text)
        if head:
            code = head.group(2).lower()
            name = f"lt{code}" if head.group(1).lower() == "lt" else f"net taper {code}"
            return name, False, re.sub(r"\s+", " ", text[:60]).strip()
        doubted = bool(_DOUBT_BEFORE_RE.search(before) or _DOUBT_AFTER_RE.match(rest))
        snippet = re.sub(r"\s+", " ", m.group(0) + after[:60]).strip()
        return name, doubted, snippet
    return None


def _layer0_seed(rows: list[sqlite3.Row], universe: frozenset[str]) -> dict[int, dict]:
    """Seed attributions from entry_lineage.taper_normalised (spec §4.0).

    - Series code (lta-ltz, nta-ntz) → confirmed, kind='series_code' — or
      propagated, kind='series_code_hedged', when the entry writes it with a
      "?" (:func:`series_code_hedged`).
    - Explicit "Taper:" label or a "taped by <name>" credit in the
      description → confirmed, kind='explicit' — both are an unambiguous,
      named credit, not a guess.
    - Otherwise, a known handle bound to a taper-context phrase ("recorded by
      spot", "legendary taper jf" — :func:`mention_has_taper_context`) →
      propagated, kind='mention' (weaker than an explicit credit).
    - A handle anywhere else in the text seeds nothing: "thanks to spot" is
      not "taped by spot", and 'mm' in the gear name 'MM-EBM-1' is not the
      taper Mr M (BUG-344, QC rule R-T1).
    """
    attrs: dict[int, dict] = {}
    for row in rows:
        lb = row["lb_number"]
        description = row["description"] or ""
        stated = stated_taper(description)
        if stated:
            name, doubted, snippet = stated
            if name in universe:
                attrs[lb] = _row(name, "propagated" if doubted else "confirmed", [_evidence(
                    "series_code_hedged" if doubted else "explicit",
                    f"LB's text states it: \u2026{snippet}\u2026")])
                # Dolphinsmile's "HCE CB" and "JF" are his private codes, no more than a label.
                attrs[lb]["stated"] = not (
                    name in SOURCE_HANDLES and "dolphinsmile" in description.lower())
            continue
        taper_norm = row["taper_normalised"]
        if not taper_norm or taper_norm not in universe or taper_norm in _TRANSFER_HANDLES:
            continue

        if _SERIES_CODE_RE.match(taper_norm):
            if _LOCAL_TAPER_RE.search(description[:200]):
                continue                             # "local taper Ca B" is not LTB
            if series_code_hedged(description, taper_norm):
                detail = f"series code '{taper_norm}' written with a '?' in the entry"
                attrs[lb] = _row(taper_norm, "propagated",
                                  [_evidence("series_code_hedged", detail)])
            else:
                attrs[lb] = _row(taper_norm, "confirmed",
                                  [_evidence("series_code", f"series code '{taper_norm}'")])
            continue

        if _TAPER_UNKNOWN_RE.search(re.split(r"cribed as", description)[0][:400]):
            continue

        if explicit_credit(description, taper_norm):
            detail = (f"explicit 'Taper:'/'taped by'/'recorded by' credit"
                      f" (parsed as {row['taper_name']!r})")
            attrs[lb] = _row(taper_norm, "confirmed", [_evidence("explicit", detail)])
            continue

        if not mention_has_taper_context(description, taper_norm):
            continue
        snippet = _mention_snippet(description, taper_norm)
        detail = f"mention of '{taper_norm}' after a taper-context phrase"
        if snippet:
            detail += f": …{snippet}…"
        attrs[lb] = _row(taper_norm, "propagated", [_evidence("mention", detail)])

    return attrs


# ── taper_confirmations (MASTER, curator decisions) — locked decision, F2 ─────

def _confirmed_row(taper: str, decided_at) -> dict:
    """Build the in-memory attrs entry for a sticky curator 'confirm' decision.

    Shared by the bulk :func:`recompute` pass (via :func:`_apply_confirmations`)
    and the Phase 2 confirm/reject API's :func:`confirm`, so both paths produce
    byte-identical evidence/tier shapes for the same decision.
    """
    return {
        "taper": taper,
        "tier": "confirmed",
        "conflict": 0,
        "evidence": [_evidence("confirmation", "curator confirmed")],
        "confirmed_at": decided_at,
    }


def _apply_confirmations(
    attrs: dict[int, dict], confirmations: dict[int, sqlite3.Row]
) -> tuple[dict[int, str], set[int]]:
    """Apply sticky 'confirm' rows in place; collect deferred suppressions.

    Returns:
        ``(rejects, unresolved)`` where *rejects* maps ``{lb: rejected_taper}``
        (a curator 'reject' of one taper) and *unresolved* is the set of lbs a
        curator marked 'unresolved' — a "can't determine" verdict that suppresses
        *any* taper for that lb (a genuine historical two-taper conflict with no
        ground truth; §_apply_unresolved). Both are applied after propagation so
        a re-derived attribution cannot resurrect them.
    """
    rejects: dict[int, str] = {}
    unresolved: set[int] = set()
    for lb, row in confirmations.items():
        action = row["action"]
        taper = row["taper_normalised"]
        if action == "confirm":
            attrs[lb] = _confirmed_row(taper, row["decided_at"])
        elif action == "reject":
            rejects[lb] = taper
        elif action == "unresolved":
            unresolved.add(lb)
        else:
            log.warning(
                "taper_confirmations: unrecognised action %r for LB-%s (ignored)", action, lb
            )
    return rejects, unresolved


def _apply_rejects(attrs: dict[int, dict], rejects: dict[int, str]) -> None:
    """Suppress (lb_number, taper_normalised) pairs a curator rejected, in place.

    Applies regardless of tier — a curator reject overrides Layer 0's own
    'confirmed' extraction just as much as a propagated guess (a 'confirm' and
    'reject' row can never coexist for the same lb_number since
    taper_confirmations' PK is lb_number alone, so this never fights a sticky
    confirmation for the same entry).
    """
    for lb, rejected_taper in rejects.items():
        row = attrs.get(lb)
        if row and row["taper"] == rejected_taper:
            del attrs[lb]


def _apply_unresolved(attrs: dict[int, dict], unresolved: set[int]) -> None:
    """Drop any attribution for lbs a curator marked 'unresolved', in place.

    Unlike a reject (which suppresses one named taper), an 'unresolved' verdict
    means the curator judged the conflict undecidable — a genuine historical
    error where the same recording carries two different documented tapers and
    there is no ground truth to pick. The honest outcome is *no* attribution
    (no pill, per spec §3/§6) rather than a guessed one, so every taper is
    suppressed for the lb regardless of tier.
    """
    for lb in unresolved:
        attrs.pop(lb, None)


def tapers_over_lb_links(conn: sqlite3.Connection) -> dict[int, str]:
    """Confirmed credits, copied over LB's own links to entries that name nobody.

    Recording families play no part, so the result can decide what a family holds
    without depending on it (BUG-424): the stored credits prefer a family as their
    source, which made a split pair join again at the next sync, and split at the one
    after.

    Args:
        conn: Database connection.

    Returns:
        ``{lb_number: taper}``. An entry takes the taper of the nearest statements; if
        those name two tapers it gets none. Soundboards, broadcasts and the like get none.
    """
    out: dict[int, str] = {lb: taper for lb, taper in conn.execute(
        "SELECT lb_number, taper_normalised FROM taper_attributions "
        "WHERE confidence = 'confirmed' AND conflict = 0")}
    same_as, derived = _drop_cross_date_edges(conn, *_build_adjacency(_load_lineage_rows(conn)))
    linked = {lb: {*same_as.get(lb, ()), *derived.get(lb, ())} for lb in {*same_as, *derived}}
    blocked = _load_propagation_blocked(conn, linked)
    frontier = {lb: {taper} for lb, taper in out.items() if lb in linked}
    seen = set(out)
    while frontier:
        reached: dict[int, set[str]] = defaultdict(set)
        for lb, tapers in frontier.items():
            for other in linked[lb]:
                if other not in seen and other not in blocked:
                    reached[other] |= tapers
        seen.update(reached)
        out.update({lb: next(iter(t)) for lb, t in reached.items() if len(t) == 1})
        frontier = reached
    return out


# ── Layer 1 — same-source propagation ──────────────────────────────────────────

def _mark_conflicts(attrs: dict[int, dict], members, candidates: list[tuple[int, str]],
                    blocked: frozenset[int] | set[int] = frozenset(),
                    scope: str = "component") -> None:
    """Mark every not-yet-attributed lb in *members* as conflict=1.

    *candidates* is a list of (source_lb, taper) pairs whose disagreement
    caused the conflict; all are recorded in evidence so a curator can
    adjudicate without reading code (spec §7 acceptance criterion). Members in
    *blocked* (sources that can't carry a taper, :func:`_load_propagation_blocked`)
    get no placeholder row. *scope* names the grouping in the evidence detail
    ('component', or 'weak family' for the display-only pass).
    """
    if not candidates:
        return
    # Deterministic placeholder so re-runs are idempotent (spec §7): NOT NULL
    # taper_normalised needs *some* value even though the row is ambiguous.
    placeholder = sorted({t for _, t in candidates})[0]
    evidence = [
        _evidence("conflict", f"{scope} candidate taper '{t}' via LB-{lb}", via_lb=lb)
        for lb, t in sorted(candidates)
    ]
    for lb in members:
        if lb in attrs or lb in blocked:
            continue
        attrs[lb] = {"taper": placeholder, "tier": "propagated", "conflict": 1,
                      "evidence": list(evidence), "confirmed_at": None}


def _fill_from_nearest(
    attrs: dict[int, dict],
    members: set[int],
    anchors: dict[int, str],
    same_as_adj: dict[int, list[int]],
    derived_from_adj: dict[int, list[int]],
    fam_members: dict[str, list[int]],
    lb_fam_strong: dict[int, str],
    blocked: frozenset[int] | set[int],
    private: frozenset[int],
) -> None:
    """Credit the uncredited members of a contested component from their nearest statement.

    Two texts can name different tapers for what LB calls one recording. Each keeps its own
    name. An entry that names nobody takes the name of the statement it is linked to most
    closely: LB's own "same recording as" counts as nearer than a TapeMatch family. Between
    equally near names the one more entries state wins; a tie stays open for
    :func:`_mark_conflicts`.

    Args:
        attrs: Attributions, extended in place.
        members: The component.
        anchors: LB number to taper, for its confirmed members.
        same_as_adj: LB's "same as" links.
        derived_from_adj: LB's "derived from" links.
        fam_members: Recording families.
        lb_fam_strong: The strong family of each LB.
        blocked: Entries that never take a copied credit.
        private: Private entries.
    """
    def links(lb: int) -> list[tuple[int, int, str]]:
        out = [(v, 2, "same_as") for v in same_as_adj.get(lb, ())]
        out += [(v, 2, "derived_from") for v in derived_from_adj.get(lb, ())]
        out += [(v, 3, "family") for v in fam_members.get(lb_fam_strong.get(lb, ""), ())
                if v != lb]
        return [x for x in out if x[0] in members]

    for lb in sorted(members):
        if lb in attrs or lb in blocked:
            continue
        # Dijkstra over a handful of nodes; *via* is the first step's kind and neighbour.
        best: dict[int, int] = {lb: 0}
        heap: list[tuple[int, int, bool]] = [(0, lb, False)]
        found: dict[str, tuple[int, bool]] = {}
        votes: Counter[str] = Counter()
        limit = None
        while heap:
            cost, node, hidden = heapq.heappop(heap)
            if limit is not None and cost > limit:
                break
            if node in anchors:
                limit = cost
                votes[anchors[node]] += 1
                if anchors[node] not in found or (found[anchors[node]][1] and not hidden):
                    found[anchors[node]] = (node, hidden or node in private)
                continue
            for nxt, weight, _kind in links(node):
                if nxt not in best or cost + weight <= best[nxt]:
                    if nxt in best and cost + weight == best[nxt] and nxt not in anchors:
                        continue
                    best[nxt] = cost + weight
                    heapq.heappush(heap, (cost + weight, nxt, hidden or nxt in private))
        top = votes.most_common(2)
        if not top or (len(top) == 2 and top[0][1] == top[1][1]):
            continue
        taper = top[0][0]
        anchor, hidden = found[taper]
        attrs[lb] = _row(taper, "propagated", [_evidence(
            "nearest", f"nearest entry that names a taper: LB-{anchor}", via_lb=anchor,
            via_private=(hidden or None))])


def _propagate_strong(
    attrs: dict[int, dict],
    fam_members: dict[str, list[int]],
    fam_weak: dict[str, bool],
    same_as_adj: dict[int, list[int]],
    derived_from_adj: dict[int, list[int]],
    blocked: frozenset[int] | set[int] = frozenset(),
    mixes: frozenset[int] | set[int] = frozenset(),
    private: frozenset[int] | set[int] = frozenset(),
) -> None:
    """Layer 1 over strong edges: family cliques + same_as + derived_from.

    A credit that reaches an LB only through a *private* entry carries
    ``via_private`` in its evidence (tj, 2026-10-01, silver review D): the fill
    runs first over public entries alone, then over everything, and whatever only
    the second pass reaches from a private (or already private-sourced) node is
    marked. The public dossier hides those credits.

    Golden review 3: a family holding a mix/matrix member (*mixes*) is not an
    edge -- the mix can join two different tapes into it.

    Nothing is ever propagated onto an LB in *blocked* -- a soundboard, ALD,
    broadcast or matrix source has no audience taper (plan E2). Such a node
    also never relays a taper onward, since only newly-credited nodes join
    the BFS frontier.

    Only strong families are edges: conf >= :data:`FAMILY_MIN_CONF` and not
    review-flagged. A weak family carries no taper at all — the old second
    pass that filled members in through weak families is gone (BUG-344, QC
    rule R-T2): a 4%-confidence merge is not evidence two LBs share a taper.

    Per component: exactly one confirmed taper -> flood-fill it (BFS) to every
    unattributed member, tier='propagated' (already-propagated nodes push too,
    per spec §4.2 — the BFS frontier includes them). Zero confirmed tapers ->
    no anchor, skip. Two+ confirmed tapers -> each entry keeps its own, an
    uncredited one takes the nearest (:func:`_fill_from_nearest`), and only a
    tie is marked conflict=1.
    """
    dsu = _DSU()
    lb_fam_strong: dict[int, str] = {}
    for fam_id, members in fam_members.items():
        if fam_weak.get(fam_id, True) or len(members) < 2:
            continue
        if any(lb in mixes for lb in members):
            continue
        for lb in members:
            lb_fam_strong[lb] = fam_id
        first = members[0]
        for m in members[1:]:
            dsu.union(first, m)
    for lb, others in same_as_adj.items():
        for other in others:
            dsu.union(lb, other)
    for lb, others in derived_from_adj.items():
        for other in others:
            dsu.union(lb, other)

    groups: dict[int, set[int]] = defaultdict(set)
    for lb in dsu.parent:
        groups[dsu.find(lb)].add(lb)

    for members in groups.values():
        confirmed = [(lb, attrs[lb]["taper"]) for lb in members
                     if lb in attrs and attrs[lb]["tier"] == "confirmed"]
        # What the text states ("Taper: X", a series code) or a curator decided outranks a
        # name that only labels a tape ("cb master", "Holy Grail recording", "JT series").
        # On the same recording the label gives way.
        strong = [(lb, t) for lb, t in confirmed if attrs[lb].get("stated")
                  or attrs[lb]["confirmed_at"]
                  or (_SERIES_CODE_RE.match(t) and not attrs[lb].get("label"))]
        if strong and len(strong) < len(confirmed) and len({t for _, t in confirmed}) > 1:
            keep = {t for _, t in strong}
            for lb, taper in confirmed:
                if (lb, taper) not in strong and (
                        taper not in keep or (attrs[lb].get("label") and len(keep) > 1)):
                    del attrs[lb]
            confirmed = [(lb, t) for lb, t in confirmed if lb in attrs]
        confirmed_tapers = {t for _, t in confirmed}

        if len(confirmed_tapers) >= 2:
            _fill_from_nearest(attrs, members, dict(confirmed), same_as_adj, derived_from_adj,
                               fam_members, lb_fam_strong, blocked, private)
            _mark_conflicts(attrs, members, confirmed, blocked)
            continue
        if not confirmed_tapers:
            continue

        target = next(iter(confirmed_tapers))
        # A member that disagrees with the single confirmed taper can only be a
        # bare *mention* here — Layer 0's sole non-'confirmed' tier (a passing
        # name-drop, the weakest evidence). Per spec §4.2 ("weak edges lose to
        # strong edges instead of raising a conflict"), a mention must never
        # contest a confirmed series-code/explicit taper: the strong evidence
        # wins silently. Demote such members to unattributed so the flood-fill
        # below re-assigns them `target` rather than flagging a conflict
        # (TODO-213 mention-downgrade, 2026-07-13). A genuine strong-vs-strong
        # disagreement is the len(confirmed_tapers) >= 2 case handled above.
        for lb in members:
            row = attrs.get(lb)
            if row and row["tier"] != "confirmed" and row["taper"] != target:
                del attrs[lb]

        # Single uncontested taper for this component: BFS flood-fill, public
        # entries first so a public route to a credit always wins over a private one.
        tainted: set[int] = set()
        for public_only in (True, False):
            frontier = [lb for lb in members
                        if lb in attrs and not (public_only and lb in private)]
            visited = set(frontier)
            while frontier:
                nxt: list[int] = []
                for u in frontier:
                    via_private = (u in private or u in tainted) or None
                    fam = lb_fam_strong.get(u)
                    edges = (
                        [(v, "same_as", f"same_as LB-{u}", None)
                         for v in same_as_adj.get(u, ())]
                        + [(v, "derived_from", f"derived_from LB-{u}", None)
                           for v in derived_from_adj.get(u, ())]
                        + [(v, "family", f"same recording family as LB-{u}", fam)
                           for v in (fam_members[fam] if fam else ()) if v != u]
                    )
                    for v, kind, detail, fam_id in edges:
                        if v not in members or v in visited:
                            continue
                        if public_only and v in private:
                            continue
                        visited.add(v)
                        if v in attrs or v in blocked:
                            continue
                        attrs[v] = _row(target, "propagated", [_evidence(
                            kind, detail, via_lb=u, fam_id=fam_id, via_private=via_private)])
                        if via_private:
                            tainted.add(v)
                        nxt.append(v)
                frontier = nxt


def _mark_weak_family_conflicts(
    attrs: dict[int, dict],
    fam_members: dict[str, list[int]],
    fam_weak: dict[str, bool],
    blocked: frozenset[int] | set[int] = frozenset(),
) -> None:
    """Display-only conflict pass over weak families (plan E3).

    A weak family never propagates a taper (R-T2), but one whose members carry
    two or more distinct confirmed tapers is still a contradiction worth
    showing: its unattributed members get a conflict=1 row naming every
    candidate, exactly as a strong component's would. Credited members are
    never touched.
    """
    for fam_id, members in fam_members.items():
        if not fam_weak.get(fam_id, True) or len(members) < 2:
            continue
        confirmed = [(lb, attrs[lb]["taper"]) for lb in members
                     if lb in attrs and attrs[lb]["tier"] == "confirmed"
                     and not attrs[lb]["conflict"]]
        if len({t for _, t in confirmed}) >= 2:
            _mark_conflicts(attrs, members, confirmed, blocked, scope="weak family")


# Sources that never receive a propagated taper (plan E2): a board, ALD, FM or
# matrix recording has no audience taper to inherit.
_NO_PROPAGATE_SOURCE_TYPES = frozenset({"Soundboard", "ALD", "FM/Pre-FM", "Mixed"})
# "mix" too (golden review 3): "jh mix of jh and m&a" is a two-source matrix.
_MATRIX_RE = re.compile(r"\b(?:matrix|mix)\b", re.IGNORECASE)


def _load_propagation_blocked(conn: sqlite3.Connection, candidates) -> frozenset[int]:
    """LBs in *candidates* that must never receive a propagated taper.

    Blocked when ``entries.source_type`` is Soundboard / ALD / FM/Pre-FM / Mixed
    (matrix), when the description's first line calls it a matrix, or when
    :func:`backend.dossier_fields.classify_medium` finds a broadcast.

    Args:
        conn: Database connection.
        candidates: LBs that sit on some propagation edge (only these matter).

    Returns:
        The blocked LB numbers.
    """
    from backend.dossier_fields import classify_medium

    wanted = set(candidates)
    blocked: set[int] = set()
    for lb, source_type, description in conn.execute(
        "SELECT lb_number, source_type, description FROM entries"
    ):
        if lb not in wanted:
            continue
        first_line = (description or "").split("\n", 1)[0][:300]
        if source_type in _NO_PROPAGATE_SOURCE_TYPES or _MATRIX_RE.search(first_line):
            blocked.add(lb)
            continue
        try:
            if classify_medium(conn, lb).get("broadcast"):
                blocked.add(lb)
        except sqlite3.OperationalError:  # minimal test schemas lack checksums
            pass
    return frozenset(blocked)


def _drop_cross_date_edges(
    conn: sqlite3.Connection,
    same_as_adj: dict[int, list[int]],
    derived_from_adj: dict[int, list[int]],
) -> tuple[dict[int, list[int]], dict[int, list[int]]]:
    """Drop same_as/derived_from edges between entries of different dates.

    A "same recording" claim can't join two shows (golden review 3: LB-05661,
    2004-08-18, took 'net taper s' from LB-02841, a 1998 compilation; LB-05364,
    2000, linked to LB-04002, 2006). One side is misdated or the claim is about
    a compilation -- either way it is no evidence the two share a taper.

    Args:
        conn: Database connection.
        same_as_adj: Undirected same_as adjacency.
        derived_from_adj: Undirected derived_from adjacency.

    Returns:
        Both adjacencies with cross-date edges removed.
    """
    dates = dict(conn.execute("SELECT lb_number, date_str FROM entries"))

    def keep(adj: dict[int, list[int]]) -> dict[int, list[int]]:
        out: dict[int, list[int]] = {}
        for lb, others in adj.items():
            same = [o for o in others if dates.get(o) == dates.get(lb)]
            if same:
                out[lb] = same
        return out

    return keep(same_as_adj), keep(derived_from_adj)


def _drop_rejected_edges(
    conn: sqlite3.Connection,
    same_as_adj: dict[int, list[int]],
    derived_from_adj: dict[int, list[int]],
) -> tuple[dict[int, list[int]], dict[int, list[int]]]:
    """Drop lineage edges a curator vetoed in ``lineage_edge_rejects`` (TODO-234 E).

    E.g. LB-14519 says only its last 4 tracks are LB-14518's recording: a patch,
    not the same tape, so neither taper credit may flow across that edge.

    Args:
        conn: Database connection.
        same_as_adj: Undirected same_as adjacency.
        derived_from_adj: Undirected derived_from adjacency.

    Returns:
        Both adjacencies with the vetoed edges removed.
    """
    try:
        vetoed = {frozenset(r) for r in conn.execute("SELECT lb_a, lb_b FROM lineage_edge_rejects")}
    except sqlite3.OperationalError:  # minimal test schemas lack the table
        return same_as_adj, derived_from_adj
    if not vetoed:
        return same_as_adj, derived_from_adj

    def keep(adj: dict[int, list[int]]) -> dict[int, list[int]]:
        out: dict[int, list[int]] = {}
        for lb, others in adj.items():
            kept = [o for o in others if frozenset((lb, o)) not in vetoed]
            if kept:
                out[lb] = kept
        return out

    return keep(same_as_adj), keep(derived_from_adj)


def _load_mix_sources(conn: sqlite3.Connection, candidates) -> frozenset[int]:
    """LBs in *candidates* that mix two or more sources (a matrix).

    A mix matches every tape it was built from, so TapeMatch can put two
    different tapes in one family through it (golden review 3, 2006-04-30:
    LB-08495 "jh mix of jh and m&a" joined the jh and m&a tapes). Such a family
    is no evidence its members share a taper.

    Args:
        conn: Database connection.
        candidates: LBs on some propagation edge.

    Returns:
        The mix/matrix LB numbers.
    """
    wanted = set(candidates)
    mixes: set[int] = set()
    for lb, source_type, description in conn.execute(
        "SELECT lb_number, source_type, description FROM entries"
    ):
        if lb not in wanted:
            continue
        first_line = (description or "").split("\n", 1)[0][:300]
        if source_type == "Mixed" or _MATRIX_RE.search(first_line):
            mixes.add(lb)
    return frozenset(mixes)


# ── Orchestration ──────────────────────────────────────────────────────────────

def _write_attributions(attrs: dict[int, dict], db_path: str | None = None) -> None:
    """Wholesale-replace taper_attributions with the freshly computed rows."""
    payload = [
        (lb, row["taper"], row["tier"], json.dumps(row["evidence"]),
         row["conflict"], row.get("confirmed_at"))
        for lb, row in attrs.items()
    ]

    def _do(conn: sqlite3.Connection) -> None:
        conn.execute("DELETE FROM taper_attributions")
        conn.executemany(
            """INSERT INTO taper_attributions
               (lb_number, taper_normalised, confidence, evidence_json, conflict, confirmed_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            payload,
        )

    _run_write(_do, db_path)


def _summarize(attrs: dict[int, dict]) -> dict:
    """Per-tier counts, conflict count, and top-10 tapers by entry count (spec §6)."""
    tier_counts: dict[str, int] = defaultdict(int)
    taper_counts: dict[str, int] = defaultdict(int)
    conflict_count = 0
    for row in attrs.values():
        tier_counts[row["tier"]] += 1
        taper_counts[row["taper"]] += 1
        if row["conflict"]:
            conflict_count += 1
    top_tapers = sorted(taper_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    return {
        "total": len(attrs),
        "confirmed": tier_counts.get("confirmed", 0),
        "propagated": tier_counts.get("propagated", 0),
        "inferred": tier_counts.get("inferred", 0),
        "conflict": conflict_count,
        "top_tapers": top_tapers,
    }


def _compute_layers01(
    conn: sqlite3.Connection,
) -> tuple[dict[int, dict], dict[str, list[int]], dict[int, list[int]], dict[int, list[int]],
           dict[int, str], set[int]]:
    """Run Layer 0 (direct extraction) + Layer 1 (same-source propagation).

    Factored out of :func:`recompute` so both it and
    ``tools/attribute_tapers.py --calibrate-fingerprints`` can obtain the
    exact intermediate state Layer 2 fingerprinting sees, without a full
    recompute-and-write. Behavior-identical refactor: :func:`recompute` calls
    this and then continues exactly as it did before.

    Args:
        conn: Database connection.

    Returns:
        ``(attrs, fam_members, same_as_adj, derived_from_adj, rejects,
        unresolved)`` — attrs after Layer 0 seeding, curator 'confirm' rows,
        one pass of reject suppression, and Layer 1 propagation over strong
        edges. Rejects have not yet been re-applied a second time and
        'unresolved' rows have not yet been stripped — :func:`recompute` does
        both after Layer 2 runs, so Layer 2's own poisoning check (which takes
        *unresolved* directly) sees the same state.
    """
    confirmations = _load_taper_confirmations(conn)
    lineage_rows = _load_lineage_rows(conn)
    fam_members, fam_weak = _load_families(conn)
    same_as_adj, derived_from_adj = _build_adjacency(lineage_rows)
    same_as_adj, derived_from_adj = _drop_cross_date_edges(
        conn, same_as_adj, derived_from_adj)
    same_as_adj, derived_from_adj = _drop_rejected_edges(conn, same_as_adj, derived_from_adj)

    attrs = _layer0_seed(lineage_rows, _db._TAPER_UNIVERSE)
    rejects, unresolved = _apply_confirmations(attrs, confirmations)
    _apply_rejects(attrs, rejects)
    for row in attrs.values():
        if row["taper"] in SAME_PERSON:
            row["taper"], row["label"] = SAME_PERSON[row["taper"]], True
    rejects = {lb: SAME_PERSON.get(taper, taper) for lb, taper in rejects.items()}

    on_edges = {lb for members in fam_members.values() for lb in members}
    on_edges.update(same_as_adj, derived_from_adj)
    blocked = _load_propagation_blocked(conn, on_edges)
    mixes = _load_mix_sources(conn, on_edges)
    private = frozenset(
        r[0] for r in conn.execute("SELECT lb_number FROM entries WHERE status = 'private'"))
    _propagate_strong(attrs, fam_members, fam_weak, same_as_adj, derived_from_adj, blocked,
                      mixes, private)
    _mark_weak_family_conflicts(attrs, fam_members, fam_weak, blocked)

    return attrs, fam_members, same_as_adj, derived_from_adj, rejects, unresolved


def recompute(db_path: str | None = None, dry_run: bool = False) -> dict:
    """Recompute taper_attributions wholesale: Layers 0 + 1 + 2.

    Assumes entry_lineage is already fresh — callers that need the F5
    freshness guarantee should run ``tools/parse_lineage.py``'s ``run()``
    first (``tools/attribute_tapers.py`` does this).

    Idempotent: re-running with unchanged entry_lineage / recording_families /
    taper_confirmations input produces an identical table (spec §7), because
    the whole table is deterministically rebuilt from that input every time —
    there is no dependency on the table's own prior contents.

    Args:
        db_path: Optional database path override.
        dry_run: Compute but do not write to the database.

    Returns:
        Summary dict: total, confirmed, propagated, inferred, conflict counts,
        and top_tapers (list of (taper, count) tuples, top 10).
    """
    # TODO-241: pick up any user_taper_aliases add/remove that landed since
    # this module was imported (or since the last recompute) before seeding —
    # _KNOWN_TAPER_ALIASES itself is mutated in place by reload_taper_aliases,
    # so this only needs to refresh the derived reverse index.
    _rebuild_alias_index()
    init_db(db_path)  # idempotent; ensures taper_attributions/taper_confirmations exist
    conn = get_connection(db_path)

    attrs, fam_members, same_as_adj, derived_from_adj, rejects, unresolved = (
        _compute_layers01(conn))

    # Layer 2 (vocabulary fingerprints, TODO-214): runs after Layer 1 and
    # before the reject/unresolved re-apply below, so curator decisions also
    # suppress inferred rows, and Layer 2 output can never feed back into
    # Layer 1 propagation (spec §4.3). Gated OFF pending precision sign-off —
    # see taper_fingerprints.LAYER2_ENABLED for the calibration verdict.
    if taper_fingerprints.LAYER2_ENABLED:
        taper_fingerprints.infer(attrs, conn, fam_members, same_as_adj,
                                 derived_from_adj, unresolved)

    # Re-apply rejects/unresolved: propagation (and now Layer 2) may have
    # re-derived exactly what a curator rejected (or marked undecidable) via a
    # different edge. A reject suppresses that lb/taper pair; an unresolved
    # suppresses every taper for the lb — both act on recompute *output*,
    # regardless of how it was (re-)derived.
    _apply_rejects(attrs, rejects)
    _apply_unresolved(attrs, unresolved)

    stats = _summarize(attrs)
    if not dry_run:
        _write_attributions(attrs, db_path)
    return stats


# ── Phase 2 curator API — confirm/reject (spec §5/§6, F2) ─────────────────────
#
# These apply a single curator decision immediately (no full recompute wait):
# they write the sticky taper_confirmations row exactly as a full recompute
# would read it, and reuse _confirmed_row / the same reject-matching rule as
# _apply_rejects so the taper_attributions row they leave behind is byte-
# identical to what the next full recompute() would produce for this lb.

def get_attribution_for_lb(lb: int, db_path: str | None = None) -> dict | None:
    """Return one LB's taper_attributions row, evidence_json parsed to a list.

    Args:
        lb: LB number to look up.
        db_path: Optional database path override.

    Returns:
        Dict with lb_number, taper_normalised, confidence, evidence (parsed
        list of {kind, detail, ...} records per F3), conflict, confirmed_at,
        computed_at — or None if this lb has no taper_attributions row.
    """
    conn = get_connection(db_path)
    row = conn.execute(
        """SELECT lb_number, taper_normalised, confidence, evidence_json, conflict,
                  confirmed_at, computed_at
           FROM taper_attributions WHERE lb_number=?""",
        (lb,),
    ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["evidence"] = json.loads(result.pop("evidence_json"))
    return result


def list_attributions(
    confidence: str | None = None,
    taper: str | None = None,
    conflict: bool | None = None,
    conflict_kind: str | None = None,
    db_path: str | None = None,
) -> list[dict]:
    """Return taper_attributions rows matching optional filters (Phase 2 API, spec §5).

    Args:
        confidence: Restrict to this confidence tier ('confirmed' / 'propagated' /
            'inferred'), if given.
        taper: Restrict to this taper (raw or canonical; normalised via
            ``_normalise_taper`` before matching ``taper_normalised``), if given.
        conflict: True restricts to conflict=1 rows, False to conflict=0 rows,
            None applies no filter.
        conflict_kind: Sub-classify conflict rows (see :func:`_is_series_vs_series`).
            'mention' excludes series-vs-series conflicts (the genuine hand-review
            queue — the /taper-review page uses this); 'series' keeps only them
            (TODO-234 family-split leads). None applies no sub-filter. Ignored
            unless the row is a conflict.
        db_path: Optional database path override.

    Returns:
        List of dicts (lb_number, taper_normalised, confidence, evidence — parsed
        list of {kind, detail, ...} records per F3 — conflict, confirmed_at,
        computed_at), ordered by lb_number.
    """
    conn = get_connection(db_path)
    clauses: list[str] = []
    params: list = []
    if confidence:
        clauses.append("confidence = ?")
        params.append(confidence)
    if taper:
        clauses.append("taper_normalised = ?")
        params.append(_normalise_taper(taper) or taper)
    if conflict is not None:
        clauses.append("conflict = ?")
        params.append(1 if conflict else 0)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"""SELECT lb_number, taper_normalised, confidence, evidence_json, conflict,
                   confirmed_at, computed_at
            FROM taper_attributions{where} ORDER BY lb_number""",
        params,
    ).fetchall()
    result = []
    for row in rows:
        d = dict(row)
        d["evidence"] = json.loads(d.pop("evidence_json"))
        if conflict_kind and d["conflict"]:
            is_series = _is_series_vs_series(d["taper_normalised"], d["evidence"])
            if conflict_kind == "mention" and is_series:
                continue
            if conflict_kind == "series" and not is_series:
                continue
        result.append(d)
    return result


def _resolve_taper(conn: sqlite3.Connection, lb: int, taper: str | None) -> str:
    """Normalise *taper* if given, else source it from lb's existing attribution row.

    Args:
        conn: A connection to read the existing taper_attributions row from.
        lb: LB number the decision applies to.
        taper: Raw or canonical taper name supplied by the caller, or None.

    Returns:
        Canonical taper_normalised value.

    Raises:
        ValueError: *taper* is None/blank and lb has no existing attribution
            row to source one from.
    """
    resolved = _normalise_taper(taper) if taper else None
    if not resolved:
        existing = conn.execute(
            "SELECT taper_normalised FROM taper_attributions WHERE lb_number=?", (lb,)
        ).fetchone()
        if existing is None:
            raise ValueError(
                f"LB-{lb} has no existing attribution and no taper was supplied"
            )
        resolved = existing["taper_normalised"]
    return SAME_PERSON.get(resolved, resolved)


def confirm(lb: int, taper: str | None = None, db_path: str | None = None,
            source: str = "ui", note: str | None = None) -> dict:
    """Curator-confirm one LB's taper attribution immediately (Phase 2 API).

    Writes a sticky 'confirm' row to the MASTER-tier taper_confirmations
    table, overwriting any prior decision for this lb (PK is lb_number), then
    immediately upserts taper_attributions to confidence='confirmed' using
    _confirmed_row's evidence shape — the same shape a full recompute()
    produces for a 'confirm' row via _apply_confirmations — so a later
    recompute is a no-op for this lb.

    Args:
        lb: LB number to confirm.
        taper: Raw or canonical taper name. Normalised via _normalise_taper.
            If omitted, taken from this lb's existing taper_attributions row.
        db_path: Optional database path override.
        source: Origin recorded in taper_decision_log ('ui'/'bulk'/'cli'/'revert').
        note: Optional free-text curator note for the audit trail.

    Returns:
        The updated taper_attributions row (see get_attribution_for_lb).

    Raises:
        ValueError: No taper was supplied and no existing attribution row
            exists to source one from, or the resolved taper is not in the
            known-taper universe (_TAPER_UNIVERSE).
    """
    init_db(db_path)
    conn = get_connection(db_path)
    taper_norm = _resolve_taper(conn, lb, taper)
    if taper_norm not in _db._TAPER_UNIVERSE:
        raise ValueError(f"{taper_norm!r} is not in the known-taper universe")

    def _do(c: sqlite3.Connection) -> None:
        _log_decision(c, lb, "confirm", taper_norm, source, note)
        c.execute(
            """INSERT INTO taper_confirmations (lb_number, taper_normalised, action, decided_at)
               VALUES (?, ?, 'confirm', CURRENT_TIMESTAMP)
               ON CONFLICT(lb_number) DO UPDATE SET
                   taper_normalised = excluded.taper_normalised,
                   action = 'confirm',
                   decided_at = CURRENT_TIMESTAMP""",
            (lb, taper_norm),
        )
        decided_at = c.execute(
            "SELECT decided_at FROM taper_confirmations WHERE lb_number=?", (lb,)
        ).fetchone()["decided_at"]
        confirmed = _confirmed_row(taper_norm, decided_at)
        c.execute(
            """INSERT INTO taper_attributions
                   (lb_number, taper_normalised, confidence, evidence_json, conflict, confirmed_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(lb_number) DO UPDATE SET
                   taper_normalised = excluded.taper_normalised,
                   confidence = excluded.confidence,
                   evidence_json = excluded.evidence_json,
                   conflict = excluded.conflict,
                   confirmed_at = excluded.confirmed_at""",
            (lb, taper_norm, confirmed["tier"], json.dumps(confirmed["evidence"]),
             confirmed["conflict"], confirmed["confirmed_at"]),
        )

    _run_write(_do, db_path)
    return get_attribution_for_lb(lb, db_path)


def reject(lb: int, taper: str | None = None, db_path: str | None = None,
           source: str = "ui", note: str | None = None) -> dict | None:
    """Curator-reject one LB's taper attribution immediately (Phase 2 API).

    Writes a sticky 'reject' row to the MASTER-tier taper_confirmations
    table, overwriting any prior decision for this lb, and deletes the
    taper_attributions row for (lb, taper_norm) if it currently matches —
    the same same-pair check _apply_rejects uses during a full recompute, so
    rejecting a taper this entry doesn't currently carry still records the
    suppression (for the next recompute) without touching an unrelated,
    currently-correct attribution.

    Args:
        lb: LB number to reject.
        taper: Raw or canonical taper name being rejected. Normalised via
            _normalise_taper. If omitted, taken from this lb's existing
            taper_attributions row.
        db_path: Optional database path override.
        source: Origin recorded in taper_decision_log ('ui'/'bulk'/'cli'/'revert').
        note: Optional free-text curator note for the audit trail.

    Returns:
        The updated taper_attributions row, or None if it was deleted (or
        never existed).

    Raises:
        ValueError: No taper was supplied and no existing attribution row
            exists to source one from.
    """
    init_db(db_path)
    conn = get_connection(db_path)
    taper_norm = _resolve_taper(conn, lb, taper)

    def _do(c: sqlite3.Connection) -> None:
        _log_decision(c, lb, "reject", taper_norm, source, note)
        c.execute(
            """INSERT INTO taper_confirmations (lb_number, taper_normalised, action, decided_at)
               VALUES (?, ?, 'reject', CURRENT_TIMESTAMP)
               ON CONFLICT(lb_number) DO UPDATE SET
                   taper_normalised = excluded.taper_normalised,
                   action = 'reject',
                   decided_at = CURRENT_TIMESTAMP""",
            (lb, taper_norm),
        )
        c.execute(
            "DELETE FROM taper_attributions WHERE lb_number=? AND taper_normalised=?",
            (lb, taper_norm),
        )

    _run_write(_do, db_path)
    return get_attribution_for_lb(lb, db_path)


def mark_unresolved(lb: int, db_path: str | None = None,
                    source: str = "ui", note: str | None = None) -> dict | None:
    """Curator verdict: this taper conflict is undecidable — attribute nothing.

    For a genuine historical conflict (the same recording documented with two
    different tapers), there is no ground truth to pick, so the honest outcome is
    no attribution at all rather than a guessed pill. Writes a sticky
    'unresolved' row to the MASTER-tier ``taper_confirmations`` table (overwriting
    any prior decision for this lb) and deletes the current ``taper_attributions``
    row immediately, so the entry leaves both the review queue and the display
    without ever showing a taper. Future ``recompute`` runs stay suppressed via
    :func:`_apply_unresolved`. Reversible: a later confirm/reject overwrites the
    'unresolved' row (``taper_confirmations`` PK is lb_number alone).

    Args:
        lb: LB number whose conflict is being parked as undecidable.
        db_path: Optional database path override.
        source: Origin recorded in taper_decision_log ('ui'/'bulk'/'cli'/'revert').
        note: Optional free-text curator note for the audit trail.

    Returns:
        The updated ``taper_attributions`` row (None, since it is deleted).
    """
    init_db(db_path)
    conn = get_connection(db_path)
    # Record the contested taper for provenance (which value was on display when
    # parked); the apply logic suppresses every taper regardless of it.
    existing = conn.execute(
        "SELECT taper_normalised FROM taper_attributions WHERE lb_number=?", (lb,)
    ).fetchone()
    taper_norm = existing["taper_normalised"] if existing else "?"

    def _do(c: sqlite3.Connection) -> None:
        _log_decision(c, lb, "unresolved", taper_norm, source, note)
        c.execute(
            """INSERT INTO taper_confirmations (lb_number, taper_normalised, action, decided_at)
               VALUES (?, ?, 'unresolved', CURRENT_TIMESTAMP)
               ON CONFLICT(lb_number) DO UPDATE SET
                   taper_normalised = excluded.taper_normalised,
                   action = 'unresolved',
                   decided_at = CURRENT_TIMESTAMP""",
            (lb, taper_norm),
        )
        c.execute("DELETE FROM taper_attributions WHERE lb_number=?", (lb,))

    _run_write(_do, db_path)
    return get_attribution_for_lb(lb, db_path)


# ── Curation console: review queries + decision history (TODO-312) ────────────

_REVIEW_STATES = ("any", "undecided", "confirm", "reject", "unresolved")

# entries.date_str is M/D/YY, which sorts and MIN/MAXes wrong as text ('10/1/23'
# < '9/9/06'). This rewrites it to a sortable YYYY-MM-DD. The two-digit year
# pivots at 60: Dylan's first taped shows are 1961, so 60-99 is 19xx and 00-59
# is 20xx. Blank/malformed dates yield NULL, which SQLite sorts first ascending
# and MIN/MAX skip — both the behaviour we want.
#
# Pivot rationale: the corpus spans 1958 (earliest circulating tape) to the
# current year, so any split in [27, 57] separates them. 40 is used for
# headroom at both ends. A partial date like 'xx/xx/59' yields '1959-00-00',
# which sorts just before that year's real dates — the right place for it.
_SORTABLE_DATE = """
CASE WHEN e.date_str LIKE '%/%/%' THEN printf('%04d-%02d-%02d',
    CASE WHEN CAST(substr(e.date_str, instr(e.date_str, '/') + 1 +
                          instr(substr(e.date_str, instr(e.date_str, '/') + 1), '/'))
              AS INTEGER) >= 40
         THEN 1900 ELSE 2000 END
    + CAST(substr(e.date_str, instr(e.date_str, '/') + 1 +
                  instr(substr(e.date_str, instr(e.date_str, '/') + 1), '/')) AS INTEGER),
    CAST(substr(e.date_str, 1, instr(e.date_str, '/') - 1) AS INTEGER),
    CAST(substr(substr(e.date_str, instr(e.date_str, '/') + 1), 1,
                instr(substr(e.date_str, instr(e.date_str, '/') + 1), '/') - 1) AS INTEGER))
END
"""

_REVIEW_SORTS = {
    "lb": "e.lb_number",
    "date": _SORTABLE_DATE,
    "taper": "a.taper_normalised",
    "confidence": "a.confidence",
}
REVIEW_MAX_LIMIT = 500


def _review_filters(
    state: str | None = None,
    confidence: str | None = None,
    conflict: bool | None = None,
    taper: str | None = None,
    q: str | None = None,
    attributed: bool | None = None,
) -> tuple[str, list]:
    """Build the shared WHERE clause for the review queries.

    Applies to the ``entries e LEFT JOIN taper_attributions a LEFT JOIN
    taper_confirmations f`` shape used by :func:`list_review_rows` and
    :func:`taper_rollup`. The ``kind`` sub-filter is *not* here — it needs the
    parsed evidence list, so it is applied in Python by the caller.

    Args:
        state: Curator-decision state — one of :data:`_REVIEW_STATES`.
            'undecided' means no ``taper_confirmations`` row at all.
        confidence: Restrict to a ``taper_attributions.confidence`` tier.
        conflict: True/False restricts to conflict rows / non-conflict rows.
        taper: Restrict to one taper (raw or canonical; normalised here).
        q: Free-text search. An all-digit value matches lb_number exactly;
            otherwise a substring match over taper, date, location and the
            entry's own parsed taper name.
        attributed: True restricts to entries that have a ``taper_attributions``
            row, False to entries that have none. None applies no filter.

    Returns:
        (where_sql, params) — where_sql includes a leading " WHERE " or is "".

    Raises:
        ValueError: *state* is not a recognised value.
    """
    if state and state not in _REVIEW_STATES:
        raise ValueError(f"state must be one of {', '.join(_REVIEW_STATES)}")
    clauses: list[str] = []
    params: list = []
    if attributed is True:
        clauses.append("a.lb_number IS NOT NULL")
    elif attributed is False:
        clauses.append("a.lb_number IS NULL")
    if state and state != "any":
        if state == "undecided":
            clauses.append("f.lb_number IS NULL")
        else:
            clauses.append("f.action = ?")
            params.append(state)
    if confidence:
        clauses.append("a.confidence = ?")
        params.append(confidence)
    if conflict is not None:
        clauses.append("a.conflict = ?")
        params.append(1 if conflict else 0)
    if taper:
        clauses.append("a.taper_normalised = ?")
        params.append(_normalise_taper(taper) or taper)
    if q:
        term = q.strip()
        if term.isdigit():
            clauses.append("e.lb_number = ?")
            params.append(int(term))
        elif term:
            like = f"%{term}%"
            clauses.append(
                "(a.taper_normalised LIKE ? OR e.date_str LIKE ?"
                " OR e.location LIKE ? OR e.taper_name LIKE ?)"
            )
            params.extend([like, like, like, like])
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, params


def list_review_rows(
    state: str | None = None,
    confidence: str | None = None,
    conflict: bool | None = None,
    conflict_kind: str | None = None,
    taper: str | None = None,
    q: str | None = None,
    attributed: bool | None = None,
    limit: int = 100,
    offset: int = 0,
    sort: str = "lb",
    db_path: str | None = None,
) -> dict:
    """Return one page of the curation console's entry view, plus facet counts.

    One joined query replaces the old per-card ``/api/entry/<lb>`` round trip:
    every row already carries the entry context (date, location, the entry's own
    parsed taper and source chain) alongside the derived attribution and any
    sticky curator decision.

    Args:
        state: Curator-decision state filter (see :func:`_review_filters`).
        confidence: Confidence-tier filter.
        conflict: Restrict to conflict / non-conflict rows.
        conflict_kind: 'mention' drops series-vs-series conflicts (the hand-review
            queue), 'series' keeps only them. Applied in Python on the parsed
            evidence, so it is only meaningful together with ``conflict=True``.
        taper: Restrict to one taper.
        q: Free-text / LB-number search.
        attributed: True = only entries with an attribution, False = only those
            without, None = both.
        limit: Page size, clamped to [1, :data:`REVIEW_MAX_LIMIT`].
        offset: Page offset.
        sort: One of :data:`_REVIEW_SORTS` keys; prefix with '-' to descend.
        db_path: Optional database path override.

    Returns:
        ``{"rows": [...], "total": int, "limit": int, "offset": int,
        "counts": {...}}``. ``counts`` holds the facet totals for the filter
        chips (by decision state and by confidence tier) under the *same*
        filters minus the one each facet varies.

    Raises:
        ValueError: Bad *state*, *conflict_kind* or *sort* value.
    """
    if conflict_kind not in (None, "mention", "series"):
        raise ValueError("conflict_kind must be 'mention' or 'series'")
    desc = sort.startswith("-")
    sort_key = sort[1:] if desc else sort
    if sort_key not in _REVIEW_SORTS:
        raise ValueError(f"sort must be one of {', '.join(_REVIEW_SORTS)}")
    limit = max(1, min(int(limit), REVIEW_MAX_LIMIT))
    offset = max(0, int(offset))

    conn = get_connection(db_path)
    base = (
        " FROM entries e"
        " LEFT JOIN taper_attributions a ON a.lb_number = e.lb_number"
        " LEFT JOIN taper_confirmations f ON f.lb_number = e.lb_number"
    )
    where, params = _review_filters(state, confidence, conflict, taper, q, attributed)

    # conflict_kind needs parsed evidence, so it can't ride in SQL. It only ever
    # narrows conflict rows (131 of them today), so paging over the unfiltered
    # set and trimming in Python would mis-count; fetch the conflict slice whole
    # and page it here instead. Without the sub-filter, page in SQL as usual.
    if conflict_kind:
        rows = [dict(r) for r in conn.execute(
            f"SELECT e.lb_number, e.date_str, e.location, e.taper_name, e.source_chain,"
            f" a.taper_normalised, a.confidence, a.evidence_json, a.conflict,"
            f" a.confirmed_at, a.computed_at, ({_SORTABLE_DATE}) AS sort_date,"
            f" f.action AS decision, f.taper_normalised AS decision_taper,"
            f" f.decided_at{base}{where}"
            f" ORDER BY {_REVIEW_SORTS[sort_key]}{' DESC' if desc else ''}, e.lb_number",
            params,
        )]
        for r in rows:
            r["evidence"] = json.loads(r.pop("evidence_json") or "[]")
        kept = []
        for r in rows:
            if r["conflict"]:
                is_series = _is_series_vs_series(r["taper_normalised"], r["evidence"])
                if (conflict_kind == "mention") == bool(is_series):
                    continue
            kept.append(r)
        total = len(kept)
        page = kept[offset:offset + limit]
    else:
        total = conn.execute(f"SELECT COUNT(*){base}{where}", params).fetchone()[0]
        page = [dict(r) for r in conn.execute(
            f"SELECT e.lb_number, e.date_str, e.location, e.taper_name, e.source_chain,"
            f" a.taper_normalised, a.confidence, a.evidence_json, a.conflict,"
            f" a.confirmed_at, a.computed_at, ({_SORTABLE_DATE}) AS sort_date,"
            f" f.action AS decision, f.taper_normalised AS decision_taper,"
            f" f.decided_at{base}{where}"
            f" ORDER BY {_REVIEW_SORTS[sort_key]}{' DESC' if desc else ''}, e.lb_number"
            f" LIMIT ? OFFSET ?",
            [*params, limit, offset],
        )]
        for r in page:
            r["evidence"] = json.loads(r.pop("evidence_json") or "[]")

    return {
        "rows": page,
        "total": total,
        "limit": limit,
        "offset": offset,
        "counts": _review_counts(conn, confidence, conflict, taper, q, attributed, state),
    }


def _review_counts(
    conn: sqlite3.Connection,
    confidence: str | None,
    conflict: bool | None,
    taper: str | None,
    q: str | None,
    attributed: bool | None,
    state: str | None,
) -> dict:
    """Facet totals for the console's filter chips.

    Each facet group is counted with every *other* active filter applied but its
    own dimension left open, so a chip's number is what you would get by
    switching to it — not what is on screen now.

    Args:
        conn: Read connection.
        confidence: Active confidence filter.
        conflict: Active conflict filter.
        taper: Active taper filter.
        q: Active search term.
        attributed: Active attributed filter.
        state: Active decision-state filter.

    Returns:
        ``{"state": {...}, "confidence": {...}, "conflict": int, "total": int}``.
    """
    base = (
        " FROM entries e"
        " LEFT JOIN taper_attributions a ON a.lb_number = e.lb_number"
        " LEFT JOIN taper_confirmations f ON f.lb_number = e.lb_number"
    )
    # State facet: all filters except `state`.
    where, params = _review_filters(None, confidence, conflict, taper, q, attributed)
    state_counts = {s: 0 for s in _REVIEW_STATES if s != "any"}
    for row in conn.execute(
        f"SELECT COALESCE(f.action, 'undecided') AS s, COUNT(*) AS n{base}{where}"
        f" GROUP BY s", params,
    ):
        state_counts[row["s"]] = state_counts.get(row["s"], 0) + row["n"]

    # Confidence facet: all filters except `confidence`.
    where_c, params_c = _review_filters(state, None, conflict, taper, q, attributed)
    conf_counts: dict[str, int] = {}
    for row in conn.execute(
        f"SELECT a.confidence AS c, COUNT(*) AS n{base}{where_c} GROUP BY c",
        params_c,
    ):
        conf_counts[row["c"] or "none"] = row["n"]

    # Conflict facet: all filters except `conflict`.
    where_x, params_x = _review_filters(state, confidence, None, taper, q, attributed)
    conflict_n = conn.execute(
        f"SELECT COUNT(*){base}{where_x}"
        f"{' AND' if where_x else ' WHERE'} a.conflict = 1", params_x,
    ).fetchone()[0]

    where_t, params_t = _review_filters(state, confidence, conflict, taper, q, attributed)
    total = conn.execute(f"SELECT COUNT(*){base}{where_t}", params_t).fetchone()[0]
    return {
        "state": state_counts,
        "confidence": conf_counts,
        "conflict": conflict_n,
        "total": total,
    }


def taper_rollup(
    state: str | None = None,
    confidence: str | None = None,
    conflict: bool | None = None,
    q: str | None = None,
    db_path: str | None = None,
) -> list[dict]:
    """Per-taper rollup powering the console's grouped view.

    One GROUP BY over the same join as :func:`list_review_rows`, so the counts
    always agree with what the entry view shows for that handle. Ordered by
    undecided count descending — the handles with the most curation left first.
    Restricted to rows that actually have an attribution (a rollup of "no taper"
    would be one meaningless bucket).

    Args:
        state: Curator-decision state filter.
        confidence: Confidence-tier filter.
        conflict: Restrict to conflict / non-conflict rows.
        q: Free-text / LB-number search.
        db_path: Optional database path override.

    Returns:
        List of dicts: taper, total, confirmed, propagated, inferred, conflicts,
        decided, undecided, first_date, last_date.
    """
    conn = get_connection(db_path)
    where, params = _review_filters(state, confidence, conflict, None, q, True)
    rows = conn.execute(
        f"""SELECT a.taper_normalised AS taper,
                   COUNT(*) AS total,
                   SUM(a.confidence = 'confirmed')  AS confirmed,
                   SUM(a.confidence = 'propagated') AS propagated,
                   SUM(a.confidence = 'inferred')   AS inferred,
                   SUM(a.conflict = 1)              AS conflicts,
                   SUM(f.lb_number IS NOT NULL)     AS decided,
                   SUM(f.lb_number IS NULL)         AS undecided,
                   MIN({_SORTABLE_DATE}) AS first_date,
                   MAX({_SORTABLE_DATE}) AS last_date
            FROM entries e
            LEFT JOIN taper_attributions a ON a.lb_number = e.lb_number
            LEFT JOIN taper_confirmations f ON f.lb_number = e.lb_number
            {where}
            GROUP BY a.taper_normalised
            ORDER BY undecided DESC, total DESC, taper""",
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def list_decisions(lb: int | None = None, limit: int = 200,
                   db_path: str | None = None) -> list[dict]:
    """Return ``taper_decision_log`` rows, newest first.

    Args:
        lb: Restrict to one LB's history, or None for the global recent feed.
        limit: Maximum rows to return (clamped to [1, 1000]).
        db_path: Optional database path override.

    Returns:
        List of dicts: id, lb_number, action, taper_normalised, prev_action,
        prev_taper, source, note, decided_at, plus the entry's date_str and
        location for display.
    """
    init_db(db_path)
    conn = get_connection(db_path)
    limit = max(1, min(int(limit), 1000))
    where, params = ("", [])
    if lb is not None:
        where, params = " WHERE d.lb_number = ?", [lb]
    rows = conn.execute(
        f"""SELECT d.id, d.lb_number, d.action, d.taper_normalised, d.prev_action,
                   d.prev_taper, d.source, d.note, d.decided_at,
                   e.date_str, e.location
            FROM taper_decision_log d
            LEFT JOIN entries e ON e.lb_number = d.lb_number
            {where}
            ORDER BY d.id DESC LIMIT ?""",
        [*params, limit],
    ).fetchall()
    return [dict(r) for r in rows]


def revert_decision(log_id: int, db_path: str | None = None) -> dict:
    """Undo one logged decision by replaying the state it recorded as previous.

    Three cases, driven by the log row's ``prev_action``:

    - ``'confirm'`` / ``'reject'`` / ``'unresolved'`` — replay that decision on
      ``prev_taper`` via the matching public function, with ``source='revert'``.
      That writes its own log row, so the history stays append-only.
    - NULL (this was the first decision for that lb) — delete the
      ``taper_confirmations`` row *and* the derived ``taper_attributions`` row,
      then log an explicit 'revert' entry. The derived row has to go too: the
      undone decision had already rewritten it (a confirm stamps
      ``confidence='confirmed'`` + ``confirmed_at``), so leaving it would claim
      curator approval that no longer exists. What Layers 0/1 would have said
      instead is only knowable by re-running them, so the row is dropped and
      ``needs_recompute`` is returned True — a later ``/api/derived/recompute``
      rebuilds it.

    Args:
        log_id: ``taper_decision_log.id`` of the decision to undo.
        db_path: Optional database path override.

    Returns:
        ``{"log_id", "lb_number", "restored", "attribution", "needs_recompute"}``
        where ``restored`` is the prev_action replayed (None if cleared).

    Raises:
        ValueError: No such log id.
    """
    init_db(db_path)
    conn = get_connection(db_path)
    row = conn.execute(
        "SELECT lb_number, prev_action, prev_taper FROM taper_decision_log WHERE id=?",
        (log_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"no taper_decision_log row with id {log_id}")
    lb, prev_action, prev_taper = row["lb_number"], row["prev_action"], row["prev_taper"]
    note = f"revert of log #{log_id}"

    if prev_action == "confirm":
        attribution = confirm(lb, taper=prev_taper, db_path=db_path,
                              source="revert", note=note)
    elif prev_action == "reject":
        attribution = reject(lb, taper=prev_taper, db_path=db_path,
                             source="revert", note=note)
    elif prev_action == "unresolved":
        attribution = mark_unresolved(lb, db_path=db_path, source="revert", note=note)
    else:
        def _do(c: sqlite3.Connection) -> None:
            _log_decision(c, lb, "revert", prev_taper, "revert", note)
            c.execute("DELETE FROM taper_confirmations WHERE lb_number=?", (lb,))
            c.execute("DELETE FROM taper_attributions WHERE lb_number=?", (lb,))

        _run_write(_do, db_path)
        attribution = get_attribution_for_lb(lb, db_path)

    return {
        "log_id": log_id,
        "lb_number": lb,
        "restored": prev_action,
        "attribution": attribution,
        # Clearing a first-ever decision drops the derived row with it; only a
        # recompute can rebuild what Layers 0/1 would have said on their own.
        "needs_recompute": prev_action is None,
    }
