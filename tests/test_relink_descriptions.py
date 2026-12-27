"""tools/relink_descriptions.py: linked LB numbers go back into old descriptions (TODO-379)."""
import pytest

from tools.relink_descriptions import relink

TRACKS = "1 Song A, 2 Song B, 3 Song C, 4 Song D"
PAGE = ('<html><body><p>\nversion "a"</p>same recording as <a href="LB-01706.html">LB-1706</a>'
        f' but this one is better<hr/>{TRACKS}</body></html>')
OLD = 'version "a"\n\nsame recording as\n\nbut this one is better'
NEW = 'version "a"\n\nsame recording as LB-1706 but this one is better'


@pytest.mark.parametrize("stored,outcome,new", [
    (OLD, "update", NEW),
    (f"{OLD}\n\n{TRACKS}", "update", f"{NEW}\n\n{TRACKS}"),  # oldest parser: tracks kept in
    (NEW, "current", None),
    ("typed in by hand", "edited", None),
])
def test_relink(stored, outcome, new):
    assert relink(PAGE, stored) == (outcome, new)


def test_page_without_links_is_current():
    assert relink("<html><body><p>nothing linked</p></body></html>",
                  "nothing linked") == ("current", None)
