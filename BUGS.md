BUG-408: Map screen's Display checkboxes do nothing
Status: Open
File(s): gui_next/src/renderer/src/screens/ScreenMap.tsx
Reported: 2026-12-27
Description: Cluster markers, Color by decade, Heatmap overlay and Show venue labels are not connected to the map page. Heatmap exists there (toggleHeatmap); the other three would have to be built or the checkboxes removed.
Root cause: Unknown
Fix: —

BUG-407: verify_folder_lbdir pairs shntool hashes by file name only, so same-named tracks on different discs give false fails
Status: Open
File(s): backend/checksum_utils.py:907
Reported: 2026-12-27
Description: _norm() drops the folder, so when Disc1/Track01.shn and Disc2/Track01.shn are both listed, one shntool hash overwrites the other's and a good track is reported as failed. Seen on LB-1993, whose audio matches every LB MD5. Suggested fix: match the folder and name first, and fall back to the bare name only when it is unique.
Root cause: Unknown
Fix: —
