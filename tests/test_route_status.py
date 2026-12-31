"""Collection route drift: private LBs belong in the private folder, not the year's mount."""

import pytest

from backend.db.collection import PRIVATE_LABEL, _route_status

MOUNTS = [
    {"id": 1, "label": "Main", "root_path": "/m/LB-Public"},
    {"id": 2, "label": "Old", "root_path": "/old"},
]
ROUTES = {1997: "Main"}
PRIVATE = "/m/LB-Private"


@pytest.mark.parametrize("path, status, private_root, want, expected", [
    ("/m/LB-Private/a", "private", PRIVATE, "ok", PRIVATE_LABEL),
    ("/m/LB-Private/a", "missing", PRIVATE, "ok", PRIVATE_LABEL),
    ("/m/LB-Private/a", "public", PRIVATE, "wrong_mount", "Main"),
    ("/m/LB-Public/1997/a", "private", PRIVATE, "wrong_mount", PRIVATE_LABEL),
    ("/elsewhere/a", "private", PRIVATE, "no_mount", PRIVATE_LABEL),
    ("/m/LB-Public/1997/a", "public", PRIVATE, "ok", "Main"),
    ("/old/a", "public", PRIVATE, "wrong_mount", "Main"),
    ("/m/LB-Private/a", "private", "", "no_mount", "Main"),
])
def test_private_folder(path, status, private_root, want, expected):
    got = _route_status(path, "4/12/97", MOUNTS, ROUTES, private_root, status)
    assert (got["route_status"], got["route_expected_mount"]) == (want, expected)
    assert got["in_private_folder"] is (private_root != "" and "LB-Private" in path)


def test_private_without_a_date():
    got = _route_status("/m/LB-Private/a", "", MOUNTS, ROUTES, PRIVATE, "private")
    assert got["route_status"] == "ok"
