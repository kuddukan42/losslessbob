"""Answers from the A/B listening pages (``listening_choices``, ``listening_verdicts``)."""

from backend.db import get_connection
from backend.db_queue import get_write_queue


def get_listening_choices(db_path=None) -> list[dict]:
    """Return every stored choice, latest first.

    Args:
        db_path: Optional database path override.

    Returns:
        Dicts with concert_date, lb_a, lb_b, preferred_lb (None = no audible
        difference), note and decided_at.
    """
    rows = get_connection(db_path).execute(
        "SELECT concert_date, lb_a, lb_b, preferred_lb, note, decided_at"
        " FROM listening_choices ORDER BY decided_at DESC, lb_a"
    ).fetchall()
    return [dict(r) for r in rows]


def set_listening_choice(concert_date: str, lb_a: int, lb_b: int,
                         preferred_lb: int | None, note: str = "") -> None:
    """Store the choice for a pair; a second one replaces the first.

    Args:
        concert_date: ISO date of the show.
        lb_a: One LB number of the pair (either order).
        lb_b: The other LB number.
        preferred_lb: The better-sounding one, or None for no audible difference.
        note: Free text.

    Raises:
        ValueError: The pair is one LB twice, or preferred_lb is not in it.
    """
    if lb_a == lb_b or preferred_lb not in (None, lb_a, lb_b):
        raise ValueError("preferred_lb must be one of two different LB numbers, or null")
    row = (min(lb_a, lb_b), max(lb_a, lb_b), concert_date, preferred_lb, note)
    get_write_queue().execute(lambda c: c.execute(
        "INSERT INTO listening_choices(lb_a, lb_b, concert_date, preferred_lb, note)"
        " VALUES(?,?,?,?,?) ON CONFLICT(lb_a, lb_b) DO UPDATE SET"
        " concert_date=excluded.concert_date, preferred_lb=excluded.preferred_lb,"
        " note=excluded.note, decided_at=CURRENT_TIMESTAMP", row))


def delete_listening_choice(lb_a: int, lb_b: int) -> None:
    """Forget the choice for a pair (either order)."""
    pair = (min(lb_a, lb_b), max(lb_a, lb_b))
    get_write_queue().execute(lambda c: c.execute(
        "DELETE FROM listening_choices WHERE lb_a=? AND lb_b=?", pair))


def get_listening_verdicts(db_path=None) -> list[dict]:
    """Return every stored "same tape or not" answer, latest first.

    Args:
        db_path: Optional database path override.

    Returns:
        Dicts with concert_date, lb_a, lb_b, verdict, note and decided_at.
    """
    rows = get_connection(db_path).execute(
        "SELECT concert_date, lb_a, lb_b, verdict, note, decided_at"
        " FROM listening_verdicts ORDER BY decided_at DESC, lb_a"
    ).fetchall()
    return [dict(r) for r in rows]


def set_listening_verdict(concert_date: str, lb_a: int, lb_b: int,
                          verdict: str, note: str = "") -> None:
    """Store whether two LBs are the same tape; a second answer replaces the first.

    Args:
        concert_date: ISO date of the show.
        lb_a: One LB number of the pair (either order).
        lb_b: The other LB number.
        verdict: ``same``, ``different`` or ``unsure``.
        note: Free text.

    Raises:
        ValueError: The pair is one LB twice, or the verdict is unknown.
    """
    if lb_a == lb_b or verdict not in ("same", "different", "unsure"):
        raise ValueError("needs two different LB numbers and same, different or unsure")
    row = (min(lb_a, lb_b), max(lb_a, lb_b), concert_date, verdict, note)
    get_write_queue().execute(lambda c: c.execute(
        "INSERT INTO listening_verdicts(lb_a, lb_b, concert_date, verdict, note)"
        " VALUES(?,?,?,?,?) ON CONFLICT(lb_a, lb_b) DO UPDATE SET"
        " concert_date=excluded.concert_date, verdict=excluded.verdict,"
        " note=excluded.note, decided_at=CURRENT_TIMESTAMP", row))


def delete_listening_verdict(lb_a: int, lb_b: int) -> None:
    """Forget the verdict for a pair (either order)."""
    pair = (min(lb_a, lb_b), max(lb_a, lb_b))
    get_write_queue().execute(lambda c: c.execute(
        "DELETE FROM listening_verdicts WHERE lb_a=? AND lb_b=?", pair))
