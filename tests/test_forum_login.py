"""WTRF login: retry on connection problems, and the reason for a failure."""
import pytest
import requests

from backend import forum_poster as fp

_LOGIN = f"{fp.FORUM_BASE}/index.php?action=login"
_FORM = ('<form action="/index.php?action=login2"><input type="hidden" name="tok" value="1">'
         "</form>")


class _Resp:
    def __init__(self, text="", status=200, url=_LOGIN + "2"):
        self.text, self.status_code, self.url = text, status, url

    def raise_for_status(self):
        raise requests.HTTPError(f"{self.status_code}")


class _Session:
    def __init__(self, get, post):
        self.headers, self.cookies, self.posts = {}, {}, []
        self._get, self._post = get, post

    def get(self, *_a, **_k):
        if isinstance(self._get, Exception):
            raise self._get
        return self._get

    def post(self, _url, data, **_k):
        self.posts.append(data)
        if self._post == "ok":
            self.cookies["SMFCookie431"] = "x"
            return _Resp()
        return self._post


@pytest.fixture
def sessions(monkeypatch):
    queue: list[_Session] = []
    used: list[_Session] = []

    def make():
        used.append(queue.pop(0))
        return used[-1]

    monkeypatch.setattr(fp.requests, "Session", make)
    monkeypatch.setattr(fp, "_LOGIN_RETRY_WAIT", 0)
    return queue, used


def test_login_sends_hidden_fields(sessions):
    queue, used = sessions
    queue.append(_Session(_Resp(_FORM), "ok"))
    assert fp._get_session("u", "p") is used[0]
    assert used[0].posts[0]["tok"] == "1"
    assert fp.login_error() == ""


@pytest.mark.parametrize("first", [requests.ReadTimeout("slow"), _Resp(status=503)])
def test_connection_problem_is_tried_again(sessions, first):
    queue, used = sessions
    queue += [_Session(first, "ok"), _Session(_Resp(_FORM), "ok")]
    assert fp._get_session("u", "p") is used[1]
    assert fp.login_error() == ""


def test_two_timeouts_give_the_reason(sessions):
    queue, _ = sessions
    queue += [_Session(requests.ReadTimeout("slow"), "ok") for _ in range(2)]
    assert fp._get_session("u", "p") is None
    assert "did not answer" in fp.login_error()


def test_wrong_password_is_not_tried_again(sessions):
    queue, used = sessions
    queue += [_Session(_Resp(_FORM), _Resp("Incorrect password")), _Session(_Resp(_FORM), "ok")]
    assert fp._get_session("u", "p") is None
    assert fp.login_error() == "incorrect password"
    assert len(used) == 1
