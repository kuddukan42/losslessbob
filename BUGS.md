BUG-407: verify_folder_lbdir pairs shntool hashes by file name only, so same-named tracks on different discs give false fails
Status: Open
File(s): backend/checksum_utils.py:907
Reported: 2026-12-27
Description: _norm() drops the folder, so when Disc1/Track01.shn and Disc2/Track01.shn are both listed, one shntool hash overwrites the other's and a good track is reported as failed. Seen on LB-1993, whose audio matches every LB MD5. Suggested fix: match the folder and name first, and fall back to the bare name only when it is unique.
Root cause: Unknown
Fix: —

BUG-405: WTRF post edit reports failure although the edit was saved
Status: Open
File(s): backend/wtrf_post_editor.py:215
Reported: 2026-12-23
Description: WTRF answers a successful edit with a redirect to the board (board=10.0), not to the topic. edit_post only accepts topic=<id>, so it returns ok False 'Unexpected redirect after edit' for a saved edit. Seen 2026-12-23 on topic 63181. post_lb_topic and post_reply already handle the board redirect; fix: on board= read the post back and compare.
Root cause: Unknown
Fix: —

BUG-404: venue_geocoded puts 13 venues on the wrong continent
Status: Open
File(s): data/losslessbob.db:venue_geocoded
Reported: 2026-12-14
Description: Found by tour-neighbour distance check (.debug/setlist_atlas/roads.py). Birmingham England -> Alabama (10 shows), Newcastle England -> Australia, London and Hamilton Ontario -> England / New Zealand, Vienna VA -> Austria, Medford OR -> Massachusetts, Southampton NY -> England, San Luis Obispo -> lon +120 (sign), Hamburg NY -> Germany, Cordoba Spain -> Argentina, Florence MA -> Italy, St Petersburg Russia -> Florida, Athens Greece -> Georgia. Same-name city fallback ignores region/country.
Root cause: Unknown
Fix: —

BUG-399: Map screen shows hard-coded sample counts and a sample location panel
Status: Open
File(s): gui_next/src/renderer/src/screens/ScreenMap.tsx:11,gui_next/src/renderer/src/screens/ScreenMap.tsx:39,gui_next/src/renderer/src/screens/ScreenMap.tsx:117
Reported: 2026-12-13
Description: Seen in the /verify tour on a 101-entry fixture DB: the header still said 6676 geocoded, the LB status filter 6,676 entries, and the side panel listed San Francisco Bay with 124 shows. These are literals in the component, not backend data.
Root cause: Unknown
Fix: —
