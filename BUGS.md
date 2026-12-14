BUG-402: Scraper takes 'CD2' for a taper name
Status: Open
File(s): backend/db/taper.py
Reported: 2026-12-14
Description: extract_taper_and_source returns 'cd2' for LB-1709 and LB-8703, whose description has a bare 'CD2' line once the tracks are moved to the setlist. Stored rows are still NULL there; a forced re-scrape would write 'cd2'.
Root cause: Unknown
Fix: —

BUG-401: Scraper drops linked LB numbers from descriptions ('same recording as LB-1706' is stored as 'same recording as')
Status: Open
File(s): backend/scraper.py
Reported: 2026-12-14
Description: scrape_entry collects loose text nodes of <body> but not the <a> elements between them. Sample of 1,500 cached pages: 733 (49%) have a linked LB number that is missing from entries.description/setlist. The cached pages in data/site/detail still hold the links, so a fix can re-parse them without asking the site.
Root cause: Unknown
Fix: —

BUG-399: Map screen shows hard-coded sample counts and a sample location panel
Status: Open
File(s): gui_next/src/renderer/src/screens/ScreenMap.tsx:11,gui_next/src/renderer/src/screens/ScreenMap.tsx:39,gui_next/src/renderer/src/screens/ScreenMap.tsx:117
Reported: 2026-12-13
Description: Seen in the /verify tour on a 101-entry fixture DB: the header still said 6676 geocoded, the LB status filter 6,676 entries, and the side panel listed San Francisco Bay with 124 shows. These are literals in the component, not backend data.
Root cause: Unknown
Fix: —
