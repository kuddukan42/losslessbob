"""A forum timeout after the send must not read as "not posted" (double posts)."""
import types

import pytest
import requests

from backend import forum_poster as fp

BOARD = f"{fp.FORUM_BASE}/index.php?board=16.0"
TOPIC = f"{fp.FORUM_BASE}/index.php?topic=5.0"


def _resp(text="", status=200, location=""):
    return types.SimpleNamespace(text=text, status_code=status, url="",
                                 headers={"Location": location} if location else {})


class Session:
    """Answers from two lists; an exception in a list is raised."""

    def __init__(self, gets, posts):
        self.gets, self.posts, self.sent = list(gets), list(posts), 0

    def _next(self, queue):
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def get(self, *_a, **_k):
        return self._next(self.gets)

    def post(self, *_a, **_k):
        self.sent += 1
        return self._next(self.posts)


SLOW = requests.ReadTimeout("read timed out")
LISTING = _resp('<a href="index.php?topic=9.0">Show (LB-00001)</a>')
FORM = _resp('<form action="index.php?action=post2"><input type="hidden" name="seqnum" value="1">'
             '<input name="subject" value="Re: x"><textarea name="message"></textarea></form>')


@pytest.fixture
def torrent(tmp_path):
    path = tmp_path / "a.torrent"
    path.write_bytes(b"d4:infod4:name1:aee")
    return path


def _topic(monkeypatch, torrent, session):
    monkeypatch.setattr(fp, "_get_session", lambda *_a: session)
    monkeypatch.setattr(fp, "_scrape_form_fields", lambda *_a: ({"seqnum": "1"}, BOARD, ""))
    return fp.post_lb_topic(1, torrent, "u", "p", {}, 16,
                            subject_override="Show (LB-00001)", body_override="x")


def test_slow_board_page_is_read_again(monkeypatch, torrent):
    session = Session([SLOW, LISTING], [_resp(status=302, location=BOARD)])
    res = _topic(monkeypatch, torrent, session)
    assert res["ok"] and "topic=9" in res["topic_url"] and session.sent == 1


def test_accepted_post_stays_ok_when_the_board_never_answers(monkeypatch, torrent):
    res = _topic(monkeypatch, torrent,
                 Session([SLOW] * fp._BOARD_TRIES, [_resp(status=302, location=BOARD)]))
    assert res == {"ok": True, "topic_url": BOARD}


def test_topic_sent_without_answer_is_unverified(monkeypatch, torrent):
    res = _topic(monkeypatch, torrent, Session([], [SLOW]))
    assert not res["ok"] and res["unverified"]


def test_topic_never_connected_is_a_plain_failure(monkeypatch, torrent):
    res = _topic(monkeypatch, torrent, Session([], [requests.ConnectTimeout("no route")]))
    assert not res["ok"] and "unverified" not in res


@pytest.mark.parametrize("gets, posts, unverified", [
    ([FORM], [SLOW], True),
    ([FORM, SLOW], [_resp(status=302, location=BOARD)], True),
    ([SLOW], [], False),
])
def test_reply_timeouts(monkeypatch, torrent, gets, posts, unverified):
    session = Session(gets, posts)
    monkeypatch.setattr(fp, "_get_session", lambda *_a: session)
    res = fp.post_reply(TOPIC, torrent, "hello", "u", "p")
    assert not res["ok"] and bool(res.get("unverified")) is unverified
