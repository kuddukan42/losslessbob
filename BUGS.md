BUG-424: TapeMatch families join recordings by different known tapers
Status: Open
File(s): backend/tapematch_sync.py,tools/tapematch/tapematch
Reported: 2026-12-29
Description: Found 2026-12-29 (TODO-388 follow-up): 56 families hold recordings with different confirmed tapers that LB does not link, mostly 2009-2015 (2010s: 62 of 776 such pairs merged, 8%). E.g. 2011-10-21 five tapers, 2013-10-25 four, correlations 0.02-0.4; the analysis.md of 2009-04-01 and 2014-07-03 already calls them over-merges, the app never hears of it. Several are real matches with a wrong or double credit (corr 0.9+: 1991-06-19, 2005-10-29, 2005-11-06, 2013-10-18 LB-12480/15112). Being checked with the drift matcher: tools/_omrun.py -> .debug/om_out.jsonl; list: tools/_om.py. Idea: in the sync, two confirmed tapers without an LB link stay apart unless the audio (corr or drift median) is clearly the same.
Root cause: Unknown
Fix: —
