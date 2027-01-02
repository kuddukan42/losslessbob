#!/usr/bin/env python3
"""Build the web page of the wanted-audio list: what is missing, and a text to ask for it.

One self-contained HTML file, rebuilt by ``tools/wanted_audio.py --apply``.

  .venv/bin/python3 tools/wanted_audio_page.py       # -> projects/losslessbob_wanted/index.html
"""
from __future__ import annotations

import csv
import html
import logging
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.checksum_utils import LOCAL_PROBLEMS_DIRNAME  # noqa: E402

LIST = ROOT / "data/exports/media8_audit/wanted_audio.csv"
OUT = Path.home() / "Documents/projects/losslessbob_wanted/index.html"
LB_URL = "http://www.losslessbob.wonderingwhattochoose.com/detail/LB-{:05d}.html"
FFP = "ffp:"
logger = logging.getLogger("wanted_audio_page")

# key, heading, explanation, (problem in the list -> words on the page)
GROUPS = (
    ("missing", "Music is missing", "We don’t have this music. Any copy with LB’s checksum "
     "fixes it.", {
         "track absent": "Track not there",
         "empty track": "Empty file",
         "wrong recording": "Wrong recording",
         "no audio at all (LB gives only FFPs)": "No audio at all"}),
    ("version", "Another version", "Complete and playable, but the files are an alternate version "
     "that LB lists beside the main one.", {"other version (xref)": "Alternate version"}),
    ("files", "Only the file differs", "The music is complete and the same as LB’s. Only LB’s "
     "original files would match the checksum, so these can wait.",
     {"right audio, different file": "Same music, other file"}),
)
CSS = """
:root{--bg:#111a2b;--card:#1a2740;--head:#22324f;--hover:#243554;--rule:#3b4d6e;--text:#f3f6fb;
--soft:#b9c6da;--link:#8fd0ff;--blue:#58b4f5;--ink:#0f1726;--red:#ff8a8a;color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:16px/1.5 "Open Sans",system-ui,sans-serif}
main{max-width:1080px;margin:0 auto;padding:28px 24px 64px}
h1{font-size:28px;line-height:1.25;margin:0 0 4px}
h2{font-size:20px;margin:36px 0 2px}
p{margin:0;color:var(--soft);max-width:78ch;text-wrap:pretty}
a{color:var(--link)}
.tools{display:flex;flex-wrap:wrap;gap:10px;margin-top:20px}
input,button{font:inherit;color:var(--text);background:var(--card);border:1px solid var(--rule);
border-radius:6px;padding:8px 14px;min-height:42px}
input{flex:1 1 240px;min-width:0;background:#0c1320}
input::placeholder{color:var(--soft)}
button{cursor:pointer}
button:hover{background:var(--hover)}
button.main{background:var(--blue);border-color:var(--blue);color:var(--ink);font-weight:600}
:focus-visible{outline:2px solid var(--blue);outline-offset:2px}
.list{margin-top:12px;border:1px solid var(--rule);border-radius:6px;overflow:hidden}
.row{display:grid;grid-template-columns:96px 112px minmax(0,1fr) 190px 124px 20px;gap:0 16px;
align-items:center;padding:10px 16px}
.cols{background:var(--head);color:var(--soft);font-size:14px}
details{background:var(--card);border-top:1px solid var(--rule)}
summary{cursor:pointer;list-style:none}
summary::-webkit-details-marker{display:none}
summary:hover,details[open]>summary{background:var(--hover)}
summary:focus-visible{outline-offset:-2px}
.lb{font-weight:600}
.num{font-variant-numeric:tabular-nums}
.need{text-align:right;white-space:nowrap}
.row>.arrow{width:9px;height:9px;border:solid var(--soft);border-width:0 2px 2px 0;
transform:rotate(45deg);justify-self:center;margin-top:-4px}
details[open] .arrow{transform:rotate(-135deg);margin-top:4px}
.missing .what{color:var(--red)}
.tag{color:var(--soft);font-size:14px}
.more{padding:14px 16px 18px;border-top:1px solid var(--rule)}
.more p+p{margin-top:6px}
.more b{color:var(--text);font-weight:600}
table{width:100%;border-collapse:collapse;margin:14px 0}
th,td{text-align:left;padding:6px 12px 6px 0;border-bottom:1px solid var(--rule);
vertical-align:middle;overflow-wrap:anywhere}
th{color:var(--soft);font-weight:400;font-size:14px}
td:last-child{width:21em;font-variant-numeric:tabular-nums;color:var(--soft)}
.acts{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
#none{margin-top:28px}
[hidden]{display:none!important}
@media(max-width:760px){main{padding:20px 14px 48px}h1{font-size:24px}.cols{display:none}
.list details:first-of-type{border-top:0}
.row{grid-template-columns:auto 1fr 20px;gap:2px 12px;padding:12px 14px}
.place{grid-column:1/3;grid-row:2}.what{grid-column:1/3;grid-row:3}
.need{grid-column:1/3;grid-row:4;text-align:left;color:var(--soft)}
.row>.arrow{grid-column:3;grid-row:1/5}
.more{padding:14px}td,th{display:block;border:0;padding:0}thead{display:none}
tr{display:block;padding:7px 0;border-bottom:1px solid var(--rule)}td:last-child{width:auto;
font-size:14px}.tools button{flex:1 1 auto}}
"""
JS = """
const $=s=>[...document.querySelectorAll(s)],q=document.getElementById('q');
q.addEventListener('input',()=>{const w=q.value.toLowerCase().split(/\\s+/).filter(Boolean);
$('details').forEach(d=>{d.hidden=!w.every(x=>d.dataset.find.includes(x))});
$('section').forEach(s=>{s.hidden=!s.querySelector('details:not([hidden])')});
document.getElementById('none').hidden=!!document.querySelector('section:not([hidden])')});
// navigator.clipboard only exists on https and localhost; this page is also read over http
async function copy(text){if(navigator.clipboard){try{await navigator.clipboard.writeText(text);
return true}catch(e){}}const t=document.createElement('textarea');t.value=text;
t.style.cssText='position:fixed;top:0;opacity:0';document.body.append(t);t.select();
let ok=false;try{ok=document.execCommand('copy')}catch(e){}t.remove();return ok}
document.addEventListener('click',async e=>{const b=e.target.closest('button[data-copy]');if(!b)return;
const from=b.dataset.copy==='all'?$('details[data-ask]'):[b.closest('details')];
const ok=await copy(from.map(d=>d.querySelector('template').content.textContent.trim())
.join('\\n\\n')),old=b.dataset.label||(b.dataset.label=b.textContent);
b.textContent=ok?'Copied':'Copying failed';setTimeout(()=>{b.textContent=old},1800)});
"""


def note_facts(folder: Path | None, lb: int) -> dict:
    """Read the facts the page shows from a folder's 'Local Problems' note.

    Args:
        folder: The collection folder, or None.
        lb: LB number.

    Returns:
        ``{"of": tracks LB lists or None, "have": text, "tried": text}``.
    """
    facts = {"of": None, "have": "", "tried": ""}
    notes = list((folder / LOCAL_PROBLEMS_DIRNAME).glob(f"LB-{lb:05d}*.txt")) if folder else []
    if len(notes) != 1:
        return facts
    text = notes[0].read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    if (m := re.search(r"(?m)^Affected:\s+\d+ of (\d+)", text)):
        facts["of"] = int(m.group(1))
    for key, head in (("have", "What we have"), ("tried", "What was tried")):
        if (m := re.search(rf"(?m)^{head}\n((?:  .*\n?)+)", text)):
            facts[key] = " ".join(ln.strip() for ln in m.group(1).splitlines())
    return facts


def request_text(lb: int, day: str, place: str, tracks: list[dict], of: int | None) -> str:
    """Return the plain text that asks for one LB's tracks, to paste into a post or mail."""
    ffp = all(t["lb_md5"].startswith(FFP) for t in tracks)
    count = "all tracks" if len(tracks) == of else \
        f"{len(tracks)} track{'s' if len(tracks) > 1 else ''}"
    lines = [f"LB-{lb} {day} {place}".replace("  ", " ") + f": {count}"]
    lines += [f"{t['lb_md5'].removeprefix(FFP)}  {t['track']}" for t in tracks]
    return "\n".join(lines) + ("\n(flac fingerprints)" if ffp else "")


def render(rows: list[dict], entries: dict[int, dict], today: str) -> str:
    """Return the whole page.

    Args:
        rows: The wanted-audio list (``lb, problem, folder, track, lb_md5``).
        entries: Per LB: ``of, have, tried, private``.
        today: Date shown on the page.

    Returns:
        HTML text.
    """
    esc = html.escape
    by_lb: dict[int, list[dict]] = {}
    for row in rows:
        by_lb.setdefault(int(row["lb"]), []).append(row)
    sections = []
    for key, title, about, words in GROUPS:
        items = []
        for lb, tracks in by_lb.items():
            if tracks[0]["problem"] not in words:
                continue
            info = entries.get(lb, {})
            name = re.sub(r"\s*\(LB-\d+\)(?:-NFT)?\s*$", "", tracks[0]["folder"])
            m = re.match(r"(\d{4}-[\dx]{2}-[\dx]{2})\s+(.*)", name)
            day, place = m.groups() if m else ("", name)
            of, n = info.get("of"), len(tracks)
            what = words[tracks[0]["problem"]]
            private = info.get("private", False)
            facts = "".join(f"<p><b>{label}:</b> {esc(info[k])}</p>" for k, label in
                            (("have", "What we have"), ("tried", "Tried so far")) if info.get(k))
            kind = "FLAC fingerprint" if tracks[0]["lb_md5"].startswith(FFP) else "MD5"
            body = "".join(f"<tr><td>{esc(t['track'])}</td><td>"
                           f"{esc(t['lb_md5'].removeprefix(FFP))}</td></tr>" for t in tracks)
            find = f"lb-{lb} lb-{lb:05d} {name} {what} {'private' if private else ''}".lower()
            ask = "" if private or key == "files" else " data-ask"
            items.append((day or "9999", f"""
<details data-find="{esc(find)}"{ask}><summary class="row"><span class="lb num">LB-{lb}</span>
<span class="num">{day}</span><span class="place">{esc(place)}{
' <span class="tag">(private LB)</span>' if private else ''}</span>
<span class="what">{what}</span><span class="need num">{n}{f' of {of}' if of else ''}<span
 class="tag"> track{'s' if (of or n) > 1 else ''}</span></span><span class="arrow"></span></summary>
<div class="more">{facts}<table><thead><tr><th>Track wanted</th><th>LB’s {kind}</th></tr></thead>
<tbody>{body}</tbody></table><div class="acts"><button data-copy="one">Copy as text</button>
{
'' if private else f'<a href="{LB_URL.format(lb)}">LB page</a>'}</div>
<template>{esc(request_text(lb, day, place, tracks, of))}</template></div></details>"""))
        if items:
            total = sum(len(t) for t in by_lb.values() if t[0]["problem"] in words)
            sections.append(f"""<section class="{key}"><h2>{title}</h2>
<p>{total} tracks in {len(items)} LBs. {about}</p><div class="list"><div class="row cols">
<span>LB</span><span>Date</span><span>Show</span><span>Problem</span>
<span class="need">Wanted</span><span></span></div>{''.join(h for _, h in sorted(items))}</div>
</section>""")
    lead = (f"{len(rows)} tracks in {len(by_lb)} LBs, as of {today}. Tracks leave the list when a "
            "file with LB’s checksum arrives." if rows else
            f"Nothing is missing, as of {today}.")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Wanted LB audio</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Open+Sans:wght@400;600&amp;display=swap">
<style>{CSS}</style></head><body><main><h1>Wanted LB audio</h1><p>{lead}</p>
<div class="tools"><input id="q" type="search" aria-label="Search the list"
 placeholder="Search by LB number, date or place">
<button class="main" data-copy="all">Copy request list</button></div>
<p class="tag" style="margin-top:8px">The request list leaves out private LBs and the ones where
only the file differs.</p>{''.join(sections)}<p id="none" hidden>Nothing on the list matches.</p>
</main><script>{JS}</script></body></html>
"""


def build(out: Path = OUT, list_path: Path = LIST) -> Path:
    """Write the page from the list, the live database (read only) and the notes.

    Args:
        out: The HTML file.
        list_path: The wanted-audio CSV.

    Returns:
        The file written.
    """
    from backend.paths import DB_PATH
    with list_path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    entries: dict[int, dict] = {}
    with sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True) as conn:
        for lb in {int(r["lb"]) for r in rows}:
            path = conn.execute("SELECT disk_path FROM my_collection WHERE lb_number = ?",
                                (lb,)).fetchone()
            status = conn.execute("SELECT lb_status FROM lb_master WHERE lb_number = ?",
                                  (lb,)).fetchone()
            entries[lb] = note_facts(Path(path[0]) if path and path[0] else None, lb) | {
                "private": bool(status and status[0] == "private")}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(rows, entries, date.today().isoformat()), encoding="utf-8")
    logger.info("page: %s", out)
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    build()
