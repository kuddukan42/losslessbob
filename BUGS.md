BUG-410: electron_driver --preview starts the real app and replaces the running backend
Status: Open
File(s): tools/electron_driver.mjs:456,gui_next/src/main/index.ts:151
Reported: 2026-12-27
Description: --renderer-only --preview runs 'npm run preview', which is electron-vite preview: it opens the real app on the desktop, kills whatever holds port 5174 and spawns its own backend, then the driver times out waiting for port 4173 and takes that backend down with it. Seen 2026-12-27 while the dev app was open (port 5173 busy blocks the default tier too). Fix: serve gui_next/out/renderer statically, or set LB_NO_BACKEND_SPAWN=1 and drop --preview; let the Vite tier pick a free port.
Root cause: Unknown
Fix: —

BUG-409: lbdir check takes a same-named track from another disc for an absent one
Status: Open
File(s): backend/checksum_utils.py
Reported: 2026-12-27
Description: verify_folder_lbdir falls back to the bare file name when a listed audio path is not on disk (_subdir_index), and with several same-named tracks it takes the last one. If Disc1/Track01.shn is absent and Disc2/Track01.shn is there, the absent track is reported as failed instead of missing. Found by reading the code while fixing BUG-407; not seen on a real LB yet.
Root cause: Unknown
Fix: —

BUG-408: Map screen's Display checkboxes do nothing
Status: Open
File(s): gui_next/src/renderer/src/screens/ScreenMap.tsx
Reported: 2026-12-27
Description: Cluster markers, Color by decade, Heatmap overlay and Show venue labels are not connected to the map page. Heatmap exists there (toggleHeatmap); the other three would have to be built or the checkboxes removed.
Root cause: Unknown
Fix: —
