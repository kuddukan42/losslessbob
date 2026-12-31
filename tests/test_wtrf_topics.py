"""Which forum topics have their torrent in qBittorrent (backend/wtrf_topics.py)."""
from backend import db as database
from backend.wtrf_topics import topic_torrents

URL = "http://www.watchingtheriverflow.org/index.php?topic={}.msg1"


def _torrent(name, state="stalledUP", folder="/seeds"):
    return {"hash": name * 8, "state": state, "content_path": f"{folder}/{name}",
            "root_path": f"{folder}/{name}"}


def test_topics_are_matched_by_folder_and_by_repost(tmp_path):
    path = str(tmp_path / "t.db")
    database.init_db(path)
    conn = database.get_connection(path)
    conn.executemany(
        "INSERT INTO wtrf_downloads(lb_number, topic_url, seed_folder, status) VALUES(?,?,?,?)", [
            (1, URL.format(100), "/seeds/aaaa", "qbt_added"),
            (2, URL.format(200), "/seeds/bbbb", "qbt_added"),
            (3, URL.format(300), "/seeds/gone", "qbt_added"),
            (4, URL.format(400), "/seeds/aaaa", "skipped"),
            (5, URL.format(500), None, "retired")])
    conn.execute("INSERT INTO wtrf_reposts(topic_url, lb_number, old_infohash, new_infohash)"
                 " VALUES(?,5,'x','CCCCCCCCCCCCCCCCCCCCCCCCCCCCCCCC')", (URL.format(500),))
    conn.commit()
    got = topic_torrents([_torrent("aaaa"), _torrent("bbbb", "stoppedUP"), _torrent("cccc")], path)
    database.close_connection(path)
    assert got == {"100": {"lb": 1, "state": "stalledUP", "seeding": True},
                   "200": {"lb": 2, "state": "stoppedUP", "seeding": False},
                   "500": {"lb": 5, "state": "stalledUP", "seeding": True}}
