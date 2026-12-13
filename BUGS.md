BUG-399: Map screen shows hard-coded sample counts and a sample location panel
Status: Open
File(s): gui_next/src/renderer/src/screens/ScreenMap.tsx:11,gui_next/src/renderer/src/screens/ScreenMap.tsx:39,gui_next/src/renderer/src/screens/ScreenMap.tsx:117
Reported: 2026-12-13
Description: Seen in the /verify tour on a 101-entry fixture DB: the header still said 6676 geocoded, the LB status filter 6,676 entries, and the side panel listed San Francisco Bay with 124 shows. These are literals in the component, not backend data.
Root cause: Unknown
Fix: —
