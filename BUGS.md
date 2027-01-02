BUG-427: Scraper takes file list and comment link into the description on pages with a stray tag
Status: Open
File(s): backend/scraper.py
Reported: 2027-01-01
Description: 36 LB pages with an unknown tag such as <flac,> in the text; the paragraph stays open to the end of the page. Parser fixed; the 36 stored entries still need the clean-up (live DB, tj's OK).
Root cause: Unknown
Fix: —
