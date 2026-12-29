BUG-424: TapeMatch families join recordings by different known tapers
Status: Open
File(s): backend/tapematch_sync.py,tools/tapematch/tapematch
Reported: 2026-12-29
Description: Found 2026-12-29 (TODO-388 follow-up): 56 families hold recordings with different confirmed tapers that LB does not link, mostly 2009-2015 (2010s: 62 of 776 such pairs merged, 8%). E.g. 2011-10-21 five tapers, 2013-10-25 four, correlations 0.02-0.4; the analysis.md of 2009-04-01 and 2014-07-03 already calls them over-merges, the app never hears of it. Several are real matches with a wrong or double credit (corr 0.9+: 1991-06-19, 2005-10-29, 2005-11-06, 2013-10-18 LB-12480/15112). Wider: 247 of 2,031 families are held only by weak links (no LB word, corr < 0.5, no drift link). Two tapers in one hall share the loudspeakers' music, not the applause: of 22 pairs by different tapers the 3 real matches have crowd share >= 0.85, most others < 0.5; of 562 known-same pairs 2 are < 0.5. Rule built, off: drift_links.split_by_crowd. Measuring 359 pairs: tools/_weakrun.py -> data/tapematch/drift/weak.jsonl (+ .debug/om_out.jsonl). Next: store the scores, dry run on a copy, list for tj, switch on with OK; then let measure_run score weak merges of new runs too (not while the 184 dates run).
Root cause: Unknown
Fix: —
