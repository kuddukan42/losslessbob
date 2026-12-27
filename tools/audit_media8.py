"""Read-only MEDIA8 audit from lbmove's recorded MD5s; only names, sizes and dates are read."""

import csv
import os
import pickle
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

R = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(R))
from backend.checksum_utils import (  # noqa: E402
    AUDIO_EXTS,
    PROBLEM_DIRNAMES,
    _is_unreconcilable_entry,
    _norm_fname,
    parse_lbdir_file,
)
from tools.fill_info_files import is_junk, is_own_lbdir  # noqa: E402

D = "/mnt/MEDIA8"
OUT = R / "data/exports/media8_audit"
OUT.mkdir(exist_ok=True)
t = time.time()


def log(*a):
    print(f"[{time.time() - t:6.0f}s]", *a, flush=True)


# 1. walk (metadata only), cached
disk = {}


def walk(p, deep=True):
    subs = []
    with os.scandir(p) as it:
        for e in it:
            if e.is_dir(follow_symlinks=False):
                if e.name not in PROBLEM_DIRNAMES:  # evidence, not part of the LB
                    subs.append(e.path)
            else:
                s = e.stat(follow_symlinks=False)
                disk[e.path[len(D) + 1 :]] = (s.st_size, s.st_mtime_ns)
    if deep:
        for x in subs:
            walk(x)
    return subs


from concurrent.futures import ThreadPoolExecutor  # noqa: E402

with ThreadPoolExecutor(4) as pool:
    list(
        pool.map(
            walk, [y for top in ("LB-Public", "LB-Private") for y in walk(f"{D}/{top}", False)]
        )
    )
log("files on disk", len(disk))

# 2. recorded md5s
s = sqlite3.connect(f"file:{R}/data/exports/lb_migrate/copy_state.db?mode=ro", uri=True)
st = {
    os.fsdecode(a): (b, c, d, os.fsdecode(e) if e else None, f)
    for a, b, c, d, e, f in s.execute(
        "select rel,size,mtime,md5,target,verified from files where current=1"
    )
}
import json  # noqa: E402

# LBs filed after the move, read once on their own.
if (OUT / "read_after_move.jsonl").exists():
    for line in open(OUT / "read_after_move.jsonl"):
        e = json.loads(line)
        st[e["rel"]] = (e["size"], e["mtime"], e["md5"], None, 1)
# Follow the info-file fill and the renames made since the move.

now_at = {}  # recorded path -> present path
fills = {}
for r in csv.DictReader(open(OUT / "info_fill_done.csv", errors="surrogateescape")):
    if r["result"] == "done":
        fills[r["folder"][len(D) + 1 :] + "/" + r["name"]] = r["md5"]
        if r["aside"]:
            fills[r["folder"][len(D) + 1 :] + "/" + r["aside"]] = r["old_md5"]
moved, begun = {}, {}
for line in open(OUT / "path_done.jsonl"):
    e = json.loads(line)
    if e["event"] == "start":
        begun[e["lb"]] = e
    elif e["event"] in ("done", "undone"):
        b = begun[e["lb"]]
        f = b["folder"][len(D) + 1 :]
        step = {f"{f}/{o}": f"{f}/{n}" for o, n in b["moves"].items()}
        back = {v: k for k, v in moved.items() if k.startswith(f + "/")}
        for o, n in step.items():
            moved[back.get(o, o)] = n
orig = {n: o for o, n in moved.items()}
md5, fresh = {}, Counter()
stale = []
for rel, (size, mt) in disk.items():
    src = orig.get(rel, rel)
    if rel in fills or (rel in orig and src in fills):
        md5[rel] = fills.get(rel) or fills[src]
        fresh["ok, filled"] += 1
        continue
    r = st.get(src)
    if not r:
        fresh["not in move record"] += 1
        stale.append((rel, "not in move record"))
        continue
    m = r[2] or (st.get(r[3], (0,) * 5)[2] if r[3] else None)
    mrec = r[1] if r[1] is not None else (st.get(r[3], (0,) * 5)[1] if r[3] else None)
    if size != r[0]:
        fresh["size changed"] += 1
        stale.append((rel, "size changed"))
        continue
    if mrec and abs(mrec - mt) > 2_000_000_000:
        fresh["date changed"] += 1
        stale.append((rel, "date changed"))
        continue
    if not m:
        fresh["no md5"] += 1
        stale.append((rel, "no md5"))
        continue
    md5[rel] = m
    fresh["ok"] += 1
gone = [
    r for r in st if r.startswith(("LB-Public/", "LB-Private/")) and moved.get(r, r) not in disk
]
(OUT / "md5_now.pkl").write_bytes(pickle.dumps(md5))
log("record vs disk", dict(fresh), "in record but not on disk", len(gone))
everywhere = defaultdict(list)
for rel, r in st.items():
    m = r[2]
    if m:
        everywhere[m].append(moved.get(rel, rel))

# 3. folders
c = sqlite3.connect(f"file:{R}/data/losslessbob.db?mode=ro", uri=True)
c.text_factory = lambda b: b.decode("utf8", "replace")
coll = {lb: p[len(D) + 1 :] for lb, p in c.execute("select lb_number,disk_path from my_collection")}
folders = defaultdict(list)
for lb, p in coll.items():
    folders[p].append(lb)
files_of = defaultdict(dict)
homeless = 0
for rel in disk:
    p = os.path.dirname(rel)
    while p and p not in folders:
        p = os.path.dirname(p)
    if p:
        files_of[p][rel[len(p) + 1 :]] = md5.get(rel)
    else:
        homeless += 1
log(
    "collection folders",
    len(folders),
    "LBs",
    len(coll),
    "folders absent/empty",
    sum(p not in files_of for p in folders),
    "files outside any LB folder",
    homeless,
)

man = defaultdict(list)
for f in os.scandir(R / "data/site/files"):
    m = re.match(r"LBF-(\d+)-(.*)$", f.name)
    if m and is_own_lbdir(f.name):
        man[int(m[1])].append(f.path)
log("LBs in collection with a canonical lbdir", sum(lb in man for lb in coll))
def loose(n):
    return re.sub(r"[^a-z0-9/]+", "_", n.lower())
def kind(n):
    return "audio" if Path(n).suffix.lower() in AUDIO_EXTS else "sidecar"
rows, tot, perlb = [], Counter(), {}
claimed = defaultdict(set)
exts = Counter()
for lb, p in sorted(coll.items()):
    if lb not in man:
        perlb[lb] = None
        continue
    have = files_of.get(p, {})
    norm = {_norm_fname(k): k for k in have}
    lo = {loose(k): k for k in norm}
    bym = defaultdict(list)
    for k, m in have.items():
        bym[m].append(k)
    seen, want = Counter(), {}
    for mf in man[lb]:
        d = parse_lbdir_file(mf)
        for n, h in d["md5"]:
            if not n.startswith("[shntool]"):
                want.setdefault((n, h), 1)
    names = defaultdict(set)
    for n, h in want:
        names[n].add(h)
    for n, hs in names.items():
        k = kind(n)
        path = norm.get(n)
        v = lo.get(loose(n))
        note = ""
        if path is not None and have[path] in hs:
            r = "ok"
        elif v and have[norm[v]] in hs:
            r, path = "ok, name differs in case/symbols", norm[v]
        else:
            hit = [x for h in hs for x in bym.get(h, [])]
            if hit:
                path2 = hit[0]
                r = (
                    "right file, wrong folder"
                    if os.path.basename(loose(n)) == os.path.basename(loose(path2))
                    else "right file, other name"
                )
                note = path2
                claimed[p].update(hit)
            elif _is_unreconcilable_entry(n):
                r = "cannot be checked (lbdir itself / flaw report)"
            elif path is not None and have[path] is None:
                r = "changed since move"
            elif path or v:
                r = "present, MD5 differs"
                path = path or norm[v]
                note = have[path]
            else:
                r = "missing"
                e = [x for h in hs for x in everywhere.get(h, [])]
                if e:
                    note = "copy at " + e[0]
        if k == "sidecar" and r in ("missing", "present, MD5 differs") and is_junk(n):
            r = "cannot matter (junk)"
        if path:
            claimed[p].add(path)
        seen[k, r] += 1
        tot[k, r] += 1
        if r not in ("ok",) and not r.startswith("cannot"):
            rows.append((lb, p, k, r, n, note, "|".join(hs)))
        if r == "missing":
            exts[k, Path(n).suffix.lower()] += 1
    perlb[lb] = seen
log("lbdir entries:")
[print("   ", k, v) for k, v in sorted(tot.items())]
print("missing by type", exts.most_common(20))
print(
    "missing with same file elsewhere on MEDIA8",
    sum(r[3] == "missing" and bool(r[5]) for r in rows),
)
def bad(k, res):
    return sum(1 for x in perlb.values() if x and any(a == k and b == res for a, b in x))
print("LBs affected:")
[print("   ", k, bad(*k)) for k in sorted(tot)]
def clean(x):
    return x and all(b == "ok" or b.startswith("cannot") for _, b in x)
print(
    "LBs fully clean",
    sum(bool(clean(x)) for x in perlb.values()),
    "| no manifest",
    sum(x is None for x in perlb.values()),
    "| manifest without md5 rows",
    sum(x is not None and not x for x in perlb.values()),
)
print(
    "LBs with all audio present+matching",
    sum(
        bool(x)
        and any(a == "audio" for a, _ in x)
        and all(b.startswith(("ok", "right")) for a, b in x if a == "audio")
        for x in perlb.values()
    ),
)
ex = Counter()
for p, h in files_of.items():
    if not all(lb in man for lb in folders[p]):
        continue
    for k in h:
        if k in claimed[p]:
            continue
        b = os.path.basename(k)
        ex[
            "LBF attachment"
            if b.startswith("LBF-")
            else "mychecksums"
            if "mychecksums" in b
            else "extras/ or rename_log"
            if k.startswith("extras/") or b == "rename_log.txt"
            else "audio"
            if kind(b) == "audio"
            else "other"
        ] += 1
print("files not listed in lbdir", dict(ex))

# 4. LB database checksums
db = defaultdict(lambda: defaultdict(dict))
for lb, h, n, k in c.execute(
    "select lb_number,lower(checksum),filename,chk_type from checksums where xref=0"
):
    db[lb][k][h] = n
res, dbr, need = Counter(), [], []
for lb, p in coll.items():
    d = db.get(lb)
    if not d:
        res["no checksums in DB"] += 1
        continue
    hs = set(files_of.get(p, {}).values())
    m = d.get("m", {})
    miss = [x for x in m if x not in hs]
    if m and not miss:
        res["every LB MD5 is in the folder"] += 1
        continue
    res[
        "some LB MD5s absent"
        if len(miss) < len(m)
        else ("no LB MD5 matches" if m else "only FFP/shn in DB")
    ] += 1
    dbr.append(
        (
            lb,
            p,
            len(m),
            len(miss),
            len(d.get("f", {})),
            len(d.get("s", {})),
            "|".join(m[x] for x in miss[:5]),
        )
    )
    need.append(p)
log("DB check", dict(res))
nf = sum(1 for p in need for k in files_of.get(p, {}) if k.lower().endswith(".flac"))
print("FLAC headers to read to settle FFP for those", nf)
for name, head, data in (
    ("lbdir_issues.csv", "lb folder kind result listed_name note listed_md5", rows),
    ("db_md5_issues.csv", "lb folder db_md5s absent ffps shns examples", dbr),
    ("not_covered.csv", "file why", stale),
):
    with open(OUT / name, "w", newline="", errors="surrogateescape") as f:
        w = csv.writer(f)
        w.writerow(head.split())
        w.writerows(data)
with open(OUT / "missing_info_wishlist.csv", "w", newline="", errors="surrogateescape") as f:
    w = csv.writer(f)
    w.writerow("lb folder state name md5".split())
    w.writerows(
        (r[0], r[1], r[3], r[4], r[6])
        for r in rows
        if r[2] == "sidecar" and r[3] in ("missing", "present, MD5 differs")
    )
print("gone sample", gone[:5])
log("done")
