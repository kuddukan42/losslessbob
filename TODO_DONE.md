<!-- 2026-07-29: historical duplicate ids from the pre-ledger.py era were renumbered in this file; renumbered entries carry a `Formerly:` field. Ids referenced in git commit messages and in CHANGELOG entries predating 2026-07-29 may refer to the pre-renumber numbering. -->
# Completed TODO Archive
# Active/open tasks are in TODO.md. Entries here are Done or Cancelled.

TODO-394: Correct ten entries whose date or place contradicts the known shows
Priority: Medium
Status: Done
Added: 2027-01-01
Closed: 2027-01-02
Description: Found 2027-01-01 by comparing concert entries with Olof's show list, setlists and file names. Awaiting tj's OK. Date: LB-14787 4/7/01 -> 4/27/01; LB-13228 4/5/17 -> 5/4/17; LB-12944 8/31/00 -> 8/31/10. Place: LB-4537 Jackson -> Baton Rouge; LB-7951 Seattle -> Portland, Oregon; LB-9794 Offenbach -> West Berlin; LB-13109 Wantagh -> New York, Beacon Theatre; LB-15904 Brooklyn -> New York; LB-6903 London -> Liverpool; LB-8627 Salt Lake City -> Park City. Change entries and log in corrections, as done for LB-16776. Also LB-12816: its place (Austin -> Thibodaux, Louisiana) and setlist were corrected 2026-12-28 (TODO-380) in corrections only, so the lists still show Austin. Also awaiting tj: reject three same-recording links where LB only says 'may be same recording or nearby tapers' and the sound comparison puts them in different families; each loses its borrowed taper credit: 7110/1681 (ltm), 11461/10402 (warburton), 12805/11804 (net taper f). Checked 2027-01-02: of 18 such links 9 carry a credit; five are measured as the same tape and stay (7684, 7685, 13290, 15262, 15263), 3583/9870 (1991-06-06) is not measured yet. Then consider a Quality rule for it.
2027-01-02, tj's OK: eleven entries corrected (LB-12816 with its setlist), two borrowed taper credits removed (LB-7110, LB-11804). LB-11461 keeps Warburton: LB matches it to LB-325 by clapping. No Quality rule: the whole collection was compared once, and new entries come a few a week. Second LB-3796 torrent removed from qBittorrent.

TODO-234: TapeMatch family over-merge review — 22 series-vs-series taper conflicts
Priority: Medium
Status: Done
Added: 2026-07-13
Closed: 2027-01-01
Description: After the TODO-213 taper-attribution curation pass (non-taper credits excluded, robert removed, mention-downgrade rule) the taper_attributions conflict queue dropped to 53, of which 22 are SERIES-vs-SERIES: two *legitimate* taper series (e.g. ltc/ltg, net taper a/net taper i, lta/ntj) attributed to members of one recording_families family, both with strong (series_code/explicit) evidence. These are NOT an attribution bug and NOT a wordlist fix — they indicate the fingerprint/clustering pulled two genuinely different sources into one family (a false-merge). Recurs around prolific series: net taper a (10 merges), ltb (6), ltc/ltg (5). Approach: for each of the 22, pull the family's members + tapematch evidence (observations.db corr / duration / explicit signals for the pair), decide split vs keep; if split, the family_meta review_flag or a family-split path in tapematch is the lever, then re-run taper_attribution.recompute(). Belongs to the tapematch calibration/family subsystem, not backend/db.py taper curation. Query for the 22: SELECT lb_number, evidence_json FROM taper_attributions WHERE conflict=1 — filter to rows whose candidate tokens are all lt[a-z]/net taper [a-z]. Related: [TODO-213].
All conflicts decided: confirmed_different split out, 1997-04-05 and 1995-03-16 stay together, wrong links rejected, 1995-10-02 and 1990-10-11 measured as one tape each (LB is right). 1990-10-11 is regrouped by the night run of TODO-333.

TODO-393: Seed the 83 recent WTRF topics that lack only 1-3 pieces
Priority: Low
Status: Done
Added:
Closed: 2027-01-01
Description: Measured 2026-12-31: 106 WTRF topics are not_seeded because the overlay hashes 1-3 pieces short (a text file differs or is missing, audio complete); 83 of them are recent (topic id 62900 and up). The walk refuses short overlays on purpose since TODO-376 (old swarms never finish them). For fresh topics the missing pieces should come from the swarm in seconds: run tools/wtrf_seed_board.py with --allow-partial-overlay for those topics only, a first few, check each reaches 100%, retire any that does not. Waits for tj's OK; then maybe allow it in the nightly walk for posts younger than two weeks.
2027-01-01: first scheduled clean-up checked: 46 recorded short seeds complete, LB-11174 removed after 22 h without its last piece, none waiting; the daily walk does this from now on

TODO-388: tapematch: match tapes whose speed drifts (short windows, local speed search)
Priority: High
Status: Done
Added: 2026-12-28
Closed: 2027-01-01
Description: Found 2026-12-28 while validating TODO-318. Pairs LB calls the same recording read near 0 in TapeMatch but match clearly when 3 s windows are searched at a finely stepped speed (0.03%). tools/tapematch/drift_probe.py (log data/tapematch/drift_probe/todo318_20261228.log), 12 windows per pair, median best correlation: known same 0.70/0.88/0.82; known different 0.25/0.16/0.11/0.22/0.20; claimed same 881-9776 0.46, 3998-7220 0.64, 1864-3998 0.48, 9802-10784 0.51, 1785-9779 0.34, 1783-9777 up to 0.71, 1809-9260 0.40, 1177-11796 0.82, 1199-11797 0.78, 4625-15076 0.77 (constant 3.4% speed difference); unclear 881-3870 0.27; no match 245-5533 and 245-7099 (LB puts 5533 about 5% faster, outside the +-4% searched). All matches in plain mono (no polarity), with the speed wandering up to 1% inside one show. Also 1618-5768 (stored corr 0.019) and 3344-9240 (0.224) match at 0.67-0.98 at a constant 0.03% offset. The matcher's speed estimate is rejected on such pairs and falls back to 1.0. This may explain many of the 1,960 pairs (1,002 dates) LB calls the same and TapeMatch splits. Work: a rescue leg for those pairs only, scored on the frozen set for false merges first; the decision needs the lag to drift smoothly as well as the level, since different tapes of one show reach 0.33 per window. Not a rebuild of TODO-185 (patchwork overlap). PILOT 2026-12-28: tools/tapematch/tapematch/drift.py (follows one tape through another in 3 s windows) on 40 random frozen-set dates (137 pairs, seed 1): at median >= 0.5 it finds 27/27 known links and 14 of 33 missed ones, with 0 of 77 false; the highest different-tape score is 0.41, mostly 2001 pairs at equal speed. Not wired into the verdict. FULL RUN 2026-12-28 (data/tapematch/drift/full.jsonl, 2,964 pairs): at median >= 0.5 it finds 650/664 known links, 343/831 missed ones and 11/1,469 labelled different. Those 11 were judged by the applause at the ends of songs (drift.crowd_match): 7 also match there, so the label is wrong (1993-08-28 5903/7173 is bit-identical, 1993-02-11 3212/4364 are two JTT transfers of one master, 2001-10-10 448/9068, 1990-08-24 2519/12628, 1994-07-19 789/2898, 1993-02-17 7034/8677, and 1995-03-31 1884/10825 on the music alone: 0.965); 3 are other tapes made close by (1993-02-20 5881/14823, 1998-06-03 3325/4394, 1998-06-07 4373/10407: share 0.29-0.31) and 1994-04-07 2529/8397 is unclear (0.63). Crowd level as a share of the music's: 0.88-1.07 on 16 known links, 0.16-0.57 on most different tapes. So the median alone is not safe; median plus crowd share is. RUNNING: the crowd check on every pair at 0.3 or more plus 100 known links (data/tapematch/drift/crowd.jsonl). WEAKNESS: the lock looks only 120 s around the same position, so a set in another play order is missed (LB-10825 with its bonus tracks first, LB-6939 with its discs switched, both LB's own names). REMAINING: read the crowd run, propose a rule to tj; nothing is wired into the verdict. CROWD RUN DONE 2026-12-28 (data/tapematch/drift/crowd.jsonl, 770 pairs, 0 errors). PROPOSED RULE: median >= 0.45 and crowd share >= 0.8, on pairs LB calls the same: 96/100 sampled known links, 347 of 831 missed links, 9 of 1,469 labelled different (5903/7173, 1884/10825, 448/9068, 2519/12628, 3212/4364, 789/2898, 7034/8677, 2984/10896, 5357/10896; label looks wrong for most, but the check cannot tell apart tapes made right beside each other, which 448/9068 may be: LB says the taper seems very close to the other's stand). Simulated on the app families: 346 links on 267 dates join 314 families; one, 2980/5680 (1999-04-29), is held back because it would join 2980 and 4539, which LB calls different (0.49, share 0.42). List: data/exports/drift_links_20261228.json. APPLIED 2026-12-29: scores in observations.db drift_scores (tools/tapematch/drift_links.py), bars in config.yaml drift_links, joined by backend/tapematch_sync.py on every sync; tapematch_session.py scores new runs. Switch off: drift_links.enabled false, then sync. Pairs LB says nothing about are untested.
2027-01-01: last 58 pairs (31 dates) measured in the night run, silent_all.jsonl imported (10,850 pairs) and synced; nothing left. Backups data/backups/losslessbob_pre388b_20270101_081700.db and observations_pre388b_20270101_081700.db

TODO-293: tapematch — calibrate the §3 banter/ASR signal and decide its weight
Priority: Medium
Status: Done
Added: 2026-07-30
Closed: 2026-12-31
Description: The signal is BUILT and DARK (asr.enabled: false, no addon_links rule reads banter_score). Shipped 2026-07-30: tapematch/asr.py, pairs.banter_score + banter_n_utts_a/b + banter_n_matched + banter_offset_sec, new transcripts table, 46 tests. Live proof on 2003-05-11: LB-01097/13538 scored 0.778 with 2 corroborating utterances at a consistent -16.3s offset on a pair whose corr is only 0.233 (same performance, very different-sounding tapes -- exactly the case music-based signals miss); the different-taper pair LB-01015/01046 correctly scored 0.0.

Work (spec §0 dark-launch contract): (1) enable asr on a labeled multi-source date set and pull the banter_score distribution split by frozen-set truth label; (2) DONE 2026-08-07 -- see below; (3) cross-check banter_offset_sec against each pair's alignment lag (a high score at an implausible offset is coincidence); (4) only then propose an addon_links rule, and only after a synth/frozen-set regression run. Detail + the two empirically-set gates are in CALIBRATION_PROGRESS.md '§3 banter/ASR signal'.

Step (2) DONE 2026-08-07 -- scalar is now matched-count-aware. Two corrections to this item as written: (a) "banter_n_matched is persisted so this is re-derivable without re-transcribing" was FALSE -- observations.db has 33,103 pairs with ZERO non-NULL banter_score and an empty transcripts table, since asr.enabled:false means nothing ever persists it; the 2003-05-11 figures above came from an unarchived dev run. The decision was therefore taken analytically against asr.banter_score itself. (b) The defect is worse than "2-of-2 scores like 8-of-8": the old denominator min(n_a,n_b,cap) is built from tunable ASR knobs (max_gaps, max_total_sec, model size, the confidence gates), so with evidence held fixed at 2 corroborating utterances the score falls 1.000 -> 0.500 as yield rises 2 -> 4. Since raising yield is this item's own stated next move, every planned improvement would have depressed true pairs and invalidated any threshold set beforehand. New default score_mode: witnesses = sum(sim)/score_denominator_cap (yield-independent, saturating); score_mode: rate keeps the old scalar; BOTH are always computed and persisted (pairs.banter_score = selected, new pairs.banter_score_rate = always rate, both also in results.json), so step (1) compares the two distributions from ONE transcription pass. score_denominator_cap 8 -> 4 (provisional -- under 'witnesses' it sets the whole scale, and at 8 every real pair compresses into ~[0.25,0.5]); step (1) confirms it. Free to do now only because no addon_links rule reads the score yet. 5 new tests in tests/test_asr.py.

Known limiter -- REVISED 2026-08-07 by the full-show coverage experiment (detail in CALIBRATION_PROGRESS.md '§3 banter/ASR signal'). Coverage is NOT the limiter: transcribing all five 2003-05-11 sources end to end costs ~10s each (~600x realtime), so full-show ASR is free, and yield rose only 2-9 -> 6-13 because a 2003 Dylan show contains ~50 seconds of speech (the announcer intro + the band intro). Revised priorities: (a) vad_filter:true is the real limiter and fails SILENTLY -- full-show ASR on 2003-04-18 (98 min) and 2003-11-01 (121 min) returned ZERO utterances each, and it is not the confidence gates (still zero with all three disabled); with vad_filter:False the same Dallas source yields 32 utterances in its first 300s at no_speech_prob 0.63, well inside the shipped 0.8 gate. Silero VAD discards announcer-over-crowd-noise, NULLing whole dates. (b) The announcer intro is tour BOILERPLATE (confirmed -- the same scripted announcement recovered from 2003-04-18), so matching on it identifies 'a 2002+ Dylan show', not this show; it drives 7 of 9 true-different pairs above zero, and the documented 'correct negative' LB-01015/01046 is not one -- it scores 0.708 once coverage reaches the intro. always_head_sec guarantees transcription of the LEAST identifying utterance for the which-show question. (c) DEFECT: consecutive fragments of ONE sentence count as independent witnesses toward min_corroborating (that pair's 4 'corroborations' are 4 chunks of a single announcement) -- affects the shipped windowed path too; fix before any threshold. (d) Still open from before: boundary-robust matching ('Judge Rossell is on the drums' vs 'God, the sun is on the drums', Dice 0.33) costs real matches at min_similarity 0.5. Scope caution: three dates, all 2002-03, an era when Dylan barely spoke on stage -- re-run on a 1970s date before concluding corpus-wide.
Closed 2026-12-31 (tj): stays off (asr.enabled false, no link rule). Speech proves the show, not the recording: 20 of 83 same recordings score 0.5 or more, 1 of 41 different ones, 0 of 200 from other dates; two tapers in one hall record the same words. Could serve to check misdated 1970s tapes.

TODO-136: Post editor form for existing WTRF posts
Priority: Low
Status: Done
Added: 2026-06-10
Closed: 2026-12-30
Description: Add a UI form to edit the subject and body of a WTRF forum topic that was
previously posted through the app (or discovered via TODO-135 scraper). The backend
already has the topic_url stored in forum_posts; use SMF's edit-post endpoint (POST to
index.php?action=post2 with the existing msg ID and sa=useredit or equivalent). The GUI
should surface this as an "Edit post…" action on the forum post history entry for an LB
entry — pre-populate subject/body from a scrape of the existing topic, allow editing in a
textarea, then submit. Depends on TODO-135 for posts not originally made through this app.
Live edit of a WTRF post through the app confirmed working by tj on 2026-12-30.

TODO-389: tapematch: run the 184 dates that have no result
Priority: High
Status: Done
Added: 2026-12-29
Closed: 2026-12-30
Description: Found 2026-12-29: 166 dates have a run folder but no result, because a folder was not on disk that day (109), too few were (45), or the run crashed; the queue counts any run folder as done, so they were never retried. 18 more were never tried. With all folders on MEDIA8 they can run now: 852 recordings, about 18 h at 75 s each. List: tools/tapematch/build_retry_queue.py; run: tapematch_session.py --batch tools/tapematch/retry_queue.txt --allow-missing (20 dates lack a folder); then sync to the app. The run empties and refills /mnt/DATA0/examples/tapematch and writes observations.db: needs tj's OK and a backup.
183 of 184 dates have a result (851 recordings) and are in the app: families 9,184 -> 9,741, none lost. 2019-04-17 has none: LB-14849 holds two empty files (Local Problems note exists).

TODO-375: WTRF: resolve 1,662 no-LB posts by title date + content check
Priority: Medium
Status: Done
Added: 2026-11-01
Closed: 2026-12-30
Description: 1,662 seen topics were dropped with no LB number; 1,160 have a title date with a held same-date LB (DB count, not content-checked). Would need one torrent download per post. Needs tj's call.
Done 2026-12-30: 844 posts read, 396 left out as videos by title; 689 posts matched to an owned LB by checksums or file sizes (41 from the forum archive). 669 seed at 100%, about 346 of them already did; 20 do not: our files are named or laid out differently (17), a sidecar differs, or the folder is in use. LB numbers recorded in wtrf_downloads. LB lists some sets twice (16340=16308, 16353=16369, 16480=16453, 16484=16461)

TODO-299: Triage the 312 checksum disputes and surface them in the GUI
Priority: Medium
Status: Done
Added: 2026-08-05
Closed: 2026-12-29
Description: Follow-up to TODO-296, rewritten 2026-08-06 for the two-reference audit shipped in TODO-300 (the earlier "188 high-confidence db_mismatch" framing is superseded). `lb checksum-audit` now judges each source against both the checksums table and the LB's own lbdir manifest, and tools/checksum_dispute_report.py pairs the two per track into 312 findings across 93 LBs — every one at status=open. (Counts refreshed 2026-08-06 after TODO-302 added collection-folder sidecars as a source and split the receipt bucket by audio impact.) Triage them by verdict, because the fix differs: (a) 191 db_error (uploader and lbdir agree, only the DB differs) — a transcription error repairable in one checksums row, and the highest-value work since 177 findings overall carry an orphan value whose owner gets a bare NOT FOUND today; (b) 13 audio_differs (DB and lbdir agree, both differ from the uploader, and the FFP moved) — the LB carries a different or damaged recording, not a DB fix but a re-source/flag decision, and see TODO-301 before trusting the count; (c) 27 retag (MD5-only, FFP agrees — same audio, rewritten container; the DB is not wrong about the audio but the uploader's original still fails an MD5 lookup, so decide whether to ingest the uploader's value as an accepted alternate) plus 9 receipt_unknown; (d) 72 lbdir_only. 49 findings come only from collection-folder sidecars (source_kind='collection') and need `lb checksum-audit --include-collection` to reproduce. Record verdicts via PUT /api/checksum-disputes/<id> (note: one finding = up to two rows, so a verdict may need applying to both ids). GUI work unchanged and still open: the lookup result detail items carry a dispute{} annotation and the summary a disputed count, but no screen reads either — surface it in the lookup/diff result view, add a curator triage list (GET /api/checksum-disputes, which now accepts a reference filter), and consider a badge on the entry detail screen when an LB has open disputes. Re-running the audit is cheap (30s) and preserves verdicts, so it can be wired into the flat-file update pipeline once triage exists.
Screen shipped and triage done; 51 findings stay open in the app because we hold neither LB's nor the uploader's version, so nothing can settle them (tj 2026-12-29)

TODO-201: Curator review of census-flagged frozen-set labels (265 pairs)
Priority: Medium
Status: Done
Added: 2026-07-04
Closed: 2026-12-29
Description: fn_label_census.py flags 265/855 (31.0%) of the remaining corr<0.05 frozen FN
with objective label-noise markers (128 explicit "different recording" curator text, 162
speed-corrected duration ratio >15% off unity). These require curator domain judgment (only
the 3 machine-provable negative flips went into regression_set_v2.json). Reviewing them
would re-base the honest recall denominator (~52% at current tp if all confirmed). Use
calibration_audit.html for browsing; census output lists the pairs + evidence snippets.
No label flipped beyond the 83 of July (tj's OK 2026-12-29): the audio confirms 75 'same' labels, a duration difference alone or a text about another LB is no evidence of a wrong label; 1432/2939 and 2468/12372 stay unsure

TODO-303: Locate Olof's bobtalk quotes in our audio and add a play button
Priority: Medium
Status: Done
Added: 2026-08-07
Closed: 2026-12-29
Description: tj's idea, and it inverts the failed TODO-293 approach. Instead of asking ASR to PRODUCE transcripts (which fails -- see TODO-293 and CALIBRATION_PROGRESS.md '§3 banter/ASR signal'), use Olof's already-curated bobtalk as the target and use ASR only to LOCATE it in our own audio. Fuzzy-matching a garbled decode against a KNOWN string is a far easier problem than open transcription, so large-v3's fidelity ceiling stops mattering. The stored artifact is a timestamp, not a transcript: (lb_number, event_id, quote_index, t_start, confidence) -- small, and a low-confidence match degrades to "no play button" rather than to wrong text on screen.

Data on hand: olof_events.bobtalk is populated for 859 events (median 538 chars, max 19,329), concentrated where Dylan actually talked (674 of 859 in the 70s-90s; only 65 in the 2000s). 812 of 826 bobtalk dates have audio on disk = 3,275 source recordings. 766 of 859 (89%) also have olof_songs setlist rows. Quotes carry positional cues: 606 blocks have a 'before' cue, 436 an 'after' cue, 198 an 'introduction' cue, and 542 name a known song title. Separately, 18 bobtalk sidecar files ship inside collection folders (incl. LB-13216 "1979 - All the BobTalk") -- too sparse to be a primary source, useful as a validation set.

PoC RESULT (1978-12-16 Hollywood Sportatorium, ev5020, LB-00212, 154 min, 29 tracks == 29 setlist songs): decode a window around EVERY track boundary once, then let each quote argmax Dice (asr.content_tokens, already shipped) over all windows. 5 of 10 quotes located confidently, 2 marginal, 3 no-match. The separation is the usable part: every confident match beats its runner-up by 3-6x (0.82 vs 0.17, 0.76 vs 0.14, 0.72 vs 0.12, 0.59 vs 0.14, 0.54 vs 0.15) while every failure ties its runner-up (0.00/0.00, 0.10/0.10). So best-vs-second-best is a self-calibrating confidence rule -- no threshold tuning. Cost 443s per source (29 windows, 8 threads, batch running concurrently).

Design notes learned the hard way: (a) do NOT guess which boundary holds a quote from the setlist position -- track/setlist mapping drifts, and guessing failed in BOTH directions (a 'that was <song>' = after-cue correction made quote 1 worse, 0.49 -> 0.06). Scan all boundaries instead. (b) Track filenames are numeric (d1t01.shn / track001.flac), so title->filename matching is impossible; boundaries, not names, are the anchor. (c) Requires model: large-v3 + vad_filter: False -- base garbles too much and VAD silently drops speech entirely (TODO-293). (d) Multiple sources per date give redundancy: a quote missing from one tape may be present on another.

Work: (1) generalise the PoC (tools/_bobtalk_scan.py was the throwaway -- rewrite properly under tools/); (2) persist matches to a new table + confidence; (3) parse the 55 short bobtalk blocks that look like release-metadata bleed rather than speech; (4) GUI: render the Olof bobtalk block on the entry/show screen with a play button per located quote, hidden when confidence is low; (5) decide scope -- 3,275 source recordings at ~440s each is ~400 single-stream hours, so run it selectively (one best source per date) or parallel.
The 60 shows never searched are done: 47 more quotes located (44 + 3 after the empty-track fix, LB-11900 included). LB-12265 (1991-06-26) could not be searched: its folder holds only text files

TODO-204: emb-gated MrMsDTW confirmation probe (near-miss band rescue)
Priority: Low
Status: Done
Added: 2026-07-04
Deferred (2026-07-09): calibration frozen for the 7/09–7/12 window
  (WORK_PACKAGE_2026-07-09 decision 1) — this is the parked breakthrough probe;
  12× embed-cache artifacts retained for it.
Closed: 2026-12-28
Description: The emb near-miss band (both-conventions in [0.55, 0.75)) holds 34 low-corr FN
+ 39 frozen negatives (~73 pairs total) — too mixed to threshold, small enough for expensive
per-pair alignment. Probe: synctoolbox MrMsDTW alignment on band pairs only, then confirm
via residual corr (the trusted zero-FP-risk signal); true same-tape pairs flip, negatives
fail to confirm. Ceiling ≈ +34 TP (+1.6 recall pts). Also targets staircase/heavy-drift
pairs where the anchor/lag aligner fails. Rejected alternatives from the same review
(measured grounds): spectral-ratio stationarity = shipped spec_stationarity, rejected, 4.6%
FN coverage (alignment-gated); Panako-style speed-invariant hashing = wrong failure mode
(fp_triplet fails on same-show COLLISION Δ≈0, not speed; many sources cap at 3-4kHz HF);
htdemucs stem geometry = EQ shifts stems differentially (invariance claim fails) + massive
compute. UNBLOCKED 2026-07-05: TODO-202 densification done (12× REJECTED, 5×/0.75 kept —
net +1 flip only at the plateau edge; see TIER_B_FULLSET_REPORT.md); the near-miss band
stands, and embed_cache_12x/ + fullset_pairs_12x_scores.json are retained as a second
measurement the probe can cross-check band pairs against.
REMEASURED 2026-07-27 (while closing TODO-184; fullset_pairs_scores.json, both conventions
in [0.55, 0.75)):
  - CEILING HAS DROPPED. The band is now 50 pairs, not ~73: 39 frozen negatives (UNCHANGED,
    exactly as described) + **11 low-corr FN, down from 34**. The negatives held still while
    two thirds of the FN side was already rescued by other means -- presumably the 07-20
    corpus rescore (TODO-254/235) and/or TODO-255 frozen-set gating. So the realistic ceiling
    is ~+11 TP / ~+0.5 recall pts, not +34 / +1.6. The 12x scoring is smaller still (42 pairs:
    36 neg + 6 fn_lowcorr), so the probe's own cross-check measurement is thinner too.
  - THE BAND SEPARATES PERFECTLY BY CURATOR TESTIMONY. All 11 fn_lowcorr pairs are
    curator-contradicted same-source claims (lb_says_same=1, verdict=different_family); all 39
    negatives are not. Zero crossover. That makes the band an unusually clean 11-pair labeled
    test set -- a true same-tape pair should flip under MrMsDTW confirmation and a negative
    should not, with curator testimony as an independent label. 11 pairs is a cheap probe, and
    that cheapness (not the recall number) is now the argument for running it.
  - NOT A SUBSTITUTE FOR TODO-273. The band covers 11 of the 1,822 curator-contradicted pairs
    (0.6%); against the 826 of those that are scored in the fullset at all, still only 1.3%.
    Widening to EITHER convention in band gives 343 pairs / 117 contradicted, but that band is
    not the calibrated one. Segment-level overlap (TODO-273) remains the corpus-scale lever;
    this probe is a narrow, well-labeled experiment alongside it.
  - The "calibration frozen for the 7/09-7/12 window" deferral above is expired, and TODO-202
    already discharged the other blocker -- this is parked on inertia, not on a live constraint.
  - The 11 pairs: (1988-09-03, 2588/14344) (1989-07-19, 2216/2448) (1989-08-05, 7993/12848)
    (1991-06-06, 4089/12326) (1992-05-11, 5938/12553) (1992-06-30, 763/764) (1996-06-19,
    1919/5498) (1996-11-23, 4155/7134) (1997-02-10, 3279/12897) (1998-01-20, 10583/11496)
    (2001-03-13, 471/5370).
Answered with the drift matcher of TODO-388 instead of MrMsDTW (median / crowd share). Match: 5938/12553 0.62/0.99, 7993/12848 0.51/0.84. Just under the proposed cutoff: 2588/14344 0.43/1.01. Different crowd: 471/5370 0.42/0.59, 4155/7134 0.33/0.40. No match: 2216/2448 0.13, 4089/12326 0.14, 763/764 0.25 (LB says different), 10583/11496 0.20, 1919/5498 and 3279/12897 no lock. No separate alignment probe is needed.

TODO-332: Reconcile TUIT recording metadata against our entries — venue, lineage, setlist, source type, dates
Priority: Medium
Status: Done
Added: 2026-09-03
Closed: 2026-12-28
Description: TUIT (tangledupintorrents.org) metadata is structured where ours is free text, and 4,004 of 4,017 scraped tuit_recordings rows map to an LB entry (13 unmapped; covers 24% of 16,703 entries). A 2026-09-03 comparison of the two sets found: DATES — 3,974/3,977 full dates agree (99.9%); 3 real conflicts to adjudicate (LB-12610 4/17/17 vs 2015-10-30, LB-13920 10/9/93 vs 1993-09-19, LB-13944 6/3/78 vs 1978-06-01); TUIT also resolves 18 of our 27 'xx' partial dates. VENUE — TUIT has a structured venue for 100% of rows while our entries.location is free text that contains the venue name in only 1,238/4,004; this is the largest single gain and pairs with the existing olof_events.venue rule (use venue, not location strings, for show identity). LINEAGE — TUIT 3,268 vs our source_chain 2,258; 1,023 rows have lineage only on TUIT. SETLIST — TUIT 3,786 vs ours 3,302; 652 TUIT-only. SOURCE TYPE — 3,628/3,724 agree (97%), 280 rows TUIT fills where we have none, 96 conflicts that are mostly AUD<->SBD flips plus TUIT classes our vocabulary lacks (Matrix, Radio). TAPER — already covered by the taper curation workflow (backend/taper_curation.py, TODO-213/312); note only that our taper_name is polluted with non-taper words ('bootleg', 'master', 'digital master') where TUIT holds a real handle ('Crystal Cat', 'RL'), which depresses the apparent 1,537/1,861 (83%) agreement and is worth a cleanup pass. Work: decide per field whether TUIT is authoritative, additive-only, or advisory; add provenance so an imported value is attributable and reversible (entries.metadata_source already exists); build a reconciliation surface that lists conflicts for human adjudication rather than overwriting silently; and reuse the taper curation console pattern instead of inventing a second review UI. Do NOT bulk-overwrite entries from TUIT without that review step.
Fills, source types, taper names and venue differences all settled; junk fills removed 2026-12-28 (BUG-419).

TODO-335: Build a source-tape rarity census — 79% of Dylan's circulating tapes exist as exactly one copy
Priority: Medium
Status: Done
Added: 2026-09-03
Closed: 2026-12-28
Description: The clustering result has never been read as a preservation dataset, only as a matcher-accuracy dataset. Over the latest run per date on 2026-09-03 (3,062 dates, 12,034 sources) the pipeline resolves 9,131 distinct source tapes, an overall redundancy of 1.32 copies per tape — but the distribution is what matters, not the mean: 7,198 of the 9,131 families (79%) have exactly one member, then 1,349 at two, 356 at three, 137 at four, and a thin tail out to 10. Note that 7,198 is a LOWER bound on the true singleton count, because the known over-merge bugs (TODO-319, TODO-325) can only move tapes out of the singleton bucket and into larger families, never the reverse — so the finding is robust to those bugs even though the largest families are not (1999-10-26, 1997-12-18, 2002-04-28 and 2011-10-21 top the size table at 9-10 members and all four are named in TODO-319 as suspected over-merges, so treat the head of that distribution as unreliable until 319 lands). Redundancy also varies sharply by era, which is a real circulation signal rather than an artifact: sources per tape peaks at 1.86 in 1974 and 1.60-1.82 across 1995-97, sits near 1.15-1.30 through the late 80s and 2000s, and falls to 1.05-1.17 for 2017 onward, i.e. a modern show is captured once and shared once, where a 90s show circulated through several transfer generations. There are also 290 dates on which every recording present collapses to a single tape, meaning the date has redundancy in the collection but no independent second capture at all. Work: (1) materialise this as a per-date and per-family rarity metric in the app rather than a one-off query, since it is the natural input to the preservation spec in instructions/ (FABLE_PLATFORM_ROADMAP.md section 5, spec written and not started) — a singleton family with one lossy-format member on one disk is the highest-risk object in the archive and nothing currently names it; (2) cross the singleton set against dominant_ext and the integrity/mirror state to rank actual loss risk, not just copy count; (3) expose rarity on the show and family surfaces so a user can see that the tape they are looking at is the only one that exists. Do not present the redundancy figure to users until TODO-319 lands — over-merge deflates the family count and therefore inflates the redundancy ratio. UPDATE 2026-10-14 — part (2) measured against the synced app families (9,127 families, 7,194 singletons): every singleton has exactly ONE folder in my_collection (7,186) and 8 have none, so copy count adds no signal — the collection holds one copy of everything. Format: 4,162 FLAC, 792 SHN, 13 WAV, only 3 lossy (MP3: LB-01232, LB-11609, LB-13902), 2,224 unknown (6,042 observation sources predate dominant_ext capture). Integrity: collection_integrity_status is EMPTY (19 file scans ever), so the loss-risk ranking the TODO asks for is blocked on running the collection integrity scan, not on analysis. Parts (1)/(3) still wait on TODO-319.
Part 2 settled 2026-12-28 without the folder scan: the MEDIA8 move recorded every file's MD5 on 2026-12-26 and tools/audit_media8.py compares them with LB's. 7,613 tapes are the only copy, 7,604 are in the collection, and 12 of those have an open audio problem: LB-599, 710 (1 damaged track each), 1746 (1 track absent), 4812 (2 absent), 8164 (another recording), 1121, 15712 (xref version), 11815, 12228, 12560, 13288, 14098 (right audio, other file). All 12 are in wanted_audio.csv and followed under TODO-384. Parts 1 and 3 shipped 2026-10-20.

TODO-380: Act on setlist-atlas archive leads
Priority: Medium
Status: Done
Added: 2026-12-14
Closed: 2026-12-28
Description: Checked 2026-12-28. (1) LB-12679 (4/23/94) and LB-12816 (10/15/95): the DATES are right and the location and setlist are wrong, the opposite of the setlist crunch's lead. LB-12679 shares 15 of 16 track fingerprints with LB-8454 (Milwaukee) and matches it over 100% of the show, and not LB-9160 (Rochester); LB-12816 matches LB-7137 (Thibodaux) over 99%, and not LB-12815 (Austin). Corrections of location and setlist recorded in the live database. (2) The 'mm' alias is fixed (BUG-414) and the live credits are recomputed (5,711 -> 7,165). (3) bobserve setlists reach 2026-12-08: done. (4) Olof does have those tracklists; our parser dropped them (BUG-418). Only Austin 5/12/76 is really short: Olof lists 2 songs and says no recording circulates, while LB-15924 and LB-15926 hold most of the show. Reparsed in the live database 2026-12-28: 11 shows, 96 songs.
All four leads settled; the missing songs were a parser bug (BUG-418), reparsed live 2026-12-28.

TODO-387: Refresh stored SHN measurements made before BUG-412
Priority: High
Status: Done
Added: 2026-12-28
Closed: 2026-12-28
Description: BUG-412 (fixed 2026-12-28) took the ranker's native-rate metrics (hf_ceiling_hz, a scoring predictor, air_ratio_db, minidisc/cassette/tv-band flags) of 2,399 SHN recordings from the wrong part of each track. Re-measure only those with tools/refresh_shn_metrics.py, apply to scan 18, rerank, show the grade changes. CORRECTED the same day: TapeMatch embeddings and pair scores are NOT affected. They come from nmfp_embed.py, which has always decoded whole tracks; the affected embed_extract.py is only the synthetic test path.
2026-12-28: 2,435 SHN recordings read, 2,415 updated in the live database (backup losslessbob_preShnApply_*), scan 18 reranked: 1,289 scores and 282 grades change, mostly up by one step. 10 vetoes flip: LB-134, 169, 397, 878, 910, 931, 1012, 1308, 1412 now 'lossy source suspected', LB-591 no longer; LB's own notes report the same cutoff for all but 1308. 126 recordings ranked for the first time. 20 recordings not updated: 13 whose file count differs from the scan, 7 whose track lengths differ. Best pick changes on 18 shows (43 more are stale for other reasons); show_picks recomputed the same day.

TODO-318: tapematch — validate and enable the channel-polarity rescue path
Priority: Medium
Status: Done
Added: 2026-08-21
Closed: 2026-12-28
Description: The 2026-08-21 50-run batch produced a clean validation set for this. Five 1984-tour shows (Boston 1984-05-31, Hamburg 1984-06-02, Basel 1984-06-21, Rome, Miami 1984-07-05) each carry taper commentary claiming the same clapping/talking wavs with channels swapped and/or phase-inverted, and every one reads near-zero mid-mid correlation and got split into distinct families. That is precisely the failure mode match.polarity_aware_corr / match.polarity_rescue were built for under TODO-184 (shipped 2026-06-24, wiring in cli.py:473-490). The capability is NOT missing — config.yaml polarity.enabled is false, held back deliberately because enabling it decodes stereo in Pass 1 (peak RAM ~461 MB mono -> ~1.2 GB stereo) and the matcher threshold is calibrated on mid-mid. The config comment asks for validation on real multi-source dates plus confirmation of no spurious merges before turning it on; these five dates supply that. Work: re-run the five with polarity.enabled=true, check whether the mid-side / side-mid pairings lift them above threshold in the direction the taper commentary predicts, then run the frozen regression set to confirm no new spurious merges, and only then decide whether to flip the default. If it validates, the analysis.md needs-review verdicts on those five dates should be revisited. Corroborated 2026-08-21 (fifth batch): more taper-documented channel-swap/phase-inverted pairs reading near-zero correlation and splitting into distinct families — 1995-06-15 (two independent taper notes describing clapping-match pairs with channels swapped and wavs inverted), 2009-04-02 (LB-07339/LB-07342), 1997-08-23 (LB-12886), 1984-06-09 (LB-01809/LB-09260), and under-merges on 1978-12-10 and 1984-06-04 where correlation was defeated by pitch-correction or heavy remaster processing. The validation set this task needs is now considerably larger than the original five 1984 dates.
Won't enable; polarity is not the cause. Checked 2026-12-28 with tools/tapematch/drift_probe.py, which searches speed and L+R / L-R mixes directly: of 13 pairs from these dates that LB calls the same recording, 10 match clearly and all 10 do so in plain mono, with a different or drifting speed; 1 is unclear, 2 do not match. Swapping channels does not change L+R and full inversion is already ignored, so those notes never explained the misses. The planned re-run with polarity.enabled was stopped after 1984-06-21 (0 rescued, 0 new merges; the second date hit the 30-minute limit): its rescue reuses the rejected speed estimate. Real fix: TODO-388. polarity.enabled stays false.

TODO-264: DYLAN2 disk health + re-source 2 corrupt files found in BUG-120 forensics
Priority: High
Status: Done
Added: 2026-07-22
Closed: 2026-12-28
Description: BUG-120 forensics (2026-07-22) found two non-FLAC corrupt files sharing an identical 420KB high-entropy prefix despite mtimes 9 years apart — evidence of cross-linked clusters / filesystem damage on the DYLAN2 disk, not per-file corruption. Actions for tj: (1) fsck/chkdsk /mnt/DYLAN2 and assess disk health (SMART); (2) re-source '/mnt/DYLAN2/Concerts/1978/1978-06-20 London, England (LB-06548)/09 Don't Think Twice.flac' (expected md5 21116b8f97590bb15f8da8dbdcbbca23) and 'd18 2 - bd65-cutting-edge - More and More (Mono, Live).flac' in the Cutting Edge [24-96] LB 12181 folder (expected md5 per bd65-Cutting-Edge.md5); (3) optional: regenerate LB-12181's md5 entry for 'd18 7 - Young but Daily Growing' — audio is bit-perfect (PCM fingerprint matches ffp), only the container/tags were rewritten during the 2021 disc-18 recopy.
Done. The filesystem was consistent (full check 2026-12-13) and the collection has left DYLAN2. Both files were replaced: LB-6548 09 on 2026-12-24 (LB MD5) and LB-12181 d18 2, plus d18 7, on 2026-12-26 (the folder's own MD5 and FFP). Re-read 2026-12-28: all three files decode clean and the two LB-12181 files match their folder's checksum lists.

TODO-355: Refile 1,293 public LBs out of PRIVATE LB + 848 misfiled collection folders
Priority: Medium
Status: Done
Added: 2026-09-27
Closed: 2026-12-28
Description: Live check 2026-09-27 (lb_nc Collection.load, private-area rule: a private LB anywhere under a "PRIVATE LB" folder is canonical): 16,635 rows — 14,489 canonical, 1,293 public LBs still under /mnt/DYLAN2/PRIVATE LB (went public since filing), 848 misfiled, 5 blocked (no date). Most of the 848 sit on /mnt/DYLAN1 or /mnt/DYLAN2 outside the Concerts/ mount roots. Work them in tools/lb-nc: F8 lists both kinds, f cycles to public-only, + tags, F7 files each to Concerts/<year> (the space check says whether a batch crosses drives). Check first whether the paths still exist (src_missing means a stale DB path, not a misfiled folder). 2026-09-27 read-only live run: only 7 records are gone; the 1,292 public-in-private all have public LB pages (lb_status tracks has_webpage) — 418 have a recorded private→public flip, 873 predate the May status history. BLOCKER: DYLAN1 has 6 GB free and the current routes need ~670 GB more on it (DYLAN3 needs 309 GB, has 176 GB). Run lb-nc w first: it suggests DYLAN2 1958–1987 / DYLAN1 1988–2023 / DYLAN3 2024–2026 (10 routes change, 1.4T moved, ≥2% free each) with a refile order that fits. Total slack is only 781 GB (3.5%) — a new drive is due.
Done by the MEDIA8 move (TODO-378), which files by LB status. Checked 2026-12-28: no public LB is left in a private folder (15,800 of 15,800 in LB-Public/<right year>); LB-Private holds 894 private and 3 'missing' LBs.

TODO-317: File the 1,976 unrouted my_collection folders into the routed tree
Priority: Medium
Status: Done
Added: 2026-08-20
Closed: 2026-12-28
Description: my_collection rows whose disk_path sits outside the collection_mounts x collection_routes roots. Work package: instructions/UNROUTED_COLLECTION_BACKLOG.md (scope, phases, decisions signed off by tj 2026-08-17). 1,976 in-scope folders, ~1.36 TB: PRIVATE LB / Private Clean Ups at status=ok (1,205, formerly private and now public, drop the -NFT suffix), /mnt/DYLAN1 LB HOPPER (753), /mnt/DYLAN2 LB HOPPER (4), LK Collections (9, in scope but excluded from filing per Phase 5), Double LBs (5). 1,968 resolve cleanly, 8 blocked on no_date. Zero destination collisions against the filed tree. Out of scope: the 1,171 deliberately-private status=private rows and 4 status=missing. Audit/dry-run scripts tools/_route_audit.py and tools/_route_dryrun.py are throwaway - delete them when this closes.
Done by the MEDIA8 move (TODO-378). Checked 2026-12-28: all 15,800 public rows sit in /mnt/MEDIA8/LB-Public/<year> with the year matching the LB date (0 mismatches); the other 897 are in LB-Private.

TODO-378: Move the LB collection to one new drive (tools/lb_migrate.py)
Priority: High
Status: Done
Added: 2026-12-13
Closed: 2026-12-28
Description: Scope: only folders in my_collection plus their TUIT/WTRF seed overlays and torrents, not whole drives; at the end every collection row points at the new drive. Destination /mnt/MEDIA8 (ext4). Plan run 2026-12-13: 16,626 collection folders + 8,724 overlays, 10.35 TiB with duplicates linked (11.63 TiB without), 14.14 TiB free; 12,340 torrents, 0 content missing; 1,229 stale overlay records do not block. Plan, copy, verify and check (damaged audio) steps are written (tools/lb_migrate.py + lb_migrate_copy.py), tested on synthetic trees and on one real LB: trial 2026-12-14 with copy --apply --lb 12171 (collection folder + TUIT overlay on DYLAN1 + WTRF overlay on DYLAN2, 70 files, 567 MB instead of 1.7 GB) copied, verified, audio checked and compared byte for byte with the originals, all good; it stays on MEDIA8 and the full copy keeps it. The full copy has not been run. switch / confirm / rollback written 2026-12-14 (tools/lb_migrate_switch.py): qBittorrent must be closed, save paths are edited in its torrents.db (12,530 torrents on the old drives, all complete, 12,524 fully locked), app paths, year routes and file inventory move to a new mount row, both DBs backed up, every change journaled in switch.db; tested on synthetic data, dry run on LB-12171 READY, never applied to the real databases. Accepted warnings (tj, DYLAN2 stays in use): the Youngstown 1992-11-02 overlay is copied although it shares files with No LB, and torrent 02133cc4 (LK Collections/1995, 98 GB) keeps seeding from DYLAN2 while LB-4469 is copied. DYLAN2 health check done 2026-12-13 (filesystem fine), DYLAN2 is copied first. Next: tj closes qBittorrent and the app and runs switch --apply --lb 12171, then confirm, as the trial; then the full copy, verify, check, switch, confirm. Afterwards point SEARCH_ROOTS in tools/tapematch/tapematch_session.py (fallback scan only) at the new drive. DUPLICATES (decided 2026-12-13): remove them during the move, not by running overlay_rehome.py first. Measured that day: 1.43 TB sits only in the seed folders (TUIT 673 GB, WTRF 295 GB, shared by both 458 GB); ~1.21 TB of it belongs to LBs on another drive, ~214 GB to LBs on the same drive. The plan step now reports the size with and without duplicates and writes relink.csv (overlay file -> collection file, matched by name + size, files >= 1 MiB). The copy writes each distinct file once (hashed while read), links its other names, and links an overlay duplicate only when its bytes hash the same as the collection copy. Overlays of unfinished torrents always keep their own copies, and re-check torrent progress at copy time; every torrent must be locked (make_resume_safe) after the repoint and before it starts. The new drive's filesystem must support hardlinks (not exFAT). Re-homing the DYLAN3 overlays first (dry run 2026-12-13: 224 overlays, ~197 GB, 1 skipped) is only worth it if DYLAN3 needs space before the new drive arrives. Never delete from the old drives. 2026-12-14: phone menu tools/lb_migrate_menu.py --tmux runs, watches and stops every step (jobs detached, logs in data/logs/lb_migrate/); tested end to end on synthetic drives in tmux, not yet used for a real step. 2026-12-14 layout (tj): LB's own status decides: public -> LB-Public/<year>, private -> LB-Private (flat), for every collection folder incl. LB HOPPER; checked on the live DB and all 12,348 moving torrents (read-only). Re-scrape Private LBs in the app before the copy: the 1,020 private statuses date from 2026-10-14. Canonical names (tj, 2026-12-14): done during the move; a multi-LB folder carries only its first LB number, every other number has an lb_alias link or its own folder; 401 folders and 33 torrents affected, checked on the live DBs read-only; hand-written names in tools/lb_migrate_names.csv. The 127 LBs with a new page were set public the same day. Trial on the real data PASSED 2026-12-14 (LB-12171 + LB-16308, the latter renamed): copy, verify, check, qBittorrent closed and started by the tool, switch --apply, confirm; 3 torrents good, all 2,160 pieces hash-checked on MEDIA8, the other 12,702 torrents unchanged (backups pre_lb_switch_20261214_165845_*). Full plan re-run the same day: READY, 10.35 TiB, 12,346 torrents. Then rolled back for real the same day (tj reformats MEDIA8 before the move): app tables identical to the pre-switch backup, all 12,705 torrents back, none with errors; old copy_state.db set aside in data/exports/lb_migrate/before_reformat_20261214. Remaining: tj reformats MEDIA8 (ext4), then plan, full copy, verify, check, switch, confirm. The old trial copy in MEDIA8/Concerts is a leftover to delete after the full copy.
Done. The switch to /mnt/MEDIA8 was applied and confirmed 2026-12-26 (12,854 torrents, 307,523 app rows). Checked 2026-12-28: all 16,697 my_collection rows are on MEDIA8, 0 folders missing, no current file marked damaged. Last step done the same day: SEARCH_ROOTS in tools/tapematch/tapematch_session.py points at MEDIA8/LB-Public and LB-Private. The DYLAN drives stay as they are (non-LB audio).

TODO-382: Check why qBittorrent's HTTP tracker announces hang
Priority: Medium
Status: Done
Added: 2026-12-23
Closed: 2026-12-28
Description: 2026-12-23, about an hour or more after a start with some 13,000 torrents: http://tracker.opentrackr.org:1337 stayed 'not contacted' on all five lb-damaged-fix torrents, a forced announce did nothing, and the tracker answered a direct scrape at once. LB-16047 had only the HTTP address and found its seeder within seconds once it was swapped for the UDP one. Torrents with only HTTP trackers may therefore be neither seeding nor downloading. Check first whether the queue drains by itself (max_concurrent_http_announces is 50) and how many torrents are affected.
Resolved itself, checked 2026-12-28 through the qBittorrent API (read-only): 14,538 torrents, random sample of 300, no tracker entry left on 'not contacted'; all 61 sampled http://tracker.opentrackr.org entries are 'working', and so are the 145 TUIT ones. The queue just needed time after a start. Entries that do fail (bt4g, arenabg, pow7) are dead public trackers.

TODO-386: Code review 2026-11-15: what is left
Priority: Medium
Status: Done
Added: 2026-12-28
Closed: 2026-12-28
Description: instructions/CODE_REVIEW_2026-11-15.md. S1-S7 findings were handled by 89112c65d (re-check S7 and the smaller notes); D1-D5, T1-T4, T6 and P1 fixed 2026-12-28. Left: T5 (db reset, master import and the modules that commit on their own connection; the three purge routes are done), P2-P5, the smaller notes. T7 done 2026-12-28 (real restart).
All findings of instructions/CODE_REVIEW_2026-11-15.md handled by 2026-12-28. T5: run_write() sends every app write through the queue, incl. db reset and master import; set_meta honours db_path. Left on their own connection on purpose: the olof/bobserve fetchers and parsers (BUG-246), venue_gazetteer and the audit tools (separate processes), init_db, and observations.db; both sides wait up to 30 s for a lock. Not done: raising on a db_path mismatch, since run_write() now writes to the right database instead.

TODO-385: Clear the 365,122 repeated 'missing' integrity events
Priority: Low
Status: Done
Added: 2026-12-28
Closed: 2026-12-28
Description: The collection poller logged every folder again after each restart with a drive offline (code review T4, fixed 2026-12-28). integrity_events holds 365,122 open 'missing' rows, the newest from 2026-12-06, nearly all for old DYLAN paths. Deleting them is a live DB write: needs tj's OK and a backup first. The 1,443 file_missing and 82 file_rebaselined rows stay.
Deleted 365,122 open 'missing' rows on 2026-12-28 with tj's OK; backup data/backups/pre_event_cleanup_20261228_093904.db, quick_check ok on both.

TODO-343: Validate the TUIT uploader end-to-end — one manual upload, then one --apply run
Priority: High
Status: Done
Added: 2026-09-11
Closed: 2026-12-27
Description: The uploader now posts through TUIT's own app API (/api/v1/upload, read from app v0.5.83) and was dry-run on LB-10812, LB-15497 and LB-3 on 2026-12-27; nothing has been POSTed yet. NEXT: one --apply on a recording not on the tracker. LB-10812 is ready and has an open request (/requests/23, which calls it a soundboard; entries and TUIT's lookup both say audience). LB-15497 (/requests/25) needs --set audio_quality=. The first real upload answers: what the server's validator rejects, whether the served .torrent keeps our infohash, and whether the `fingerprints` format (name:hash lines, inferred) is right.
First real upload 2026-12-27: LB-10812 is /recordings/8074, accepted on the first try with every field, clip and spectrogram stored. TUIT marks it LB verified, the served .torrent keeps our infohash, and it seeds from the collection folder. Not needed: a manual upload to compare with. The server's rejection rules stay unseen until something is refused.

TODO-379: Re-parse the cached LB pages so older descriptions get their linked LB numbers back
Priority: Medium
Status: Done
Added: 2026-12-14
Closed: 2026-12-27
Description: BUG-401 fixed the scraper, but about half of the stored descriptions (733 of 1,500 sampled) still lack numbers such as 'same recording as LB-1706'. The pages in data/site/detail hold the links. Update the description only: a full re-scrape would also replace taper_name with today's parser output (about 5,000 rows differ).
tools/relink_descriptions.py --apply: 8,474 descriptions got their linked LB numbers back, no other column changed. 79 were left alone because their stored text is not what either old parser produced.

TODO-381: Re-source LB-15943 Disc Two Track 12, the last damaged LB track on MEDIA8
Priority: High
Status: Done
Added: 2026-12-21
Closed: 2026-12-26
Description: 114 tracks in 37 shows repaired (5 on 2026-12-26 from a Dropbox folder tj was sent: LB-9905, private LB-11805 and LB-5839, LB-12181 d18 2 and d18 7; 68 on 2026-12-21; 25 on 2026-12-25: LB-14993, 5852, 14924, 4965 reseeded by strophob on WTRF, private LB-14706 from PRIVATE LB on DYLAN2, private LB-16006 rebuilt from the LB-16278 track with FLAC 1.3.2 -8; 3 on 2026-12-24: LB-3884 and 6548 reseeded by strophob, LB-8432 from pdonovan, all on WTRF; 13 on 2026-12-23: LB-16047, 16053, 6625, 9845, 5709 reseeded by strophob on WTRF, LB-10415 from a file pdonovan shared on WTRF, LB-15561, 3915, 11145, 10866 by cutting leftover bytes off the end of a complete track); 1 track left: LB-15943 Disc Two Track 12, rebuilt byte for byte on 2026-12-26 from LB-1018 (LB MD5 and FFP; in the collection since 2026-12-26, the broken file kept beside it as "...12-fixed-original broken.flac"; the circulating torrent of WTRF topic 43431 was made from the broken file) (LB MD5 6f193e8ae8d70791636d4ebbc98ed4ee; the copies in the Dropbox and WeTransfer sets of 2026-12-26 are the same broken file, MD5 604af9eeacba3ef736d7a58827ec0251) (data/exports/lb_migrate/damaged_shows.html, notes per show). LB-15307 was never damaged: ffmpeg decodes both sides to LB's fingerprints, only flac 1.5.0 rejects the old 24-bit encoding (a new audio check will flag it again). Local repair tried 2026-12-23: 1,392 files of the same dates on DYLAN1-3 hold no sample-identical good copy (one snippet per track compared); the broken frames of LB-9905 and 15943 are not simple bit errors. Only LB-15943 d2t12 can nearly be rebuilt: it is the left channel of LB-1018 d2t12 (same samples), but the edit inside the 0.09 s hole and the last 28 samples are unknown, so LB's fingerprint is not reached. The rest have no good copy on the drives, TUIT or WTRF; a request is open at http://www.watchingtheriverflow.org/index.php?topic=63181.0 (updated 2026-12-25 to the 2 shows left; not LB-12181, an official release: use a store copy and check it against the .md5/.ffp in its folder; d18 2 lost its first 1.8 MB, d18 7 breaks 3.5 s before the end). A track that decodes every sample and only then loses sync is whole: cut the tail and compare with LB (none of the tracks left is like that). Backblaze is a dead end for all shows (tj, 2026-12-22: the 9 shows restored came back with the same bad files; don't re-propose). LB-6641, LB-5455 and LB-5989 are still listed but LB's own tracks are good (extras only; LB-5989 is disc 5 only, the damaged files are Jefferson Starship tracks on disc 4 of the full set, xref-02143). strophob's copies of LB-15943 and LB-9905 have the same bad tracks. A good copy must match LB's MD5 and FFP (tj, 2026-12-24); one earlier repair matches the FFP only: LB-15007 track 10 (the file with LB's MD5 does not decode). LB-10866 d2t03 is complete (tj, 2026-12-26): ours is the uploader's original (MD5 in the folder's 2013 md5sum.md5, LB's FFP); LB's MD5 belongs to Jeff's altered copy, which could not be found on DYLAN1-3 or recreated; explained in "LB-10866 d2t03 note.txt" in the folder. After more fixes: lb_migrate.py copy, verify, check.
2026-12-26: all damaged tracks LB lists are repaired (115 tracks in 38 shows); the last, LB-15943 Disc Two Track 12, was rebuilt from LB-1018 with LB's MD5 and FFP. The leftovers were dealt with the same day; lbmove's check reports 0 damaged. LB-5989 d4 (xref-02143 only, 2 tracks broken) was moved to /mnt/DATA0/tmp/lb_removed_extras. The WTRF request (topic 63181) is marked complete.

TODO-377: Locate 28 collection folders missing at their recorded paths; update my_collection.disk_path
Priority: Medium
Status: Done
Added: 2026-12-07
Closed: 2026-12-13
Description: A collection size walk on 2026-12-07 found 28 my_collection rows whose disk_path is not a directory (probably moved/refiled since recorded). Action: locate each folder on DYLAN1/2/3 and update my_collection.disk_path (live DB write: backup first). Clustered cases: 7 nested under the 1988-06-09 Sacramento (LB-00546) folder, 5 under 'Double LBs', 3 under 'PRIVATE LB/*NOTORRENT', 2 in the LB HOPPER Crystal Cat box, 3 in DYLAN3 multi-LB folders.

Missing (LB | recorded disk_path):
- LB-209 | /mnt/DYLAN1/Concerts/1988/1988-06-09 Sacramento, CA (LB-00546)/1988-09-10 Stanhope, NJ (LB-00209)
- LB-238 | /mnt/DYLAN1/Concerts/1988/1988-06-09 Sacramento, CA (LB-00546)/1988-09-24 Gainesville (LB-00238)
- LB-267 | /mnt/DYLAN1/Concerts/1988/1988-06-09 Sacramento, CA (LB-00546)/1988-09-23 Miami (LB-00267)
- LB-293 | /mnt/DYLAN1/Concerts/1988/1988-06-09 Sacramento, CA (LB-00546)/1988-09-19 Charlottesville (LB-00293)
- LB-309 | /mnt/DYLAN1/Double LBs/1980-05-20 columbus.shnf (mix of 2 tapes) LB-309 and LB-3230 (Track 208)
- LB-598 | /mnt/DYLAN1/Concerts/1987/1987-09-30 Olympiahalle, Munich, West Germany (LB-00792)/bd1987-10-05 LB-598_Locarno-CB
- LB-941 | /mnt/DYLAN1/Double LBs/2001-03-09-14 Nippon Twice II LB-00941-&-LB-03836-v
- LB-1214 | /mnt/DYLAN1/Double LBs/2003-07-27-Wissen Costa Mesa LB-1214-LB-1410-v
- LB-1410 | /mnt/DYLAN1/Double LBs/2003-07-27-Wissen Costa Mesa LB-1214-LB-1410-v
- LB-4650 | /mnt/DYLAN2/Concerts/1985/1985-06-17 Chicago?, "Rockline Phone-In" (LB-04650)
- LB-5329 | /mnt/DYLAN2/PRIVATE LB/1988 NOTORRENT/Mansfield 2-7-1988 -JF LB 5329 NO TORRENT
- LB-5647 | /mnt/DYLAN2/PRIVATE LB/1988 NOTORRENT/Portland 3-7-1988-JF LB 5647 NO TORRENT
- LB-6972 | /mnt/DYLAN2/Concerts/1986/1986-06-06 INGLEWOOD,CA:FORUM, AMNESTY INTERNATIONAL CONSPIRACY OF HOPE (LB-06972)
- LB-7323 | /mnt/DYLAN2/Concerts/1985/1985-09-21 "Farm Aid" Champaign, Illinois (LB-07323)
- LB-8547 | /mnt/DYLAN1/Double LBs/1980-11-22 San Francisco LB-8547
- LB-9575 | /mnt/DYLAN2/Concerts/1986/1986-07-29 Portland, OR, Venue: Civic Auditorium (LB-09575)
- LB-10994 | /mnt/DYLAN2/PRIVATE LB/1991 NOTORRENT/Nashua-6-7-1991-BW-CD No Torrent LB 10994
- LB-12662 | /mnt/DYLAN2/Concerts/2017/2017-04-26 Hannover, Germany* (LB-12662)
- LB-12680 | /mnt/DYLAN1/Concerts/1994/1994-05-20 The Great Music Experience", Todaiji Temple, Nara (LB-12680)
- LB-14081 | /mnt/DYLAN2/Concerts/2019/2019-04-05 Germany, Town: Magdeburg (LB-14081)
- LB-15006 | /mnt/DYLAN1/Concerts/1988/1988-06-09 Sacramento, CA (LB-00546)/1988-10-14 Upper Darby, PA (LB-15006)
- LB-15011 | /mnt/DYLAN1/Concerts/1988/1988-06-09 Sacramento, CA (LB-00546)/1988-10-13 Upper Darby, PA (LB-15011)
- LB-15031 | /mnt/DYLAN1/Concerts/1988/1988-06-09 Sacramento, CA (LB-00546)/1988-08-23 Calgary, AB (LB-15031)
- LB-15671 | /mnt/DYLAN1/LB HOPPER/Bob Dylan, USA Box Volume 2, 2022 (Bootleg CD, Crystal Cat, CC 1139-1144)-LB-15670-15671-15672/Set 2 - 2022-05-31 Portland-LB-15671
- LB-15672 | /mnt/DYLAN1/LB HOPPER/Bob Dylan, USA Box Volume 2, 2022 (Bootleg CD, Crystal Cat, CC 1139-1144)-LB-15670-15671-15672/Set 3 - 2022-06-11 Oakland-LB-15672
- LB-16405 | /mnt/DYLAN3/Concerts/2025/2025-05-13 Phoenix, AZ (LB-16404+LB-16405+LB-16406)
- LB-16406 | /mnt/DYLAN3/Concerts/2025/2025-05-13 Phoenix, AZ (LB-16404+LB-16405+LB-16406)
- LB-16662 | /mnt/DYLAN3/Concerts/2021/2021-xx-xx gotta serve somebody ionic (LB-16635+LB-16662)
All 28 rows resolve again; 16,646 collection rows, 0 missing. 21 folders had been moved: disk_path/folder_name corrected, no files touched (LB-1410 matched by folder name only, no checksums on file; eight SHN sets matched by checksum list, not audio). 7 had been displaced into chkdsk found.* folders because of characters Windows does not allow: copied back under safe names and hash-verified (LB-4650, 6972, 7323, 9575, 12662, 14081 on DYLAN2; LB-12680 on DYLAN1). Also restored track 16 of LB-16004. found.* originals left in place. Backup data/backups/pre_fix_missing28_20261213_133123.db; log data/logs/fix_missing28.log; rename_history rows carry the TODO-377 note.

TODO-374: Show Dossier T3 anchors still null: D-06 venue enrichment (venue.district), D-12 catalog freshness
Priority: Low
Status: Done
Added: 2026-10-25
Closed: 2026-10-26
Description: Follow-up from TODO-342. D-06 (plan ~line 555) and D-12 (~line 636) ship as null stubs (venue.district omits; source[].added / show.newest_source_date suppress). D-12 is blocked until the LB site exposes a date-added (audit F9: lb_master.first_seen_at is install-relative).
2026-10-26 (tj): won't-do for now. No data source for venue district or LB date-added; reopen if the LB site exposes dates or a venue source appears.

TODO-319: tapematch — investigate chain-clustering over-merges surfaced by the 2026-08-21 batch
Priority: Medium
Status: Done
Added: 2026-08-21
Closed: 2026-10-26
Description: Recurring pattern across the 2026-08-21 50-run batch: a recording gets chained into a family with no confirmed pairwise correlation to any member, against the taper commentary. Instances flagged: 2010-03-23 Tokyo (all 6 recordings merged into one family, zero confirmed pairwise evidence, contradicted by every taper account), 2010-03-24 (LB-15001 plus three others chained in unsupported), 2004-03-05 (LB-01632), 2009-10-10 (LB-08098), 1997-12-10 (over-merged single family against taper accounts), 2007-04-04 (Family 1 contradicts LB-06130's own 'distinct from all four' commentary), 2024-04-06 (LB-16228 merged into the nightlymoth family unsupported). Question to answer: is single-linkage/transitive clustering promoting weak or one-sided links into full family membership, and should family formation require a minimum confirmed-pair density rather than connectivity alone? Note the overlap with TODO-318 — some of these may be genuine same-source pairs that the disabled polarity rescue would have scored correctly, so run that validation first and re-check which of these survive as real over-merges. Per-date analysis.md files carry the specifics. Corroborated 2026-08-21 (fifth batch), same shape on further dates: 2007-04-08 is the new worst case (all 7 recordings collapsed into one family against four explicit taper contradictions), plus 2003-10-17 (Family 1, 7-way DISAGREES), 1997-12-08, 1997-12-18, 2009-07-05, 2012-07-03, 2011-06-26 (LB-12255), 2003-04-19 and 2004-11-13 (near-noise merges contradicted by taper A/B comparisons). The pattern is now seen across five batches and is not date-specific. Corroborated again 2026-09-02 (26-run tail batch, every dir triaged `clear`/0 rules): 14 of 26 came back needs-review, 56% against a 32% all-time base rate (996/3100), and the excess is almost entirely this mechanism. Worst case 2010-03-28 Tokyo — all 8 recordings in one family at mean intra-corr 0.058, only 3 pairs carrying secondary hiss evidence and 28 pairs listed `chain-unverified`, against distinct rigs (ECM-MS907>R-09 vs COS-11>R-1) and noise floors spanning -72 to -89 dB. Same shape on 2004-03-01, 2004-06-08, 2008-06-11 (1 family for 6 recordings, ~5 real), 2002-04-28 (1 for 9, ~4 real), 2011-10-21 (1 for 9, against LB-09691's explicit 'different recording' note), 2010-03-29, 2000-09-20, 2002-10-11 and 2001-10-12. Note the skew: this tail batch is all large dates (6-11 entries), and more sources means more chances for one weak link to chain a whole date together — so a fix should be validated against high-entry-count dates specifically, not just the batch average.
2026-10-26 (tj): family_guard enabled in config.yaml; replay_writeback --apply wrote 14 dates (86 pair verdicts, families 35 -> 53), synced to the app DB. 53 fidelity_mismatch + 608 signal-key dates only pick it up on an audio re-run (TODO-324/333 queue). Unblocks TODO-334.

TODO-372: Feed D-01 per-source completeness into concert_ranker/picks.py
Priority: Medium
Status: Done
Added: 2026-10-25
Closed: 2026-10-26
Description: Follow-up from TODO-342. The dossier's verdict pick already skips fragment / G2-failing sources (dossier_fields.completeness + fits_show, C27), but show_picks (concert_ranker/picks.py) still ranks them, so Library/other consumers can rank-1 a fragment. Plan § 'Verdict pick' (~line 705) names this follow-up. Measure rank-1 changes on a .debug DB copy first (compute_show_picks with db_path) before any live write.
show_picks now ranks G2 no-match sources (fits_show false) last, ahead of veto/fragment keys, with a no_match evidence row; no-match sources don't count as a master or as the longer alternative that keeps a fragment demoted. Measured on a .debug copy: 11 of 3,969 rank-1 picks change, all split-day/guest-set pools where the old #1 is the other event's recording (.debug/todo372_rank1_diff.md). Takes effect on the next show_picks recompute.

TODO-371: Show Dossier: G1 fallback for the 64 dates with no Olof event — reduced dossier from setlist.fm/bobdylan.com identity (plan row C28a)
Priority: Medium
Status: Done
Added: 2026-10-25
Closed: 2026-10-25
Description: Follow-up from TODO-342. The 2026-10-25 sweep refuses 64 dates on G1 (was 115 at C28). Plan § 'G1 fallback' (archive/specs/SHOW_DOSSIER_REDESIGN_PLAN.md ~line 834) specifies a 4-step rule and a reduced dossier. Step 0: measure the split with a throwaway tools/_c28a_split.py; build only if step 1 rescues a meaningful share of the concert dates. Needs tj sign-off on the reduced dossier and the step-3 placeholder rule before any build.
Built 2026-10-25 per tj (all four steps). First BUG-389: the Olof parser was dropping 13 events (no number line / no bookmark) — recovering them rescued 2001-07-23, 2004-10-18, 2014-11-25, 2019-11-12. Then the fallback: no Olof event + external rows that agree → reduced dossier (identity + setlist from setlist.fm, else bobdylan.com; Olof fields on fallbacks; show.identity_source + G1 notice); disagreeing rows → HTTP 300 chooser (1962-01-13); else refuse 'not a dated concert' (year placeholder / no concert recordings) or 'no Olof event and no external show row'. Sweep 2026-10-25: 4,053 targets, refused 64 → 50 (45 not a dated concert, 1 no external row, 4 pre-existing G1 venue disagreements on 3 dates), 0 errors. Golden re-pinned: 1963-10-26, 1975-12-08 (NYC 135), 2004-10-21 (tour 7 of 29) — on tj's review page.

TODO-338: Cross TUIT's show spine against olof_events — 94 TUIT shows have no olof concert, 216 olof concerts have no TUIT row
Priority: Medium
Status: Done
Added: 2026-09-07
Closed: 2026-10-25
Description: tuit_shows (4,036 rows, 46 tours, 1961-2026) and tuit_venues (2,452 venues) landed 2026-09-07 from /tour and /venue. The two corpora now disagree in three measurable ways and nothing reconciles them. (1) DATES: 94 TUIT show rows have no matching olof_events concert row and 216 olof concerts have no TUIT row at all — the olof-only side is mostly pre-1970 and circa-dated entries, but the 94 need reading one by one, because a TUIT show with a circulating tape and no olof event is either an olof gap or a TUIT date error. (2) TOURS: zero name overlap by construction — TUIT names 46 coarse tours (Never Ending Tour 1993, Infidels/Empire, Gospel Tour) while olof names 204 fine-grained legs (1994 US Fall Tour, 1986 True Confessions, part two: US). They are complementary, not conflicting, and a date belongs to exactly one of each, so tuit_shows.tour is usable as the era axis the app has never had while olof_events.tour_name stays the leg axis. Nothing yet joins them. (3) VENUES: 1,526 venue names match after case/punctuation folding, 926 are TUIT-only and 848 olof-only. Spot-checking the 1,314 shared dates where the two disagree, TUIT is usually the MORE specific string (its 'Lisner Auditorium, George Washington University' vs olof's 'Lisner Auditorium', 'Porch 1 of Newport Casino, Freebody Park' vs 'Porch 1 of Newport Casino'), i.e. a superset rather than a contradiction — which makes tuit_venues a candidate normaliser for entries.location free text and a geocoder input, since it carries a clean venue/city/country split with a year span. Work: (1) triage the 94 and the 216 into real gaps vs date/format artifacts; (2) decide the join key for venue identity and whether the dossier's show-identity grouping (currently olof_events.venue) should prefer the longer TUIT string; (3) feed tuit_venues city/country into the geocoder priority chain; (4) expose tuit_shows.circulating in the Library performance lens — TUIT calls 1,507 shows uncirculated while LB holds recordings for 1,269 of those dates, so the flag is a tracker-availability signal, not a scarcity one, and must be labelled as such. Do NOT present TUIT 'gap' as 'no tape exists'. UPDATE 2026-10-14 — part (1) TRIAGED: the 94 had become 56 TUIT shows with no olof concert, and almost all were OLOF PARSER GAPS, not TUIT errors. Fixed BUG-371 (the whole Jan–Mar 1991 tour: anchors spelled DSB<n>) and BUG-372 (misplaced Word bookmarks: Lincoln/Lowell/Irvine 2019, Augsburg/Mainz 2019, Hearnes 2001, Dublin 1993, Ahoy and House of Blues 2011, Beacon 2019-12-03, the 1993-11-16 Supper Club early show and more): +40 concerts, +676 songs. 19 remain: 1960s circa/home-tape dates TUIT pins to a day (1961-02-01 Gleason, 1961-09-01 Gaslight, 1961-10-01 Folklore Center, 1963-01-15 Dobell's, 1963-04-18, 1965-12-04 Berkeley, 1966-05-12 Birmingham); olof files as non-concert (1976-05-10, 1986-02-17/18 Perth); TV/awards (1997-05-21, 2012-01-12); real shows Olof's pages lack or that still don't parse — 2014-11-25 DAR Constitution Hall (DSN36360, header has no number line), 2019-11-12 UMBC (DSN40330, no bookmark at all), 1981-11-16 Atlanta, 1988-08-18 Portland, 1996-04-18 Providence, 2004-10-18 Davis. The olof-only side (now 203 olof concert dates with no TUIT row) is mostly NOT shows: 110 have no setlist.fm or bobdylan.com date either — studios, TV/radio, rehearsal rooms, private homes, guest spots that Olof types as 'concert' (Levy's Studio 1965, PBS-TV 1971, Studio Instrumental Rentals 1975). 33 more are setlist.fm-only, the same shape (WFMT, CBC TV, BBC). About 60 are confirmed by both sources or by bobdylan.com, i.e. real shows TUIT's calendar lacks: e.g. 1971-08-01 Madison Square Garden (Bangladesh), 1974-01-10 Maple Leaf Gardens, 1976-01-25 Houston Astrodome, 1978-09-27 Nassau, 1986-07-17 MSG, 1987-10-14 Wembley. Part (1) is done; (2)–(4) remain.
All four parts done. (1) triage per row in docs/TUIT_OLOF_SPINE.md; (2) per tj 2026-10-25: backend/venue_xref.py builds pairwise venue_xref (2,610 shared-date links covering all 3,986 shared dates + 8 unique geo25 name links; 1 ambiguous and 10 TUIT venues left unlinked), rebuilt after tuit_sync --sync-tours/--sync-venues; Olof stays the dossier header and TUIT's strict-superset string renders as show.venue_detail (golden 1987-10-11 gains 'International Arena, National Exhibition Center'); (3) tuit_venues in the geocoder chain and (4) tuitCirculating Library lens shipped 2026-10-19.

TODO-316: TUIT — decide whether to scrape the forum/wiki/requests surfaces
Priority: Low
Status: Done
Added: 2026-08-19
Closed: 2026-10-25
Description: The tracker also exposes /forum, /wiki, /requests, /collages, /songs, /tour, /venue and /stats, none of which backend/tuit_scraper.py touches. Worth deciding which carry lineage or taper intelligence worth mirroring before writing more parsers.
Scouted 2026-10-25 per tj's 'scout first' call (12 read-only requests, 3 s apart). Nothing worth a parser: /forum 4 threads / 13 posts; /wiki 7 site-help pages (formats, glossary, LB numbers, ratio) with no lineage or taper data; /requests 6 open + 1 filled show requests (a possible future trading signal, too small to mirror); /collages empty; /songs (832 songs, 67,728 performances) is already mirrored as tuit_song_performances (66,679 — gap = shows since the 09-07 crawl, a re-sync not a parser); /stats site aggregates only.

TODO-373: /qc-review console: decide v2 tabs vs moving it into gui_next
Priority: Low
Status: Done
Added: 2026-10-25
Closed: 2026-10-25
Description: Follow-up from TODO-342 Phase 2b. /qc-review (backend/qc_review.html) ships v1 (Findings workbench + Queue tab) as a Flask-served experimental page. tj's call after using v1: either add the plan's v2 tabs there, or port the console into gui_next. See docs/wiki/Data-Quality.md.
Parked by tj 2026-10-25 (batch-1 decision page): /qc-review had 0 human decisions; reopen once a queue session shows what's missing (v2 tabs vs gui_next).

TODO-177: Implement the new app icon
Priority: Low
Status: Done
Added: 2026-06-22
Closed: 2026-10-25
Description: Replace the app icon with a new design. No icon asset exists yet in the repo
  (gui_next/resources/ only has installer.nsh; no .ico/.icns/.png app icon found) and no new
  asset has been provided yet — needs the actual icon file before implementation, then wire
  it into the Electron build config (gui_next build resources) and installer.
Superseded: TODO-196 shipped the custom LB icon (gui_next/resources/icon.png) 2026-07-01. tj confirmed close 2026-10-25 (batch-1 decision page).

TODO-342: Show Dossier redesign (spec Rev A) — execution plan C00–C35
Priority: High
Status: Done
Added: 2026-09-10
Closed: 2026-10-25
Description: Rebuild the show dossier per archive/specs/Show Dossier Redesign.pdf (Rev A, 2026-09-09) under the execution plan archive/specs/SHOW_DOSSIER_REDESIGN_PLAN.md and the binding pre-build audit archive/specs/SHOW_DOSSIER_AUDIT.md. Work proceeds one commit per row of the plan's 'Chunks & progress' table (C00–C35) on branch feat/dossier-redesign; commit subjects end [dossier Cnn]. Order: Olof parser fixes + reparse diff gate, database QC + quarantine + upstream fixes, QC review console, cross-source corroboration, D-01…D-13 derivations, view model + claim engine + per-dossier QC gate, template rewrite, golden set + sweep, bookkeeping. Guiding rule: when the pipeline cannot verify a value, the page shows the field's fallback and lists it as withheld — it never guesses.
C00–C35 done on feat/dossier-redesign. Golden set (18) signed off by tj 2026-10-24 and pinned; C34 full verification 2026-10-25 (pytest 3301, acceptance --all 12/12, sweep 4,051 targets / 64 G1 refusals / 0 errors, Tier A + Electron PDF PASS). Wiki: Show-Dossier, Setlist-Sources, Taper-Attribution-Flow refreshed, Data-Quality added. Follow-ups TODO-371 (G1 fallback, C28a), 372 (D-01 into picks.py), 373 (/qc-review v2 or gui_next), 374 (D-06/D-12). Merge to main is tj's.

TODO-370: Performance review: app startup, view loading, updates
Priority: Medium
Status: Done
Added: 2026-10-21
Closed: 2026-10-21
Description: 2026-10-21 review of app load, view load and update speed. Ten items: (1) checksum pre-filter build at boot, (2) description repeated in /api/collection/prefetch, (3) IndexedDB query-cache rewrite on every fetch, (4) window created only after backend boot, (5) one 3.47 MB bundle with all screens + locales, (6) library actions refetch the 23 MB catalog, (7) fonts, (8) Library text filter per keystroke, (9) pollers while hidden, (10) dormant startup timing log. Plus found during the work: init_db() ran twice at boot.
Done 2026-10-21 (commits 3ce5eb709, 2f2e3e3d0, 91adfc144). BEFORE -> AFTER, measured on the live DB. COLD START (Electron spawning its own backend, 3 runs each): window appears 1.26 s -> 0.57 s; Home shows data ~1.6 s -> 1.18 s; Collection rows visible 1.77 s -> 1.25 s. BACKEND BOOT: checksum pre-filter build 5.5 s -> 0.46 s (pybloom ScalableBloomFilter -> sorted numpy hash array, ~7 MB), and it ran twice at boot (init_db via reload_taper_aliases) -> once; backend serving at ~0.4 s, pre-filter ready ~6 s -> ~1.0 s after start. ENDPOINTS IN THE BOOT WINDOW (were starved by the GIL-bound filter build): /api/collection/prefetch 9.3 s first / 4.0 s second -> 2.3 s first / 0.53 s; /api/search 2.3 s -> 0.37 s; /api/library/performances 2.1 s -> 0.32 s. Warm prefetch 0.73 s -> 0.53 s. PAYLOAD: /api/collection/prefetch 36 MB -> 10 MB raw, 10 MB -> 1.2 MB gzipped (description dropped, joined client-side from the catalog). RENDERER: startup JS bundle 3.47 MB -> 1.07 MB (26 lazy screens, on-demand locales); IndexedDB snapshot rewritten on every cache event (verified: rewritten during 7 screen switches) -> only when a persisted bulk query changes (verified: not rewritten); wishlist toggle refetched 23 MB catalog + 36 MB prefetch -> one small /api/wishlist call; relocate/remove no longer refetch the catalog. Item 7 (fonts) needed no change: fontsource unicode-range subsets load only when used. Startup timings are logged again to data/logs/startup.log.

TODO-369: Code review S1-S2: split app.py into Blueprints and db.py into a package
Priority: Low
Status: Done
Added: 2026-10-17
Closed: 2026-10-20
Description: From instructions/CODE_REVIEW_2026-10-17.md §5 S1/S2. app.py is 13,742 lines with all 388 routes and 22 thread spawns, no Blueprints; db.py is 10,754 lines. Split app.py by domain (routes/collection, tapematch, dossier, scrape, ...) one Blueprint per commit, zero behaviour change; split db.py into backend/db/ by table family re-exporting from __init__ so callers don't change. Do AFTER the §2, §3a and §4 removal TODOs have shrunk both files.
S1: app.py 13,742 → 230 lines, 28 Blueprints in backend/routes/ (route map identical). S2: backend/db.py 10,688 lines → backend/db/ package, 19 submodules re-exported from __init__ (2,096 lines: connection/bloom/init_db/lookup/master-io core). Full suite 3,273 passed. Tracker: archive/specs/TODO-369_PROGRESS.md.

TODO-315: TUIT — crawl the full 1,635-recording catalogue and diff it against lb_master
Priority: Medium
Status: Done
Added: 2026-08-19
Closed: 2026-10-19
Description: tools/tuit_sync.py --pages currently syncs only what is asked for; the remaining ~33 listing pages have never been crawled. Once mirrored, tuit_recordings.lb_number + info_hash + files_json can be diffed against lb_master/my_collection to find (a) shows TUIT has that the collection lacks, (b) checksum/lineage disagreements feeding TODO-299. Pace it like the wtrf crawl — small nightly batches at the 3s delay, not a single sweep.
tools/tuit_sync.py --crawl (resumable cursor, paced) and tools/tuit_lb_diff.py -> docs/tuit_lb_diff.md: 2 TUIT LBs not in collection, 1,166 filename disagreements (TUIT has no hashes). Cron line suggested, not installed.

TODO-330: Bulk tracker seeding has no announce pacing — a large add floods TUIT and drops existing seeds
Priority: Medium
Status: Done
Added: 2026-08-31
Closed: 2026-10-19
Description: Observed 2026-08-31 during the partial-overlay reseed: adding 584 torrents to qBittorrent inside an hour, on top of 1,833 already tagged 'tuit', pushed the tracker's announce endpoint into timeouts. A 200-torrent random sample showed 65 (33%) at tracker status 4 'timed out' and 10 more at status 1. Torrents that fail to announce are dropped from the tracker's peer list, so the site's seeding count FALLS while the local client still believes it is seeding — that is what the user noticed. Mitigation applied live: qBittorrent max_concurrent_http_announces lowered 20 -> 5 via the WebUI API (a runtime setting, not in the repo). TUIT is a ~21-member private tracker and tools/tuit_sync.py already paces its SCRAPE requests at 3s deliberately, but nothing paces the announce storm that a bulk seed triggers. Options to weigh: have the seeding path add torrents paused and release them on a timer; cap how many adds one run may perform; or document a required max_concurrent_http_announces for bulk runs and assert it before starting. Also worth surfacing tracker status in the seeding UI so a silent announce failure is visible. Re-sample announce health before deciding — the cap at 5 may prove sufficient on its own.
backend/qbt_seeding.py: bulk /api/qbt/add adds paused, releases in batches (5 per 60s, cap 50/run), preflight refuses when max_concurrent_http_announces > 20; POST /api/qbt/tracker_status + GUI tracker panel.

TODO-194: WTRF scraper — improve match quality for remaining needs_review/ambiguous cases
Priority: Medium
Status: Done
Added: 2026-06-30
Closed: 2026-10-19
Description: After BUG-225 (LB-tag mismatch disqualification) and BUG-226 (10s search-delay
  floor) fixed the worst false-positive/false-negative classes, a validated 25-item batch run
  still leaves 9/25 entries genuinely unresolved (not counting clean not_found / date-parse
  failures). Audit results from that run, for use as concrete test cases when refining scoring:

  Ambiguous — real positive-score ties, not just the score=5 floor:
  - LB-16596: top two posts (topic=60197, topic=60199) tied at score=733, both with
    filename_matches=72 equipment_matches=1. This is a hard case — likely two near-identical
    posts for the same show/taper (e.g. original + re-up, or two encodes), so filename overlap
    alone can't break the tie. Needs an additional differentiator: post date, attachment file
    size/count vs checksums table row count, or post age (prefer earliest/most-replied topic).
  - LB-16644: topic=59943 / topic=59965 tied at score=5 (no real signal either side) — genuine
    toss-up, no data to disambiguate from.

  needs_review — single surviving candidate, weak signal:
  - LB-16633, LB-16632: RESOLVED by BUG-227, not a needs_review case — the lone candidate
    (topic=54221) isn't an unmatched pre-app post, it's explicitly labeled "LB-8" in the post
    body with an attached torrent named "LB-00008.torrent" (user-confirmed by inspecting the
    page directly). It documents LB-8, an unrelated entry, not either Del Mar 16000-series
    duplicate. The original score=5/has_torrent-only read was correct about the weak signal but
    missed the tag because the Round 0 regex required 3-5 digits (missed unpadded "LB-8") and
    never scanned attachment filenames at all. Both gaps fixed in backend/wtrf_scraper.py; this
    candidate now hard-disqualifies instead of surfacing as needs_review. The placeholder
    taper_name ("same source recording") idea below may still be worth doing for other entries,
    just not load-bearing for this pair anymore.
  - LB-16614: score=33, equipment_matches=1 + taper_match=mkws — single equipment token plus a
    taper hit still isn't enough to clear the 'medium' bar under _classify_confidence's
    `(eq>=2 and tap) or (fname>=1 and eq>=2)` rule. Worth checking whether 1 equipment token +
    taper match should count as medium.
  - LB-16613, LB-16612: score=21, equipment_matches=2 only (no taper, no filename) — sits right
    at the medium threshold's eq>=2 condition but fails because that branch also requires
    `tap` or `fname>=1`. Worth revisiting whether eq>=2 alone, with no contradicting signal,
    should be enough.
  - LB-16586, LB-16622: score=5, has_torrent only, no other signal — likely genuine not_found;
    the search is matching on date alone with no content confirmation.

  DONE (2026-06-30): Two more disqualification/scoring gaps fixed in backend/wtrf_scraper.py:
  - Download-date window: entries.description's "bittorrent download MM/YY" note (this
    curator's own acquisition date) is now parsed and any candidate post made more than 6
    months before it is hard-disqualified — a post can't be the source of a download that
    predates it. Live-verified: LB-16627's stale 2024-10-14 candidate now filtered while its
    genuine FFP match still downloads; LB-16633/16632's lone candidate disqualified on date too
    (independent of the BUG-227 LB-tag fix above). LB-16586, LB-16622, LB-16613, LB-16612 (the
    has_torrent-only / weak-equipment cases below) should be re-tested against this — some may
    now resolve to a clean not_found (correctly) rather than lingering as needs_review.
  - MD5/SHA1 checksum round added alongside FFP (chk_type 'm'/'s', same 100pt/definitive tier)
    — older SHN-era posts often list raw hashes instead of FFP fingerprints, which were
    previously invisible to scoring entirely.

  Ideas still open, roughly in order of expected payoff:
  1. Tie-breaker for positive-score ambiguous matches (post date / attachment size or count /
     reply count) — currently any tie at any score, even a strong one like 733, is treated
     identically to a zero-signal tie. (Post date is now extracted per-candidate for the
     download-window check above — reuse it here instead of refetching.)
  2. Exclude placeholder taper_name values ("same source recording" and similar) from the
     taper-match round so they don't mask genuinely unmatchable entries as "weak signal"
     when they're actually "no signal available."
  3. Revisit _classify_confidence's medium-tier boundary — eq>=2 alone and (fname>=1 OR
     eq=1)+taper currently don't clear it; check against more real examples before loosening.
  4. Board-page crawl mode (already listed under TODO-193) as a fallback for entries that are
     consistently not_found via search2.
  Relates to: [[TODO-193]] (WTRF torrent fetcher — GUI surface and review flow).
Tie-breaker (post date, attachment count/size) for signal-bearing ties; placeholder taper names excluded. Medium-tier boundary reviewed against 122 live rows and left unchanged.

TODO-193: WTRF torrent fetcher — GUI surface and review flow
Priority: Medium
Status: Done
Added: 2026-06-29
Closed: 2026-10-19
Description: backend/wtrf_scraper.py + tools/wtrf_fetch_missing.py implement the
  search/download/qbt pipeline for missing items (see CHANGELOG 2026-06-29d).
  LIVE TESTING (2026-06-30): user ran it against the real WTRF instance — search2
  + scoring confirmed working in most cases. Two real-world failure modes observed:
  'ambiguous' (two posts score identically, no way to auto-pick), and cases where
  the best match wasn't actually the most relevant post. Both already land in
  wtrf_downloads as status='skipped' with confidence 'ambiguous'/'needs_review' for
  manual review — the manual-review action below is what's needed to actually act
  on them; not yet scoped further than that.
  CLI list/range input added 2026-06-30: --lbs flag accepts comma-separated LB
  numbers and/or ranges (e.g. '16640-16650,16700'), mutually exclusive with --lb.
  CLI now also prints the matched topic_url for skipped (needs_review/ambiguous/
  not_found) rows, including both tied URLs on an ambiguous match, so the user can
  manually open and check candidates without a DB query — a stopgap ahead of the
  full GUI review action below.
  REFINEMENT (2026-06-30): root-caused both observed failure modes from a 25-item
  dry run. (1) BUG-225: candidate scoring never checked whether a post body's own
  "LB-NNNNN" tag (embedded by forum_poster.py's metadata header) named a DIFFERENT
  entry, so posts documenting other shows competed on weak date/has_torrent signals
  and won 'ambiguous'/'needs_review' ties — fixed by hard-disqualifying tag
  mismatches in find_torrent_for_lb. (2) BUG-226: search2 queries were spaced only
  delay*1.5 (3.0s at the default --delay 2.0) apart, below WTRF's ~5s search
  flood-control window — likely caused some 'not_found' results to be silently
  throttled empty pages rather than genuine no-match. Fixed by flooring
  search_delay at 10.0s (_SEARCH_DELAY constant). wtrf_downloads rows written
  before this fix should be treated as unreliable, especially 'not_found' rows.
  PAUSED-ADD (2026-06-30): `--paused` CLI flag (backend/qbittorrent.py
  `add_torrent_for_download(paused=...)`) lets `--add-to-qbt` queue matches in
  qBittorrent without starting the download — used for a full batch run against the
  220 missing LB entries above LB-16000 (113 paused-added, 22 downloaded-only, 85
  unmatched; skipped list with candidate links exported to wtrf_skipped_review.md
  for manual review). This covers the "don't auto-download unreviewed matches"
  half of the manual-review action below; the GUI surface to actually review/
  confirm/reject from the app is still open.
  Remaining work:
  - GUI screen or panel to drive the crawl (start/stop, progress, results table)
    that surfaces wtrf_downloads rows with confidence + signals for review.
  - Manual review action for 'needs_review' / 'ambiguous' rows: show the matched
    topic URL so the user can open it and manually confirm/reject before adding
    to qBittorrent (or resuming a paused-added torrent).
  - Board-page crawl mode as an alternative to search2 when SMF search is
    throttled or returns unexpected results (walk board=16.0, board=16.20, …).
  Relates to: [[TODO-135]] (scrape WTRF for existing posts), [[TODO-194]] (match quality
    refinement — audit data from the 2026-06-30 batch runs).
WTRF review screen (/wtrfreview, curator): GET /api/wtrf/review, confirm (resume/add in qBt) / reject; rejected topics never re-offered. Board-page crawl mode not built.

TODO-135: Scrape WTRF board for existing LB posts
Priority: Medium
Status: Done
Added: 2026-06-10
Closed: 2026-10-19
Description: Scrape the WTRF SMF board(s) to discover which LB entries already have a forum
topic, regardless of whether they were posted through this app. Parse board index pages
(sorted by date) and individual topic subjects to extract the LB number. Store results in
the existing `forum_posts` table (or a parallel `scraped_posts` table) so the GUI can show
"already posted" status on the Rename/post panel without relying solely on the local log.
Should be runnable on-demand (e.g. "Sync from WTRF" button) and optionally on startup.
Credentials already managed by credentials.py; HTTP session logic already in forum_poster.py.
backend/wtrf_discovery.py: scraped_topics/scraped_topic_lbs tables, archive import + paced board sync via write queue, POST /api/wtrf/sync_posts; entry Forum tab shows 'Found on WTRF' rows and Sync/Import buttons. No startup sync.

TODO-251: Trading — multi-friend batch compare
Priority: Low
Status: Done
Added: 2026-05-30
Renumbered: from TODO-106 on 2026-07-15 (TODO-248 — id collided with the unrelated done
  TODO-106 "Audio fingerprint matching" in TODO_DONE.md)
Closed: 2026-10-19
Description: Extend the Trading screen to compare your collection against multiple friends at
  once — show a matrix view (friends × shows) so you can find the best candidate to trade
  any given recording with. Also: add a GET /api/trading/friends/<id>/entries route so the
  GUI can retrieve raw friend entries without going through the compare diff endpoint.
GET /api/trading/friends/<id>/entries + POST /api/trading/batch-compare; Trading 'Batch matrix' tab (friends x shows, best partner per show).

TODO-172: DB Editor — make it more like a real SQL management tool (SSMS-style)
Priority: Low
Status: Done
Added: 2026-06-22
Closed: 2026-10-19
Description: Note: column-header click-to-sort already exists (ScreenDbEditor.tsx:1492-1509,
  with ▲/▼ indicator) — not a gap. Broader ask is to make gui_next/src/renderer/src/screens/
  ScreenDbEditor.tsx feel more like SQL Server Management Studio generally. Candidate
  features to scope out: resizable/reorderable columns, a schema tree sidebar (tables/views
  grouped, expandable to show columns+types), multi-tab query windows (multiple
  SqlQueryPanel instances open at once, ScreenDbEditor.tsx:566), copyable cell/row selection
  in the results grid, query history/favorites, pinned/frozen first column, and per-column
  type-aware cell formatting (dates, booleans, NULL styling) in the rows view.
DB Editor SQL panel: schema tree, multi-tab queries, localStorage history, type-aware cells, cell/row copy, resizable columns, frozen first column.

TODO-085: Map tab — sequential date-linked travel view across the globe
Priority: Low
Status: Done
Added: 2026-05-21
Closed: 2026-10-19
Description: Add a new sub-view (or toggle) on the Map tab that renders concert locations
  as a chronological travel trail — polylines (or an animated path) connecting each
  geocoded entry to the next in date order, visualising movement across the globe over
  the years. Current map just plots pins with no temporal linkage.
  Design considerations:
    • Sort geocoded entries by date_str ascending; skip entries with no lat/lon.
    • Draw a Leaflet polyline (or GeoJSON LineString) through the ordered coordinates.
    • Optionally colour-code segments by decade so different eras are visually distinct.
    • Consider a play/scrub slider to animate the route year-by-year.
    • Hook into the existing MapTab _open_filtered_map() or add a separate "Travel view"
      button that generates a different HTML payload from the /api/map endpoint.
    • Cluster of same-venue returns (same lat/lon) should be shown as a loop or ignored
      to keep the line readable.
Map travel-trail toggle: per-date points from geocoded pins, date-ordered polyline coloured by decade with legend, year range, gap-break days (default 60).

TODO-178: Minimized left sidebar — new icon-only nav representation
Priority: Low
Status: Done
Added: 2026-06-22
Closed: 2026-10-19
Description: No collapsed/minimized sidebar mode currently exists in
  gui_next/src/renderer/src/components/AppShell.tsx (Sidebar component, ~lines 120-561) —
  nav items always render icon + label. Implementing "new icons for when left bar is
  minimized" depends on first adding a minimize/collapse toggle for the sidebar, then
  rendering a icon-only nav state (just the Icon, no label, narrower width) using new icon
  assets suited to that compact form.
Sidebar collapse toggle (persisted sidebarCollapsed); collapsed = 56px icon-only nav with tooltips; forced icon-only at <=900px. Reuses existing icons.

TODO-160: Revamp curator mode — consolidate options and hide existence from normal users
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-10-19
Description: Curator mode currently exposes itself to every user: AppShell.tsx:400-424 always
  renders a visible "curatorHint" block + "Enable curator mode" link in the sidebar when
  curatorMode is off, so any user can discover and turn it on. The "Curator" nav group
  (AppShell.tsx:78, gated at :226 via `group.gatedGroup && !curatorMode`) and the
  curatorMode/setCuratorMode flag (store.ts:5-17) otherwise work as a simple client-side
  toggle with no real access control. Needs a revamp: (1) consolidate whatever curator-only
  options exist into one coherent settings surface instead of scattering gated items, and
  (2) replace the always-visible hint/link with a hidden trigger (e.g. a secret key
  combo, hidden settings entry, or build-time flag) so normal users have no visible
  indication curator mode exists at all.
Curator hint removed; Ctrl+Shift+Alt+C toggles curator mode (plus 7 clicks on the Master version label in Setup); curator options consolidated into a Curator card in Setup.

TODO-359: Code review H1b: decide whether to purge embed_cache_12x from git history
Priority: Low
Status: Done
Added: 2026-10-17
Closed: 2026-10-18
Description: From instructions/CODE_REVIEW_2026-10-17.md §1 H1. After the untrack TODO lands, the 1.68 GiB pack still holds the cache. Shrinking it needs git filter-repo + force-push to the PUBLIC repo kuddukan42/losslessbob (rewrites every SHA since 2026-07-06, breaks existing clones/CI refs). tj decision: purge, or accept the size. Also purge archive/attic/*.db and tools/tapematch/logs/ in the same pass if doing it.
Purged tools/tapematch/embed_cache_12x/ from all history with git filter-repo and force-pushed every branch and tag (pack 1.74 GiB → 193 MiB). archive/attic/*.db and tapematch logs were ~1 MB combined, so they were left alone. Pre-purge backup: .debug/pre_purge_2026-10-18.bundle. Commit SHAs before 2026-10-18 in CHANGELOG no longer resolve.

TODO-365: Code review §4: triage the ~50 Flask routes with no caller, one feature group at a time
Priority: Medium
Status: Done
Added: 2026-10-17
Progress (2026-10-18): KEPT by tj — xref_ingest, lb_missing, lb_problems ("each has a useful purpose"); routes already documented in PROJECT.md, no change. Open note: xref_ingest approve writes to `checksums`, which pipeline-refresh Phase 4 decision 7 says this install doesn't author — reconcile the two if it's ever run again. Groups 2-4 (2026-10-18): deleted 4 PyQt-era routes gui_next replaced — /api/collection/search, /api/collection/delete_bulk, /api/entries/year/<year>, /api/entries/by_lb_list (+ their db helpers/tests); KEPT flat_file defer/changelog, collection missing/duplicates/audit/routes-preview/integrity-scan-history, entries/reclassify. Batch 3 (2026-10-18): deleted /api/torrents, /api/forum_posts, /api/checksums/xref_lb_numbers (prefetch duplicates), /api/lookup/scan_folders, /api/lbdir/verified_status (Advanced screens removed 07-16), /api/lbdir/delete_extra (destructive, superseded by move_extras), /api/performances, /api/bootlegs/lb_numbers (PyQt); KEPT bootlegs/by_lb, lineage, lb_master/history, geocode/locations, setlistfm/show, olof event/chronicle, preservation reports/report, wtrf fetch_torrent/crawl_missing. Bias for remaining groups: features with live data or a curator use are kept; delete only what truly has no purpose.
Closed: 2026-10-18
Description: From instructions/CODE_REVIEW_2026-10-17.md §4 (table with app.py line numbers). Groups with no GUI/tool/test caller: xref_ingest (4 routes), lb_missing (3), lb_problems (4 + get_lb_problem_count), flat_file defer/changelog, collection missing/search/duplicates/delete_bulk/audit/routes-preview/integrity-scan-history, entries year/reclassify/by_lb_list, misc lookups (scan_folders, xref_lb_numbers, performances, lineage, lb_master history, geocode/locations, setlistfm/show, olof event/chronicle), bootlegs lb_numbers/by_lb, preservation reports/report, lbdir delete_extra/verified_status, wtrf fetch_torrent/crawl_missing, /api/torrents, /api/forum_posts, checksums reconcile_audio/apply, bobserve fetch status/stop, tapematch/sync, tapers/curation/text, /taper-curation page. Test-only job triggers (olof fetch/parse, bobserve fetch/parse, ranker/rerank, qc/decisions, tapematch dup_encodes + crawl start/stop, ab_clip file, curated_lists, dossier/bbcode): check whether the Data Freshness card replaced them. Per group: delete routes + db helpers + tests, or wire into the GUI. Tool-only routes (/api/status, db/missing_lb_numbers, lbdir/find_extra, rename/apply): keep, document as tool APIs. Needs tj per group.
All §4 groups triaged with tj 2026-10-18: 15 superseded routes deleted (PyQt-era, prefetch duplicates, removed-screen leftovers, never-wired helpers); everything with live data, a curator use, or a Data Freshness how_to_run reference kept. /taper-curation linked from the DB Editor. See CHANGELOG 2026-10-18.

TODO-364: Code review §3b: keep-or-delete the backend functions only tests call
Priority: Low
Status: Done
Added: 2026-10-17
Closed: 2026-10-18
Description: From instructions/CODE_REVIEW_2026-10-17.md §3b. Called only by their own tests: db.py get_wishlist_lb_numbers, get_tuit_uploads, get_tuit_recordings, get_tuit_songs, get_tuit_song_performances, get_tuit_shows, get_tuit_venues, get_file_hash, prune_pipeline_cache; qc/store.quarantined_batch; tuit_scraper.torrent_root_name; wtrf_seed.parse_topic_links; seed_overlay.verify_overlay; concert_ranker/lb mine_entries, get_scan, classify_entries. For each: supported API (keep) or dead (delete fn + test). prune_pipeline_cache specifically: nothing ever prunes the pipeline cache in production — schedule it or drop it. Needs tj sign-off on the list.
tj signed off 2026-10-18: deleted 9 (wishlist_lb_numbers, get_tuit_recordings, quarantined_batch, torrent_root_name, parse_topic_links+_lb_numbers_in, verify_overlay, mine_entries, get_scan, classify_entries); kept TUIT getters + get_file_hash as read APIs; prune_pipeline_cache scheduled daily with an unmounted-drive guard and no age cap.

TODO-360: Code review H7: archive or document the one-off tools nothing references
Priority: Low
Status: Done
Added: 2026-10-17
Closed: 2026-10-18
Description: From instructions/CODE_REVIEW_2026-10-17.md §1 H7. No live reference (outside CHANGELOG/DONE): tools/tapematch/mem_monitor.py, calib_logs/{rerun_9611,run_catval,run_confsweep}.sh, tools/adhoc_quality/build_adhoc_pdf.py, tools/tapematch/todo324_scan.py, bug326_diff.py, bug326_scan.py, tools/refetch_html_attachments.py, tools/wtrf/wtrf_board_archive.py, tools/tuit_overlay_repair.sh, tools/wtrf_repair_extras.py, tools/wtrf_requeue_disk_full.py, tools/migrate_gazetteer_city_country.py. Move finished one-shots to archive/tools-throwaway/; for the ones still useful, list them in a tools README (or tools/SCHEDULED_JOBS.md) so they stop being orphans.
Archived 9 finished one-shots (+ bug326 queue) to archive/tools-throwaway/ with their origins in archive/README.md; kept and documented 5 still-live tools in the new tools/README.md (todo324_scan stays until TODO-324 closes).

TODO-368: Code review §6c-6d: GUI shared lib/api.ts + lib/format.ts, splash TODO
Priority: Low
Status: Done
Added: 2026-10-17
Closed: 2026-10-17
Description: From instructions/CODE_REVIEW_2026-10-17.md §6c/6d. const BASE = window.api.flaskBase is copied in 32 files — add lib/api.ts (BASE + typed getJson/postJson) and collapse the hand-rolled fetch().then(r=>r.json()) blocks. Formatters duplicated: fmtBytes/fmtSize x4 (OnboardingWizard:91, ScreenFileIntegrity:81, ScreenScraper:161, ScreenScanner:44), fmtLb x4 (AppShell:459, ScreenFingerprint:60, ScreenHome:63, ScreenSongs:56), fmtNum x3 (AppShell:463, ScreenHome:67, ScreenSetup:1419) -> lib/format.ts. One helper per commit. App.tsx:367 'TODO: re-enable splash screen' — delete the splash component/state or re-enable; no bare TODOs. /gui-check + /verify.
lib/api.ts (BASE/getJson/postJson) across 40 files; lib/format.ts fmtBytes/fmtNum, fmtLb -> lbLabel; SplashOverlay deleted. /gui-check + /verify Tier A PASS.

TODO-367: Code review S4-S6: small backend simplifications
Priority: Low
Status: Done
Added: 2026-10-17
Closed: 2026-10-17
Description: From instructions/CODE_REVIEW_2026-10-17.md §5. S4: _ProgressFile is duplicated at app.py:6499 and app.py:11642 and open()s without a context manager — lift to one module-level class with close()/__exit__. S5: _parse_date exists 4 times (bobserve_parser.py:153, bootleg_scraper.py:58, setlistfm.py:95, torrent_maker.py:112) — share where formats match (torrent_maker/setlistfm). S6: delete the unused 'crowd' cuts in concert_ranker/config.py _SBD_CUTS (~326). Optional, only when touching them: drop the 'db_path: Unused' params on write-queue functions (db.py:6926, 6945, 6978, 6999, 10003, 10135).
S4 done (module-level _ProgressFile + _github_upload_asset, test added); S6 done (crowd cuts removed, rank hash bumped once); S5 no-op — the four _parse_date parse different formats; optional db_path cleanup not done.

TODO-366: Code review S3: move the 9 inline job-progress dicts onto JobState (double-start race)
Priority: Medium
Status: Done
Added: 2026-10-17
Closed: 2026-10-17
Description: From instructions/CODE_REVIEW_2026-10-17.md §5 S3. job_progress.py:1-14 documents the check-then-set race in the inline _progress['running'] pattern (two rapid POSTs both start). Still inline: app.py _spectro_state (401), bobdylan_scraper.py:41, bootleg_scraper.py:33, geocoder.py:107, importer.py:25, preservation.py:52, scraper.py:47, setlistfm.py:37, site_crawler.py:77. Migrate one module per commit; keep the snapshot shape activity._PROGRESS_FIELDS reads. /backend-restart + tests per module.
2026-10-17: audit found the race in 6 workers, not 9 — scraper (_start_scrape_worker), preservation and spectrogram already claimed atomically. Did NOT move onto JobState: its try_begin resets the dict to its own field set, which would change status shapes the GUI reads (bobdylan/setlistfm use status/phase enums, bootleg/importer rows_*). Added job_progress.SingleFlight (claim flag separate from the status dict, released in finally) and wired bootleg_scraper, site_crawler, geocoder, bobdylan_scraper (incl. discover and the discover->scrape gap), setlistfm, importer; routes + refresh_exec._start_geocode now claim before spawning. Side benefit: a status dict stuck at running after a crash no longer blocks the next start. tests/test_single_flight.py 13 tests; full suite 3167 passed x4 (one earlier unidentified flake, not reproduced in 15 loops of the new file + 4 full runs after hardening). Backend restarted, all six status routes 200.

TODO-363: Code review §3a: delete the 15 backend functions with zero references
Priority: Low
Status: Done
Added: 2026-10-17
Closed: 2026-10-17
Description: From instructions/CODE_REVIEW_2026-10-17.md §3a (table has file:line for each). db.py: get_lb_statuses_batch, should_mark_nft, get_aliases_for_canonical, get_lb_problem_count (tie to the lb_problems route decision), get_curated_list_entries; dossier_anchors.visible_lbs_hint; dossier_fields.broadcast_clause; scheduler.register_import_callback + _import_callbacks/_notify (never fire) + stop_file_watcher; sharing.stream_file; sox_utils.decode_to_wav; torrent_maker.make_torrent_batch; tuit_scraper.fetch_recent. EXCLUDE tuit_upload.upload_and_seed until TODO-343 settles. updater.restart_application goes with the §2 TODO.
2026-10-17: deleted 13 functions (206 lines) across db.py, dossier_anchors, dossier_fields, scheduler, sox_utils, torrent_maker, tuit_scraper — re-verified zero refs (code, tools, tests, docs, name strings) first. scheduler._notify now logs instead of iterating an always-empty callback list. Kept stream_file (parked SHARING_FEATURE spec) and upload_and_seed (TODO-343). Post-delete vulture: no newly orphaned helpers (fetch_browse_page flagged but used by tools/tuit_sync.py). Backend restarted, suite 3154 passed, tool --help smoke OK.

TODO-362: Code review §2: remove the legacy app-updater/data-download stack and PyQt remnants
Priority: Medium
Status: Done
Added: 2026-10-17
Closed: 2026-10-17
Description: From instructions/CODE_REVIEW_2026-10-17.md §2. Delete backend/updater.py (no importers), routes /api/app/version, /api/update/{check,status,apply} (app.py:2664-2750), /api/data/download(+/status) (app.py:2753-2778), globals _update_state/_data_dl_state (app.py:81,90), _restart_callback/set_restart_callback (app.py:339-349, 9602) and its wiring in run_backend.py, the updater/data-download activity rows (activity.py:305). Also remove legacy GET /api/activity/busy (app.py:1205-1220) + activity.busy_snapshot() (activity.py:671) + its tests in tests/test_activity_sse.py:177-197, and simplify the precedence comments (activity.py:181,230). PyQt remnants: AboutDialog.tsx:28-29 PyQt6 rows; pyproject.toml ruff exclude 'gui'; rewrite the E501 'after TODO-281' comment (TODO-281 is closed). Confirm no tools/CI caller of /api/app/version first. /backend-restart + /gui-check.
2026-10-17: removed updater.py, the 6 updater/data-download routes + 2 workers + state, /api/activity/busy + activity.busy_snapshot(), the 2 adapter rows + _not_idle_is_running override (activity._is_running simplified), locale keys in 6 languages, AboutDialog PyQt6 rows, pyproject 'gui' exclude; E501 comment rewritten with the real count (284). Review correction: _restart_callback/set_restart_callback is NOT updater code — it backs the live /api/admin/restart, kept. Tests repointed from busy_snapshot() to snapshot() (coverage kept). Verified: backend restarted (uptime 3s, removed routes 404, /api/activity/jobs OK), backend suite 3154 passed, gui-check PASS.

TODO-361: Code review lint pass: GUI unused locals, dead exports, tools unused imports, ruff B905
Priority: Medium
Status: Done
Added: 2026-10-17
Closed: 2026-10-17
Description: From instructions/CODE_REVIEW_2026-10-17.md §5 (tools list, S7) + §6a/6b. GUI: fix the 25 tsc --noUnusedLocals errors (table in §6a; check ScreenPipeline isRunning/stopRun for a lost Stop button and ScreenScraper geocoderStats for a wasted fetch), delete dead exports PIPELINE_STAGES (pipeline/PipelineIcon.tsx), FONTS + CARD_STYLES (lib/tokens.ts), then add noUnusedLocals: true to gui_next/tsconfig.web.json so /gui-check enforces it. Python: ruff check --isolated --select F401,F841 --fix tools (skip vendor/; nmfp_embed.py:135 tensorflow may be a deliberate side-effect import). Enable B905 (zip strict) in pyproject.toml and fix the 24 hits; optional one ruff --fix commit for SIM105/SIM102/RET504. ERA001 hits are all benign — leave them.
2026-10-17: GUI — removed all 25 tsc --noUnusedLocals hits (dead dev screens PlaceholderScreen/PrimitivesScreen + their imports in App.tsx, unused imports/helpers in 13 files), dead exports PIPELINE_STAGES/FONTS/CARD_STYLES; noUnusedLocals now on in tsconfig.web.json + tsconfig.node.json so gui-check enforces it. Behaviour kept exactly: ScreenScraper geocoderStats and ScreenSetup pageSize state are still set but never rendered (now [, setX]); ScreenTrading rename still fires an unused /api/trading/compare fetch (flagged in-code). ScreenPipeline's stopRun (POST /api/pipeline/run/cancel) was never wired to a button — removed; the backend cancel route stays. tools — 9 unused imports + 3 unused locals removed; nmfp_embed tensorflow import kept with noqa. B905: the review was wrong — already enforced on backend/cli/concert_ranker (B selected, 0 hits); the 24 sites are all in un-linted tools/ TapeMatch code, left as-is (strict=True could break calibration runs, strict=False is a no-op). Optional SIM/RET autofix skipped. gui-check PASS; tapematch tests 532 pass, 1 pre-existing failure logged as a bug.

TODO-358: Code review H1-H6: untrack the 1.6 GB embed cache, logs and junk files
Priority: High
Status: Done
Added: 2026-10-17
Closed: 2026-10-17
Description: From instructions/CODE_REVIEW_2026-10-17.md §1. (1) git rm -r --cached tools/tapematch/embed_cache_12x (2,465 .npz, 1.6 GB, tracked since 936e0a64 2026-07-06) and widen .gitignore:64-65 to tools/tapematch/embed_cache*/. (2) Untrack and ignore tools/tapematch/logs/ and tools/tapematch/calib_logs/ (the calib_logs/*.sh scripts are triaged in TODO-360), tools/adhoc_quality/adhoc_report.pdf + adhoc_tapematch.log. (3) Delete archive/attic/observations.db + observations.db.bak-20260612_124147. (4) Delete the 2 duplicate copies of 'Pipeline Workspace (standalone).html' (keep archive/specs/pipeline_new/ one; the (1) copy and design_handoff_losslessbob/_source/ copy are cmp-identical). (5) Delete throwaways tools/_strip_undo_junk.py, tools/tapematch/_survey_fix_siblings.py, tools/tapematch/_tierc_probe.py. (6) Move root TUIT-Uploader-Setup.exe and gluetun-wg-diag.log out of the tree. KEEP tools/flac.exe, libFLAC.dll, shntool.exe (Windows build loads them). Does not shrink clone size — history rewrite is a separate TODO.
2026-10-17: untracked tools/tapematch/embed_cache_12x (2,465 files), tools/tapematch/logs/, calib_logs/*.log|*.out (kept .sh/.txt, triaged in TODO-360), adhoc_quality pdf+log — all still on disk, now ignored (.gitignore: embed_cache*/ glob + log patterns). Deleted archive/attic/observations.db(+.bak), the '(standalone)(1).html' duplicate (kept the pipeline_new and _source copies: each design bundle is self-contained and _source/ is referenced by its handoff docs), tools/_strip_undo_junk.py, tools/tapematch/_survey_fix_siblings.py. Moved _tierc_probe.py to archive/tools-throwaway/ (TIER_C_CALIBRATION_PROBE_REPORT.md cites it; paths updated). Root TUIT-Uploader-Setup.exe + gluetun-wg-diag.log were never tracked — left for tj to move. Clone size unchanged until TODO-359.

TODO-346: Dossier: venue reference link (e.g. Wikipedia) on the venue card
Priority: Low
Status: Done
Added: 2026-09-16
Closed: 2026-10-14
Description: Investigate adding a venue reference link, possibly Wikipedia (e.g. https://en.wikipedia.org/wiki/Spectrum_(arena) for The Spectrum, Philadelphia). Needs a venue->article mapping source (Wikidata lookup by venue name + city, curated overrides) and a rule for venues with no article.
Code shipped 2026-10-03 (b6a8f884); cache was filled same day (4,035 rows, 1,380 renderable). 2026-10-14: 21 new venues looked up and applied; medium-band spot check found 2 wrong links (State Theatre Portland ME -> Cinema 21, Coca Cola Roxy -> Buckhead Theatre), both fixed with curator overrides. Root cause is bad gazetteer pins (both Portland State Theatres and Coca Cola Roxy pinned wrong) — gazetteer issue, not the matcher.

TODO-349: show_picks fragment rule demotes a partial tracklist below an equal-length source with no tracklist
Priority: Low
Status: Done
Added: 2026-09-17
Closed: 2026-10-14
Description: TODO-344 applies dossier_fields.is_fragment verbatim: a tracklist-basis source under FRAGMENT_THRESHOLD is a fragment, a source with no tracklist and a runtime near the median is not. Two 4-minute sources on 1964-05-14 therefore swap rank-1 (LB-01254 1/3 songs -> LB-03015 no tracklist). Decide whether picks should demote a tracklist fragment only when a non-fragment with materially longer runtime exists. Review .debug/todo344_rank1_diff.md first.
Done 2026-09-22 in 62f3c397 (never closed): concert_ranker.picks._fragment_lbs reprieves a tracklist-basis fragment unless a non-fragment candidate runs >= TRACKLIST_FRAGMENT_DEMOTION_RATIO (1.5x) its runtime; runtime-basis fragments unchanged. 63/3,939 rank-1 changes (.debug/todo349_rank1_diff.md). Verified 2026-10-14: tests/test_show_picks.py green, live show_picks has LB-01254 rank-1 for 1964-05-14 again.

TODO-357: Taper attribution: 'travelin man records' (a bootleg label) is a confirmed taper on 17 LBs
Priority: Medium
Status: Done
Added: 2026-10-03
Closed: 2026-10-03
Description: Found during TODO-356 (2026-10-03): among the 26 TapeMatch families at conf >= 0.7 whose members disagree on stated rig or taper, 7 of the top 15 conflicts are LTF series LBs (2424/7867, 2432/7873, ...) against a 'travelin man records' credit. That is a label, not a taper, so R-T6 reports false conflicts and the credit shows as disputed in the dossier. Add it to the label/non-taper guard (the _KNOWN_TAPER_ALIASES / placeholder handling in backend/taper_attribution.py, TODO-213 territory), recompute, and check whether other '* records' labels are confirmed anywhere.
Premise corrected: Travelin' Man Records is LTF's own handle ('Taper F (Travelin' Man Records)'), not a bootleg label. Its aliases now normalise to ltf (84e0d4e7). Live data 2026-10-03, after a backup: the 24 TMR lineage rows were force re-parsed (20 now read ltf; LB-1312, a mastering credit, and LB-1763/8622, bare unbound mentions, dropped their non-confirmed credit), attributions were recomputed (all 17 former TMR confirmed credits are now ltf confirmed), and QC re-ran: R-T6 fixed=20 (10 families), 300 -> 280 open.

TODO-356: TapeMatch: weigh stated rigs when a family's members name different mics or tapers
Priority: Medium
Status: Done
Added: 2026-10-02
Closed: 2026-10-03
Description: tj's note on silver-review decision B (2026-10-01): 'if there are different stated rigs this needs to be considered by tapematch ranking????'. Today only the pick score reacts (concert_ranker/picks._rig_conflict_lbs drops the best/inferior-transfer terms for a family naming 2+ mic brands or 2+ confirmed tapers; 466 show_picks rows in the 2026-10-02 dry run). TapeMatch itself still merges and ranks such members as one tape (2013-11-16 Family A = Core Sound / OKM II / SP-CMC-10 / Schoeps; 2002-04-28 = schubert Neumann + zimmy21 AKG). Decide whether a stated-rig disagreement should (a) flag the family for review / feed auto_triage, (b) block the merge, or (c) scope rank_in_family to same-rig members. Related: TODO-234 family-split leads, R-T6.
tj chose (a) on 2026-10-03: flag for review, never split or re-rank. A family whose members state 2+ mic brands raises QC rule R-F2 (family-level warn, context panel lists each member's lineage and the brand read from it). At sync, any multi-member family with 2+ mic brands or 2+ confirmed tapers adds auto_triage R8_stated_rig, so the date sorts to the front of /tapematch-batch. Measured beforehand: 169 of 1,933 multi-member families conflict (60 on mics, 125 on tapers); 136 of them are already weak (conf < 0.5), and in the strong ones the conflicts look like attribution noise (label-as-taper TODO opened). Shared helpers in backend/dossier_fields (stated_mic, stated_rigs, family_rig_conflicts, members_rig_conflict); concert_ranker/picks uses them.

TODO-354: Silver dossier review: tj decisions A–I
Priority: High
Status: Done
Added: 2026-09-25
Closed: 2026-10-02
Description: archive/specs/SILVER_DOSSIER_REVIEW.md. Live rebuild done 2026-09-25 with tj's OK. Open: tj rules on A–I (silver-over-master picks, multi-rig families, hedged series codes, private-sourced propagation, runtime alternates, two-show sources, range notes, 3dogs alias, DAT copy).
tj ruled A–I on the review page 2026-10-01 (tier, mute, demote, hide, flag, xref, range, add, lowgen); all nine implemented in 51535a27 and the live DB rebuilt 2026-10-02 (backup data/backups/losslessbob_preTODO354_20261002_1227.db): attributions 5,206 → 5,193, 253 rank-1 picks changed, golden fixture re-cut, --check 18/18. TapeMatch side of B continues as TODO-356.

TODO-325: tapematch — require primary-correlation corroboration before a secondary/fingerprint link can merge a family
Priority: Medium
Status: Done
Added: 2026-08-22
Closed: 2026-09-30
Description: Recurring pattern across the three 2026-08-22 batches (50/50/25 runs): a pair is merged into one family on a secondary fingerprint or hiss/noise-profile link while the primary correlation sits far below threshold, directly contradicting two documented, independent taper chains. Confirmed instances: 2024-03-05 (badpainter Sony PCM-M10 + Church Audio CA-11 vs Mani Roland R-05 internal, merged at corr 0.073), 2024-11-08 (spot Roland R-09 internal vs soomlos Schoeps external 6th row, merged on hiss match alone, primary corr 0.189), 2023-04-20 (Spot R-09 vs soomlos Schoeps MK4V, secondary-link merge at corr 0.390), 1990-06-01 (all three recordings collapsed into one family on weak secondary links although all three uploaders independently describe specific audible differences — whistle in t5, distinct crowd sounds, differing fullness), 1995-06-16 (LB-15705 chain-unverified merge at corr 0.02-0.024 with a staircase lag pattern). Also 1981-06-21, which merges at corr 0.005 with a ~3.9 percent speed offset and no secondary evidence at all — that one is a plain threshold failure rather than a secondary-link promotion, but it lands in the same family-formation path. Question to answer: should a secondary/fingerprint link be allowed to form a family edge on its own, or must it only *reinforce* an edge whose primary correlation already clears some floor? Note that secondary evidence is genuinely load-bearing on other dates in the same batches (1995-09-27, 1993-10-03, 1980-12-04 all merged correctly on secondary links corroborated by taper commentary), so the fix is a corroboration requirement or a minimum primary floor, not disabling the path. Overlaps TODO-319 (transitive chain over-merges) — same symptom class, different mechanism: 319 is about connectivity promoting weak links into membership, this is about a single non-primary edge type being trusted alone. Validate any change against both flag sets before shipping. Per-date analysis.md files carry the specifics.

2026-09-02 sweep (full tables in tools/tapematch/CALIBRATION_PROGRESS.md '2026-09-02 TODO-325'): answered as 'a corroboration requirement, scoped by MECHANISM'. Two dark config keys now exist in verdict.py, both absent from the shipped config: match.secondary_primary_floor (uniform - windowed/hiss/fp/triplet) and match.fingerprint_primary_floor (fp base/staircase/curator + triplet only). The UNIFORM floor is unusable: 1980-12-04 is a genuine taper-corroborated merge on a windowed leg at corr 0.0215, LOWER than BUG-331's false fp merge at 0.0295, so no floor separates them. The fp-scoped floor does, because the two link through different legs. At 0.10: fixes BUG-331 (2008-07-08) and all three 1990-06-01 pairs, zero new frozen-set FPs, tp 705->614 / fp 18->7, preserves 1980-12-04, 1993-10-03 and 1995-09-27's core pair (only LB-07477 drops out of that family). 0.05 makes the same two fixes for -50 tp / -7 fp. Out of reach either way: 2024-03-05, 2024-11-08 and 1981-06-21 link via addon_links.rule_d (embedding, deliberately ungated - gating it costs 150-230 tp), and 2023-04-20 links on a windowed leg at corr 0.390. 1995-06-16 turned out to be already fixed by staircase_corroboration. REMAINING WORK: tj picks 0.10 or 0.05 (or neither) and the key gets uncommented in config.yaml.
2026-09-30: match.fingerprint_primary_floor 0.05 enabled in config.yaml (tj sign-off). 0.10 rejected: -41 frozen-set tp for -4 fp and only 8 more TODO-336 queue splits. Evidence in CALIBRATION_PROGRESS.md '2026-09-30 TODO-325 floor pick'. Applies to new runs; the 260 replayable dates whose verdict changes are tracked under TODO-333.

TODO-345: Dossier: same-venue two-show days (1974 Afternoon/Evening) need a show selector
Priority: Medium
Status: Done
Added: 2026-09-16
Closed: 2026-09-30
Description: 19 dates (1974-01-06 Spectrum etc.) now parse as two concerts at one venue. build_dossier disambiguates by venue only, so it silently picks one show's setlist. Needs an afternoon/evening key from date_raw, and the golden 1978-09-17_two-show-day spec should be replaced by a real one (tj).
Shipped 2026-09-22 (ce7daa2b): build_dossier(show=) keys same-venue two-show days by date_raw suffix / strict session_title (31 dates), HTTP 300 chooser, per-show golden export; golden spec moved to 1974-01-06 (2ac36096). Only tj's expected/verified_by on tests/golden/dossier/1974-01-06_two-show-day.json remains - part of the golden review, not this task. Ledger closed 2026-09-30.

TODO-352: Finish venue_gazetteer city+country rekey
Priority: Low
Status: Done
Added: 2026-09-25
Closed: 2026-09-30
Description: C32c added venue_gazetteer._norm_city(city, country) and migrate_city_norm_with_country(), but geocoder.py and dossier_qc.py still key on the bare city, so the migration was NOT run; the dossier lookup tries both keys with a country-contradiction guard. Move every caller to the country key, then run the migration once.
2026-09-30: callers moved to the city+country key (bde763d4); live migration applied after backup data/backups/losslessbob_preTODO352_20260930_1318.db: 1,924 rekeyed, 0 collisions, 333 qc_findings moved, re-run no-op, quick_check ok. Bare-key fallback in dossier_anchors kept: 2,147 country-less rows stay bare-keyed.

TODO-351: Review lossy-lineage veto false positives
Priority: Medium
Status: Done
Added: 2026-09-25
Closed: 2026-09-30
Description: C32d vetoes a source whose lineage states a stream/kbps/mp3/WV/YouTube link (concert_ranker/text_features.py lossy_lineage_snippet). ~146 corpus hits; a sample showed ~10% still misread (comparisons to another copy, negation after the hit). Review the hit list and tighten guards or add curator overrides.
2026-09-30: guards added in concert_ranker/text_features.py; corpus hits 146 -> 114, all 32 removed were classified FPs, none added (commit 25cc2cb1). Residual FPs not fixable by rule, curator-override candidates if the veto ever bites them: LB-12220, LB-14763, LB-14776, LB-81, LB-5982 (2nd mention), LB-16565 (2nd mention); LB-6145 ambiguous.

TODO-353: Live reparse: bobserve pages (subtitles as writers) + Olof medley credits
Priority: Medium
Status: Done
Added: 2026-09-25
Closed: 2026-09-25
Description: C32i parser fixes need a live run (tj only, backup first): 438 bobserve olof_songs rows carry the subtitle in credits (C32b B6 fix never re-run live); 22 Olof medley rows keep '(Johnny Cash)' in the title. After: song_performances rebuild, make_fixture_db --golden, dossier_golden --check/--html. See archive/specs/GOLDEN_DOSSIER_FIX_PLAN_2.md step 5.
Run live 2026-09-25 with tj's go-ahead after a backup (data/backups/losslessbob_preC32i_reparse_20260925_1024.db; Olof-table snapshot .debug/olof_before_c32i.db): Olof + bobserve reparse, compute_song_performances (72,994 rows / 1,367 songs, unchanged), qc run. 0 subtitle-as-writer rows (was 438), 0 medley titles with embedded credits (was 22). Fixture re-cut, --check 16/16, audit 8 known conflicts. olof_reparse_diff diff was blocked by the permission classifier and not run.

TODO-295: gui_next — surface auto_triage in the TapeMatch Curation screen
Priority: Medium
Status: Done
Added: 2026-07-31
Closed: 2026-09-25
Description: Expose backend/tapematch_autoflag's machine triage in ScreenTapeMatchCuration: an 'attention'/'clear' indicator per date plus the fired rule names from auto_triage_reasons (JSON array; rule -> human text is in tapematch_autoflag.RULES). Needs GET /api/tapematch/families to return the two columns first — it currently selects review_flag/review_reason only (surfaced as fam_needs_review/fam_review_reason). Keep it visually distinct from and subordinate to the existing 'Needs review' Pill: review_flag means a human read the analysis.md prose, auto_triage is a ~0.19-precision prioritisation hint whose real value is the inverse (97.4% of 'clear' dates were human-judged clean). Do not merge the two into one badge. Deferred deliberately at ship time (TODO-294, 2026-07-31) so the field could be eyeballed in the DB first. i18n required (see TODO-275). Rule R6 staircase is also still deferred — it needs the real discontinuity logic from tools/tapematch/tapematch/cli.py surfaced into observations.db before it can be calibrated.
Families API returns fam_auto_triage/_reasons (4697768b); date header shows a dashed 'auto-flag' hint with the fired rules' text on attention and a dotted 'auto-clear' hint on clear, both subordinate to the Needs review Pill; i18n'd in 6 locales. R6 staircase stays deferred (needs discontinuity logic in observations.db).

TODO-275: gui_next — internationalise ScreenTapeMatchCuration (tapematch.* keys)
Priority: Medium
Status: Done
Added: 2026-07-28
Closed: 2026-09-25
Description: The curation screen replaced ScreenTapeMatch at /tapematch on 2026-07-28 with all strings hardcoded English, so the TapeMatch screen is no longer translated in de/fr/es/it/nl. The retired screen's tapematch.* keys are still in locales/*.json and cover part of the surface (crawl strip, rail, judgment vocabulary, analysis section); the new surface (triage filters, matrix legend, evidence bars, speed-strip glyph legend, verdict cards, save/accept status lines) needs new keys. Extract to t() in the tapematch namespace, then run /gui-next-i18n to fill the five locales via DeepL. 2026-08-10: the rail-filter add-on (design_handoff_tapematch_rail_filter, folded into TriageRail) added more hardcoded strings on top — the query field's placeholder/grammar, year-brush readout ("all · drag to scope"), decade chip labels, result-bar reset/sort toggle, and the updated keyboard footer.
ScreenTapeMatchCuration fully internationalised under tapematch.curation.* (~330 keys incl. 194 in the 2026-09-25 finish: A/B player, judgment, dossier evidence, matrix, speed & lag, analysis panels); DeepL de/fr/es/it/nl, Trans tags verified intact. Mono identifiers/filenames/LB numbers left English by design.

TODO-347: Dossier: rethink stats.instrument_tally line
Priority: Low
Status: Done
Added: 2026-09-16
Closed: 2026-09-25
Description: The setlist stats line 'harp × 17, bass × 12, guitar × 17, keyboard × 13, vocal × 17, drums × 12 · complete' (templates/dossier.html:443, stats.instrument_tally) tells the reader nothing useful. Decide what's worth showing instead: e.g. only Dylan's non-default instruments (piano on 6, solo acoustic 10-14), band-vs-solo segments, or drop it.
instrument tally replaced by era-aware Dylan-only instrument/format notes (C32a 0c088313, e2d49e89).

TODO-350: Run the BUG-337 live rebuild: re-parse Olof pages + recompute song_performances
Priority: High
Status: Done
Added: 2026-09-17
Closed: 2026-09-25
Description: Code fix committed 77a77c63; verified on a DB copy only (never run live from a session). tj runs, with the backend stopped: .venv/bin/python3 -m backend.olof_parser && .venv/bin/python3 tools/compute_song_performances.py — then confirm 0 fold collisions and re-check Blowin' In The Wind / Ballad Of A Thin Man against TUIT (expected 1651/1329 vs 1576/1330). Delete .debug/bug337_parse_diff.md afterwards.
Run live 2026-09-25 with tj's go-ahead after a backup: Olof reparse (with the C32b parser fixes) + compute_song_performances; 0 fold collisions; Blowin' 1655 / Thin Man 1330.

TODO-348: seed_overlay cannot repair a wrong-LB tracker attribution
Priority: Medium
Status: Done
Added: 2026-09-17
Closed: 2026-09-17
Description: choose_source_folder only ranks folders from db.get_folders_for_lb(claimed lb), so when the tracker names LB-11813 and the audio is LB-11801 (rec 451; rec 1469 LB-12243 vs LB-12242) the right folder is never a candidate. Pull same-date candidate folders in independently of the claimed LB and let the piece-hash pick decide. Also: bad_pieces re-reads the overlay per piece rather than streaming, and the 4-piece disambiguation sample can mispick once on a large ambiguous file (self-corrected by repair).
Same-date sibling folders are overlay candidates when the tracker's LB is wrong; content decides. bad_pieces streams. The 4-piece disambiguation sample is left as-is (repair self-corrects). Commit f41131d4.

TODO-337: Overlay sidecars are matched by size alone, stranding 29 of 31 partial TUIT seeds one piece short
Priority: High
Status: Done
Added: 2026-09-06
Closed: 2026-09-17
Description: seed_overlay._resolve_source accepts the FIRST local file whose size equals the torrent entry's, and never checks its content. Its own docstring argues a wrong pick 'fails verification rather than being seeded' — true under the default, but --allow-partial-overlay (which the nightly run uses) seeds it anyway, permanently short. Measured against qBittorrent on 2026-09-06: 31 TUIT torrents are incomplete, and the MEDIAN outstanding is 524,288 bytes — exactly one 512 KiB piece. Excluding one genuinely unbuilt torrent (bd90-07-01-LTD.flacf, 569 MB at 0.00%), the rest are 1-2 pieces from done and will never finish, because the tracker announce problem (see the 2026-09-02 SYN-drop finding) leaves them at 0 seeds / 0 peers. Confirmed root cause on LB-11801: the collection holds a 1,095-byte bd1995-07-01-Roskilde, Denmark.md5, and so does LB-11813's folder — same size, different bytes. The overlay took LB-11813's copy, which shares piece 0 with track 01, so the torrent sat at 99.92% (1182/1183 pieces) with a 17 MB flac marked incomplete because of a 1 KB text file. Rebuilding from LB-11801 gave 100% on all 1183 pieces. Work: (1) when more than one indexed candidate matches a size, try each against the piece hashes rather than taking the first — sidecars are small and usually occupy part of a single piece, so this is cheap; (2) when a built overlay verifies short, re-resolve only the files inside the failing pieces before giving up, instead of handing the remainder to a dead swarm; (3) prefer the source folder with the highest resolvable_files count over the one the tracker's lb_number points at — the tracker's attribution was wrong in both cases repaired on 2026-09-06 (rec 451 claimed LB-11813 but the audio is LB-11801; rec 1469 claimed LB-12243 but the audio is LB-12242); (4) re-run the repaired overlays for the ~29 partials and confirm they reach 100% locally. Related: the collision fixes shipped 2026-09-06 (unique_overlay_name, _unique_torrent_path) prevent NEW instances of the wrong-folder pairing but do not repair the size-only matching.
seed_overlay: size-ambiguous entries decided by piece hash, repair_overlay re-resolves only failing pieces, choose_source_folder prefers the folder resolving most files; tracker_seed forces a qbt recheck after a repair on an already-present torrent. Step (4) re-run of the ~29 partials: tools/tuit_overlay_repair.sh (tj runs it)

TODO-344: Show-pick ranker ignores setlist completeness — fragments outrank complete sources
Priority: Medium
Status: Done
Added: 2026-09-13
Closed: 2026-09-17
Description: compute_show_picks scores every source without D-01 completeness, so a fragment can take pick_rank 1: 1963-10-26 LB-03216 (65 min, 26% of the setlist) ranks #1 over three complete sources. The dossier's C27 verdict already skips fragments and (as of 2026-09-13) renumbers only primary sources, but show_picks itself, and everything else that reads it (Library picks, recommendation), still leads with the fragment. Fix needs a corpus-wide recompute plus a before/after diff of rank-1 changes for tj. Found reviewing the C32 golden dossiers.
concert_ranker/picks.py sorts (is_fragment, -score, lb) using dossier_fields.completeness/is_fragment; dry run on a DB copy changed 105 rank-1 sources (.debug/todo344_rank1_diff.md, for tj); live show_picks refresh on the next pipeline compute_show_picks step

TODO-322: tapematch — tighten the commentary-audit DISAGREES heuristic, which false-positives on boilerplate
Priority: Low
Status: Done
Added: 2026-08-21
Closed: 2026-09-17
Description: The auto-generated commentary audit in report.md raises DISAGREES by keyword-matching an LB's info-file prose against the clustering result, and in the 2026-08-21 batch several of those flags were spurious: the keyword hit landed in boilerplate or unrelated filler text rather than in an actual lineage claim. Confirmed false positives: 1984-06-04 (noted explicitly in that run's write-up) and 1995-03-31 (keyword hit inside bonus-filler track notes). Cost is real but bounded — an analysis writer must read past the flag to discover it means nothing, on every run where it fires. Worth scoping the match to the lineage/source portion of the info file, or requiring the matched sentence to name another LB number or a source-identity term, before raising the flag. Low priority: it wastes reader attention, it does not corrupt any stored family data.
tapematch_session.extract_lb_relationship is clause-scoped and requires a lineage term in the clause naming the other LB; 1984-06-04 and 1995-03-31 no longer flag, LB-03917/3914 still does

TODO-328: Per-LB 'Seed to WTRF' has no progress surface — the board search runs behind a silent toast
Priority: Low
Status: Done
Added: 2026-08-30
Closed: 2026-09-17
Description: POST /api/entry/<lb>/seed_wtrf without a topic_url calls find_torrent_for_lb, which issues paced, flood-control-throttled searches against the WTRF board and can take a minute or more. useLibraryActions.tsx fires it as a plain fetch and only reports the outcome, so the user sees nothing between click and toast. The batch path (/api/wtrf/seed_links) already streams SSE; either give the single-LB route the same stream, or route the action through the WTRF Seeding tab with the link pre-filled.
POST /api/entry/<lb>/seed_wtrf without topic_url now streams SSE (start/done/error); useLibraryActions shows a sticky searching toast until done

TODO-340: Cron's TUIT RSS backfill is capped at 10 /browse pages — no alert if a gap ever exceeds 500 uploads
Priority: Low
Status: Done
Added: 2026-09-08
Closed: 2026-09-17
Description: data/tuit/cron_rss.sh does not pass --rss-backfill-pages, so it takes the default 10 pages (500 rows). If the tracker ever goes quiet long enough for more than 500 uploads to land between successful polls, the backfill logs 'still no overlap after 10 page(s)' and stops rather than reaching further back. The warning goes to the cron log, which is only mailed on a non-zero exit, so nobody would see it. Either raise the cap in the cron script, or make the exhausted-cap case exit non-zero so cron mails it.
tools/tuit_sync.py: _rss_backfill returns (skipped, exhausted); exhausting the page cap without overlap logs WARNING and exits 1 so cron_rss.sh mails it

TODO-341: WTRF board walk: 3 publicly-posted recordings are lb_private locally
Priority: Medium
Status: Done
Added: 2026-09-08
Closed: 2026-09-08
Description: The 2026-09-08 board walk refused LB-6582, LB-9226 and LB-13594 with 'not seedable (lb_private)', yet all three have public WTRF topics (61694, 61692, 61693) with .torrent attachments. Either lb_status is stale for these three or the posts predate a status change; a wider sweep of board topics against lb_status would show how common it is. Until then the walk refuses them every run (recorded as not_seeded, so they are not retried).
Not a data problem: a private lb_status is the right answer for forum posting but not for seeding a post that already exists on WTRF. SeedOptions.allow_private (2026-09-08) exempts the WTRF paths; all three recordings now seed as partial overlays.

TODO-331: Re-run tapematch for 1993-08-28 — its verdict was computed from the BUG-327 inflated LB-07173 source
Priority: Medium
Status: Done
Added: 2026-09-01
Closed: 2026-09-03
Description: Run data/tapematch/runs/20260821_184430_1993-08-28 ingested LB-07173 at 25 tracks / 3:27:33 (both passes of the show concatenated) and was flagged [INFLATED], which corrupts correlation and clustering for the whole date. BUG-327 is fixed in ingest.list_tracks, so a fresh session for 1993-08-28 will now ingest 11 tracks / ~1:32 and produce a trustworthy verdict. Separately worth analysing the nested 'bd1993-08-28-LB-7173_Milwaukee (REMASTERED)_fixed' pass as its own source by pointing a run at that subfolder.
Re-ran 1993-08-28 on the BUG-327-fixed ingest (run 20260903_201840): LB-07173 comes in at 11 tracks / 1:28:39 instead of 25 / 3:27:33, and the verdict changes from 3 families to 2. LB-05903/LB-07173 read corr 1.000 with identical lineage figures because they are the same files — all 11 tracks are MD5-identical on disk (bd1993-08-28-d1t01.flac and d1/Track01.flac both adecbee5ae247b4f2619fc5bbb4e3358), so the merge needs no inference. That also makes LB-07173's curator claim ('different recording than LB-5903') false for the audio actually in its outer pass; the curator was describing the remaster, which lives only in the nested subfolder. analysis.md written, families synced to the app DB. The nested remaster was analysed separately as the TODO asked (package CLI, no DB write): it is 11 tracks / 1:26:24, reads corr 0.002 at ratio confidence 1.4 (speed unresolved) and fingerprint Dice 0.375 under the 0.40 staircase bar, so it is unresolved and needs a listen rather than a verdict. Noted in the analysis: that subfolder holds duplicate patched tracks (bd1993-08-28d1.fix/ and d1/fix/ both carry Track08.fix) which inflate it to 14 tracks / 1:55:34 unless excluded — the BUG-327 hazard one level down.

TODO-326: next_batch.py --newest-per-date can hand back a superseded run, producing contradictory analysis.md files for one date
Priority: Medium
Status: Done
Added: 2026-08-22
Closed: 2026-09-02
Description: Found 2026-08-22 while running three back-to-back tapematch batches. The flag is documented as 'consider only each date's most recent run' and is the stated way to skip superseded re-runs, but it does not do that. In tools/tapematch/next_batch.py ranked() (line ~115), by_date is built from eligible_dirs(), which already filters out any run dir that has an analysis.md. members[-1:] therefore selects the newest run *that is still pending*, not the newest run that exists. Once a date's newest run has been analysed, its older superseded runs become eligible again and --newest-per-date happily hands one back. Observed impact: batch 1 analysed the 2026-07-18 runs of 2008-09-01, 2009-08-04 and 2009-11-05, each correctly split into 2 families; batch 2 was then handed the older 2026-07-15 runs of those same three dates, whose stale clustering merges the pair at correlations 0.003-0.026, and the writer correctly flagged all three as needs-review. The result is two analysis.md files per date on disk reaching opposite verdicts, with nothing recording which one supersedes the other. Stored family data is NOT corrupted — backend.tapematch_sync reads the newest run per date, so the DB reflects the 07-18 clustering — but the on-disk analyses are now self-contradictory, and any later audit or training-set build that walks data/tapematch/runs will ingest both. Fix: under --newest-per-date, compute each date's newest run dir from ALL run dirs for that date, not from the eligible (pending) subset, and drop the date entirely if that newest run already has an analysis.md. Also worth deciding what to do with the three contradictory pairs already written — either delete the superseded 2026-07-15 analyses or mark them superseded in-file. Consider whether --stats should apply the same rule, since the eligible-dir count currently includes superseded runs that arguably should never be picked.
next_batch.py now computes each date's newest run from ALL run dirs (newest_run_dir_by_date) and drops the date when that run already has an analysis.md, so --newest-per-date can no longer hand back a superseded run; --stats excludes superseded dirs and reports their count. The three contradictory pairs (2008-09-01, 2009-08-04, 2009-11-05) got a SUPERSEDED banner on the older analysis.md rather than deletion. 5 tests in tests/test_next_batch.py.

TODO-329: Site mirror re-serialises every .html attachment, so its bytes can never match an uploader's file
Priority: Medium
Status: Done
Added: 2026-08-31
Closed: 2026-09-01
Description: Found 2026-08-31 while diagnosing why 585 TUIT recordings refused to seed. backend/site_crawler.py::_save decides by extension: is_rewritten_html(url) is True for anything ending .html, so those bodies are decoded and passed through html_utils.rewrite_links() before being written to data/site/files/. rewrite_links parses with BeautifulSoup and returns str(soup), which re-serialises the WHOLE document, not just the href/src it was meant to fix - bare attributes gain quotes, tags are lowercased and closed. On the LBF DigiFlawFinder attachments (tens of thousands of table cells like <td align=right width=7%>) that inflates the file 5-8 percent, so the mirrored copy is the wrong size and seed_overlay leaves it to the swarm. Measured over the 592 stalled overlays: 203 blocked by a sidecar size mismatch, 249 unresolved .html files. These attachments contain no server-absolute links at all, so the rewrite pass gains nothing and only breaks byte-identity. Note backend/scraper.py:440 already does it correctly (local_path.write_bytes(file_resp.content)) - the two fetch paths disagree and whichever reaches an attachment first wins. Fix: save attachments verbatim regardless of extension; restrict rewriting to the detail/index pages actually browsed via file://. Care needed - is_rewritten_html is documented as the mirror's single source of truth for hash provenance (rewritten files can never match body_sha256 of the raw body), so narrowing it touches checksum_provenance.py and any stored digests; existing mirrored .html attachments need a verbatim re-fetch to benefit. Workaround already shipped: the 2026-08-31 reseed pass used allow_partial_overlay so the missing sidecars download into the overlay, never the collection.
site_crawler.is_rewritten_html now returns False for anything under /files/, so an attachment is mirrored byte-for-byte whatever its extension and its on-disk bytes match the recorded body_sha256. tools/refetch_html_attachments.py repairs already-mirrored copies through site_crawler._save (no private copy of the save logic), skipping any row that already hashes correct. Repair pass complete: 14,147 .html attachments mirrored, 0 needing a re-fetch as of 2026-09-01. Tests in tests/test_site_mirror_verify.py.

TODO-327: Taper curation workbench at /taper-curation
Priority: High
Status: Done
Added: 2026-08-30
Closed: 2026-08-30
Description: New Flask-served console (backend/taper_curation.html + backend/taper_curation.py) that puts every taper opinion for an entry in one row: LB entry text, entry_lineage parse, taper_attributions + evidence, the TUIT tracker's uploader-declared handle (or 'not scraped'), the TapeMatch family with label/member count/family conf/best scored pair, and any sticky curator decision, alongside the full LB description with known aliases highlighted by verdict. Adds GET /api/tapers/curation (filters: state, confidence, conflict, taper, q, attributed, tuit, family, agreement), /api/tapers/curation/isolated (the excluded and unknown text populations), /api/tapers/curation/tapers (per-canonical rollup incl. TUIT tags) and /api/tapers/curation/text/<lb>. Writes reuse the existing curator-gated confirm/reject/unresolved, bulk and vocabulary routes so decisions stay logged in taper_decision_log. Built on the /taper-review foundation, which stays as the narrow conflict queue.
Shipped 2026-08-30. backend/taper_curation.py (read model, 20 tests in tests/test_taper_curation.py), backend/taper_curation.html (3 tabs: Workbench grid + detail pane, Isolated text, Tapers), four read routes in backend/app.py, page at /taper-curation. Verified against the live DB via Playwright: presets, keyboard nav, both other tabs, no console errors. Two behaviours worth remembering: TUIT placeholder text ('unknown', 'n/a', …) counts as no tag, and agreement() ignores vocabulary-barred names so gear text in entries.taper_name cannot fill the disagree queue.

TODO-323: Re-run the 44 tapematch dates whose sources were corrupted by BUG-326
Priority: High
Status: Done
Added: 2026-08-21
Closed: 2026-08-22
Description: BUG-326 (ingest counted the same track twice in dual-format and duplicated-subtree folders) is fixed, but every run produced before the fix used the doubled, track-interleaved stream for the affected source, so its correlations against every sibling are meaningless and its family placement cannot be trusted. Corpus scan (2026-08-21) over 13,067 concert folders under /mnt/DYLAN1/Concerts and /mnt/DYLAN2/Concerts found 50 affected folders — 44 with dual-format duplicate tracks (.flac+.wav, .shn+.wav) and 6 with a duplicated subtree — covering 52 LB numbers across 43 dates. 44 existing run dirs sit on one of those dates and 32 of them already carry a written analysis.md whose verdict may be wrong for the affected source. Worst offenders by duplicate count: LB-15179 and LB-15180 (1987-07-19, 36 dupes each), LB-13902 (1987-07-12, 34), LB-04086 (1990-07-09, 19), LB-10257 (2012-07-06, 19), LB-13393 (2018-04-07, 18), LB-11373 (1964 revisited, 18 .shn/.wav), LB-10250 (2012-07-03, 17). Duplicated-subtree cases: LB-08222, LB-11789, LB-03685, LB-04935 and the 2000-07-08 Riverport folder. The affected-folder list is reproducible from the scan; regenerate it rather than trusting a stale copy. Plan: re-run those dates, diff the new family assignments against the old, and re-write only the analysis.md files whose verdict actually changed. Note the overlap with TODO-318 and TODO-319 — some dates appear on both lists, and this fix should land before that polarity/over-merge review so it is not chasing artefacts of this bug.
Progress (2026-08-22): step 1 COMPLETE — all 43 affected dates re-run (tools/tapematch/bug326_rerun_queue.txt, every line marked done; data/tapematch/bug326_rerun.log ends 'Batch complete: 43 date(s) processed'), producing 43 new run dirs data/tapematch/runs/20260821_*. The scan that built the queue is now kept as tools/tapematch/bug326_scan.py (was a tools/_ throwaway) since this entry calls for regenerating the list rather than trusting a stale copy. REMAINING — step 2, the point of the task: diff the new family assignments against the pre-fix run for each date and re-write only the analysis.md files whose verdict actually changed. Not started. Note 26 of the 43 new dirs already carry an analysis.md (written fresh by the nightly /tapematch-batch cron, which does not diff against the superseded run), so their presence is NOT evidence step 2 was done; 17 have none.
Step 1 (re-run) completed 2026-08-21: all 43 affected dates reprocessed with the fixed ingest. Step 2 (verdict diff) completed 2026-08-22 with the new tools/tapematch/bug326_diff.py, which parses the CLUSTERS block of each post-fix run and its newest pre-fix predecessor and compares the LB partitions. Of the 43 dates: 33 SAME (family assignment identical after de-dup, so their existing analysis.md verdicts stand untouched — this is the finding that kept the rewrite scope small), 5 CHANGED, 4 NO-PRIOR (1965-06-01, 2001-08-15, 2014-10-18, 2014-10-28 had no earlier run to invalidate), 1 UNUSABLE (1991-06-21's pre-fix run was incomplete and has no CLUSTERS section, so there was no prior verdict to compare; its post-fix run IS complete and now carries no analysis.md, so /tapematch-batch will pick it up normally). Of the 5 CHANGED, 4 had a stale analysis.md and were rewritten: 1969-08-31 (LB-05444 split out of LB-05457+LB-07385, resolving that run's own open question about which LB owned the Family 2 correlation), 1989-06-21 (LB-02142 merged into LB-06976+LB-08351, 3 families -> 2, confirming the taper commentary the pre-fix run contradicted), 1990-11-10 (LB-08282 pulled into LB-01201+LB-01215, 6 -> 5, confirming one of the three 'same clapping wavs' claims the pre-fix run had dismissed), 2012-07-03 (Family 3 broke up, 5 -> 7, confirming the over-merge that run's analysis had already suspected across four separately-credited tapers). Each rewritten file keeps its original table as the record of what the pre-fix run said, restates the verdict as needs-review/superseded, and points at the post-fix run's analysis.md as authoritative. The 5th CHANGED date, 1981-06-29, needed no rewrite: it had no analysis.md on either side, and its change is NOT a de-dup effect (no source shrank; a new source LB-16657 entered the corpus between the two runs). recording_families/tapematch_family_meta already reflect the post-fix clustering (backend.tapematch_sync re-run 2026-08-22: 3,062 dates, 9,132 families, 12,035 recordings, 0 errors).

TODO-321: tapematch — investigate doubled-folder ingests inflating track counts and durations
Priority: Medium
Status: Done
Added: 2026-08-21
Closed: 2026-08-21
Description: Fifth 50-run batch (2026-08-21) surfaced a repeating shape: an LB's ingested track count and total duration are almost exactly 2x what its own info file states, which then trips report.md's [INFLATED] diagnostic and distorts every correlation involving it. Instances: LB-10250 (2012-07-03) ingested 34 tracks / 3:27 against a documented 17-track / 1:44 setlist; LB-03685 (1975-12-01) 108 tracks / 7:57 against ~54 tracks / 3:59 for its own confirmed-same family; LB-10257 (2012-07-06) 38 tracks / 3:38 against a stated 19 tracks / 1:50:36. Separately and probably related, LB-05444 and LB-05457 (1969-08-31) both resolve to one shared on-disk folder and were ingested as a single 40-track blob, so that run's match to LB-07385 cannot be attributed to either LB. Determine whether the duplication is on disk (the folder genuinely holds two copies, e.g. a flac and an mp3 tree, or a nested re-download) or in the ingest walk (same files enumerated twice via symlink, case-insensitive duplicate, or a subfolder recursion bug). If it is the ingest walk it is a real code defect and should be re-filed as a BUG. Per-date analysis.md files carry the specifics.
Investigated 2026-08-21: not an ingest-walk defect. The rglob walk is correct; the cause is that config audio_exts matches several formats at once with no de-duplication, so a folder holding the same show as both WAV and FLAC (LB-10250, LB-10257) counts every track twice, and a folder holding a duplicated subtree (LB-03685: CD 1..4 == D1..4, byte-identical MD5 manifests) counts the whole show twice. Re-filed as BUG-326 with the full mechanism, including the interleaving consequence the original TODO did not capture — _natural_key puts each .flac immediately before its matching .wav, so the concatenated stream repeats every track back to back and the source becomes unalignable rather than just long. LB-05444/LB-05457 is unrelated and not a defect: that source folder is deliberately named '1969-08-31 Isle of Wight (LB-05457 + LB-05444)', an intentional combined folder.

TODO-314: TUIT tracker integration — scraper, catalogue mirror, qBittorrent seeding
Priority: Medium
Status: Done
Added: 2026-08-19
Closed: 2026-08-19
Description: Scrape tangledupintorrents.org (private Bob Dylan tracker, 1,635 recordings) into tuit_recordings/tuit_downloads; fetch personalised torrents and seed from the existing collection via qBittorrent. backend/tuit_scraper.py + tools/tuit_sync.py.
Shipped: backend/tuit_scraper.py (login, /browse + /recordings parsers, torrent fetch, bencode root-name read), tuit_recordings/tuit_downloads tables + accessors, db.get_folders_for_lb(), tools/tuit_sync.py CLI with --fetch-torrents/--seed, 58 tests. Verified end to end: newest 5 recordings stored, LB-00707 torrent seeded from the collection at 99.7% (all audio matched). Not covered: the /forum, /wiki, /requests, /collages and /stats surfaces, and no backlog crawl of the remaining ~33 listing pages.

TODO-313: Master taper list curation on /taper-review
Priority: Medium
Status: Done
Added: 2026-08-17
Closed: 2026-08-17
Description: Canonical-keyed vocabulary curation, the counterpart to TODO-241's alias-keyed admin.
The page could add/remove aliases but not answer the questions a curator actually asks: is this
person a taper, and are these two names the same person. _NOT_TAPER was a code-level frozenset,
so the dolphinsmile-style call could not be made or reversed from the UI at all, and 32 of its 35
names were invisible because they are never alias values. Adds user_taper_flags (USER-tier
not_taper/is_taper overrides applied in reload_taper_aliases), list_taper_vocabulary /
set_taper_flag / clear_taper_flag / merge_tapers in backend/db.py, four routes under
/api/tapers/vocabulary, and a fourth 'Taper list' tab that retires the old collapsed alias
section. Tier decision: stays USER-tier for now; promoting curated vocabulary to MASTER so it
ships to other installs is deferred to a follow-up.
Shipped 2026-08-17. user_taper_flags
table (USER_TABLES, CHECK on action) applied in reload_taper_aliases after the _NOT_TAPER
subtraction, so an explicit local 'is_taper' always beats the shipped default. list_taper_vocabulary
groups the flat 431-alias table by canonical and unions in _NOT_TAPER + flagged names, because 32 of
the 35 exclusions (dolphinsmile among them) are never alias values and would otherwise be
un-curatable; it reports not_taper_origin so builtin-vs-local exclusions are distinguishable in the
UI. merge_tapers repoints user alias rows, writes overrides for builtin alias keys (the builtin table
is code), and carries taper_confirmations across — leaving those behind would point sticky MASTER
decisions at a dead canonical. Derived attributions are deliberately not rewritten; the response
returns attributions_pending and the UI offers a recompute. Four routes added (read open, three
writes curator-gated). Fourth 'Taper list' tab with search over canonical AND aliases, six filters,
per-row curate panel (alias add/remove, not-a-taper toggle, reset-to-default, merge/rename) and a
new-taper action; the old collapsed alias section retired into it. Verified: 22 tests in
tests/test_taper_aliases.py, full suite 1361 green; live round-trip of create -> add alias ->
not_taper -> is_taper -> clear -> merge against the running backend, all probe rows removed and
user_taper_aliases back to its 145-row baseline; headless Chromium at 1280px and 390px, 331 rows,
no overflow, no JS errors. Deferred: promoting curated vocabulary to MASTER tier.

TODO-312: Taper attribution curation console at /taper-review
Priority: High
Status: Done
Added: 2026-08-17
Closed: 2026-08-17
Description: Turn the conflict-only /taper-review queue into the full curation console. The page could
only reach the ~96-row mention-conflict slice; the other ~8,550 attributions (273 handles) had no
review surface, no grouped view, no search and no decision history. Adds: taper_decision_log
(USER-tier audit trail with prev_action/prev_taper, making decisions revertible without a
recompute); list_review_rows/taper_rollup/list_decisions/revert_decision in
backend/taper_attribution.py; five routes (GET /api/tapers/review, /api/tapers/review/tapers,
/api/tapers/decisions; POST /api/tapers/attributions/bulk, /api/tapers/decisions/<id>/revert);
and a three-tab rewrite of backend/taper_review.html (Queue / Entries / Tapers) with facet chips,
search, pagination, multi-select bulk confirm/reject/unresolved, per-row evidence + history +
revert, hash-linkable views, and a wholesale curator gate.
Shipped 2026-08-17. Backend: taper_decision_log
table (USER_TABLES, idempotent DDL + idx_taper_declog_lb); _log_decision() wired into confirm/reject/
mark_unresolved inside their existing transactions so CLI callers are logged too; revert_decision()
replays prev_action/prev_taper (and, for a first-ever decision, drops both the confirmation and the
derived row, returning needs_recompute:true); list_review_rows/_review_counts/taper_rollup/
list_decisions. entries.date_str is M/D/YY, which sorts and MIN/MAXes wrong as text, so date sort and
the rollup span go through a SQL rewrite to YYYY-MM-DD (two-digit year pivots at 40). Five routes
added, reads open and writes curator-gated, matching the existing taper routes. Page rewritten as a
three-tab console. Verified: 40 tests in tests/test_taper_attribution.py (full suite 1313 green);
migration idempotent against the 1.25 GB production DB with integrity ok and row counts unchanged;
route totals match direct SQL (8,566 undecided, 8,062 unattributed, 273 handles, 96-row mention queue
identical to the old endpoint); end-to-end bulk confirm -> history -> revert round-trip returned
taper_confirmations to its 109-row baseline; headless-Chromium pass over all three tabs, the taper
drill-down and the bulk bar with zero JS errors. Note: a full taper_attribution.recompute() was run
during verification, moving the derived table 8,641 -> 8,646 rows and 131 -> 136 conflicts (it is
USER-tier and rebuilt wholesale by design).

TODO-273: tapematch — characterize the 1,822 curator-contradicted pairs (what class are they?)
Priority: Medium
Status: Done
Added: 2026-07-27
Rescoped: 2026-07-27 (same day) — the original scope was segment-level overlap rescue, which is
  a DUPLICATE of TODO-185, cancelled 2026-06-25 after three falsify-first pilots. Do not rebuild
  it. See TODO_DONE.md TODO-185 + BASELINE.md "Task 8 results" (line 388) for the full negative
  result. In particular the exact approach this task originally proposed -- best contiguous run
  over 60s residual_corr windows via secondary_corr_pair(return_raw=True) -- was already built
  (calibrate_contig_run.py) and returned longest-run = 0 windows at EVERY threshold
  (0.20/0.25/0.30/0.40) for positives AND the negative control, at both +-10s and +-120s lag
  search. Approaches 2 and 3 (HF-band and 200-4kHz windowed landmark fingerprinting) also failed,
  the latter dying in cross-validation when confirmed-distinct same-show pairs scored 0.235-0.301
  against a claimed-positive range of 0.194-0.244. Root cause recorded there: a few seconds of
  shared crowd noise cannot be separated from same-show musical content at 20s window granularity
  without onset-aligned sub-second event matching or a fundamentally different signal.

WHAT IS ACTUALLY STILL OPEN. TODO-185 characterized ONE date (1991-11-05 Madison) plus two
cross-validation dates. The claim that the whole contradicted-claim corpus is that same
patchwork/clapping-wav class was an inference from that single worked example -- it has never been
measured. The population is 1,822 pairs across 939 dates:
  SELECT concert_date, lb_a, lb_b FROM latest_pairs
  WHERE lb_says_same=1 AND tapematch_verdict='different_family' AND lb_a != lb_b
(tools/tapematch/observations.db). Earlier notes citing "~37 contradicted" described only the
Jun-22 analysis batch, not the corpus.

TASK: classify those 1,822 pairs into failure classes before proposing any new matcher. This is
metadata + curator-text work, NOT an audio campaign -- cheap, and it decides whether anything
further is worth building. Candidate classes to bucket into:
  - LABEL NOISE: curator text asserts same-source but is wrong, or the "same as" phrasing was
    mis-parsed into lb_says_same=1. TODO-201 already flags 265 pairs with objective label-noise
    markers (explicit "different recording" text, speed-corrected duration ratio >15% off unity);
    those markers should be run across all 1,822, not just the frozen set.
  - LB-NUMBER COLLISION: BUG-277 -- a cross-referenced LB tag in a folder name shadows the
    folder's own number, so pair rows can be attributed to the wrong entry entirely.
  - SEGMENT/PATCHWORK: the TODO-185 class. Known unrescuable with current signals. Measure how
    big it actually is; if it is a small minority, the corpus-scale framing was wrong.
  - WHOLE-RECORDING ALIGNMENT FAILURE: staircase/heavy-drift pairs where the anchor/lag aligner
    never locks. This is TODO-204's territory and is NOT falsified by TODO-185 (different failure
    mode, and 204 confirms via residual corr -- the signal 185 showed remains trustworthy; it was
    the Dice/fingerprint statistics that failed).
Deliverable: a bucket census with counts + a handful of worked examples per bucket, written to
tools/tapematch/ as a report. Only after that does a new matcher proposal make sense.

CENSUS DONE 2026-07-27 — tools/tapematch/census_contradicted.py, report at
tools/tapematch/CONTRADICTED_CENSUS.md (metadata only, no audio, cheap to re-run).
Priority-ordered buckets over all 1,822 pairs / 939 dates:
    alignment_failure   806 (44.2%)   [marker hits 1,269 = 69.6%]
    unexplained         377 (20.7%)
    duration_mismatch   316 (17.3%)   [marker 381 = 20.9%]
    label_contradiction 308 (16.9%)   [marker 309 = 17.0%]
    lb_collision         10 ( 0.5%)   [BUG-277]
    segment_patchwork     5 ( 0.3%)   [marker 52 = 2.9%]
FINDINGS:
  1. The patchwork/segment class -- the thing TODO-185 was built for and this task was
     originally scoped around -- is **~52 pairs (2.9%)**, not the corpus. TODO-185 was
     cancelled correctly, and it killed something that was never the main problem. The
     corpus-scale framing in the original TODO-273 description was wrong by ~35x.
  2. ALIGNMENT FAILURE IS THE PLURALITY at 44-70% depending on exclusive-vs-marker
     counting: at least one side is speed-unknown / staircase/splice, so the ratio
     estimator never locked and the pair was routed to the fingerprint path. This is
     TODO-204's failure mode, and it makes 204 substantially more interesting than its
     own 11-pair band suggested. Whatever fixes ratio-lock on these sources is the
     highest-leverage tapematch work available.
  3. LABEL NOISE IS REAL AND MEASURABLE: 309 pairs assert same-source in text that ALSO
     contains explicit "different recording"/"not the same" language, and 381 have
     speed-corrected durations differing >15%. Both are TODO-201's markers, applied
     corpus-wide here for the first time instead of to the 265-pair frozen set. Combined
     exclusive share 624 pairs (34.2%) -- i.e. a third of the "contradictions" look like
     the curator label being wrong or mis-parsed, not tapematch failing.
  4. CURATOR EVIDENCE STANDARD (the unexpected one). Most same-source claims rest on one
     stock formula: "same recording as LB-NNNN based on same clapping wavs at end of
     dXtY" -- a single localised waveform comparison. It appears in 0.0% of pairs the
     curator is silent on and 0.9% of explicit-different pairs, so it is purely a
     same-claim justification; but it appears in 54.7% of contradicted claims vs 39.7% of
     confirmed ones. Claims justified this way are confirmed 41.9% of the time (719/1,716)
     vs 56.9% (1,090/1,915) for claims justified any other way. The heuristic is
     measurably weaker but is NOT noise. Note this is also exactly the signal BASELINE.md
     Task 8 approach 3 proved unusable machine-side (same-show different-source pairs
     score 0.235-0.301 on clap-band fingerprinting, overlapping claimed positives) -- so
     the curator is leaning hardest on the one cue tapematch provably cannot verify.
  5. corr is <0.05 for 1,700 of 1,822 (93.3%) and never reaches 0.40. Whatever these
     pairs are, no current signal puts them near a merge bar.
NEXT: (a) the 624 label-noise-marked pairs are curator-review work, not matcher work --
they belong with TODO-201, which should be widened from its 265-pair frozen set to this
population; (b) the 806 alignment-failure pairs are the real matcher target and should
drive the TODO-204 decision; (c) the 377 unexplained need a second pass with a different
discriminator before anything is concluded about them.

ITEM (c) DONE 2026-07-27 — tools/tapematch/emb_second_pass.py, report at
tools/tapematch/CONTRADICTED_EMB_SECOND_PASS.md. Second discriminator = the nmfp
embedding (emb_score / emb_score_global), the one persisted audio signal the census
did not use and the only one with a calibrated production bar behind it
(addon_links.rule_d, t_emb 0.75 both-convention). corr was unusable inside the corpus
(<0.05 for 93.3%) and fp_score is NULL for 351 of the 377. Tiers, all 1,822 pairs:
    A rule_d-qualifying    46 ( 2.5%)   clears the SHIPPED merge bar, stored different
    B elevated             69 ( 3.8%)   above control p95 (0.649), below the bar
    C control-like      1,655 (90.8%)
    no_emb                 52 ( 2.9%)
FINDINGS:
  6. THE 377 UNEXPLAINED ARE NOT A HIDDEN FAILURE CLASS. 333 of 377 (88.3%) sit in
     the curator-silent negative-control emb band. Combined with the census (clean on
     every metadata axis: both sides speed-locked, duration ratio within 15%, no
     disclaimer text, no LB-tag collision) the economical reading is curator label
     noise with no textual marker -- the claim is wrong or was mis-parsed and the
     recordings really are different. Caveat stated in the report: the embedding
     recalls only 59% of confirmed pairs at that floor, so tier C is absence of
     evidence, not proof of difference. What it does establish is that no persisted
     signal puts them near a merge bar. No new matcher is justified by this
     population; item (c) is answered, not deferred.
  7. THE CONTRADICTED CORPUS TRACKS THE NEGATIVE CONTROL. emb quartiles for the 1,822
     (p25 0.132 / med 0.212 / p75 0.362) are indistinguishable from the 15,310
     curator-silent different pairs (0.128 / 0.220 / 0.325), against confirmed
     same-source at 0.467 / 0.909 / 0.975. This reframes the whole corpus: on the one
     audio signal with a calibrated bar, most "contradictions" look like the curator
     being wrong, not tapematch failing. Consistent with census finding 3 (34.2%
     carry objective label-noise markers) and finding 5.
  8. BUG-278 FOUND -- rule_d has never fired in a live session. cli.py's
     _pair_metrics() omits emb_score/emb_score_global from the dict passed to
     verdict.pair_links, so _rule_d_emb_both abstains on every pair; emb_live only
     populates the columns from _log_to_obs_db(), after clustering. So tier A is 46
     STALE VERDICTS, not a matcher gap -- the rule that merges them shipped 2026-07-04.
     Transitive corpus effect if wired: 58 curator-claimed + 80 curator-silent pairs
     flip to same_family across 80 dates. The 80 silent flips are why this is filed as
     a bug to be scoped rather than patched here -- rule_d's zero-new-FP proof covers
     the 2,245-pair frozen sets only.
REMAINING: (a) and (b) above are unchanged and belong to TODO-201 and TODO-204
respectively. Note finding 8 lands on (b): 34 of the 46 tier-A pairs are in the
alignment_failure bucket, so BUG-278 recovers a slice of TODO-204's target population
for free, and TODO-204 should be re-scoped only after BUG-278 is decided.
Closed: 2026-08-17
Description: Census + item(c) both complete. Full 1,822-pair corpus bucketed (44.2% alignment_failure -> TODO-204, 34.2% label-noise markers -> TODO-201, patchwork only 2.9% confirming TODO-185's cancellation was correct). Item (c)'s 377 unexplained pairs resolved via emb second pass: 90% sit in the negative-control band, not a hidden failure class. Surfaced BUG-278 (rule_d dead live) as a byproduct, now also closed. Remaining work belongs to TODO-201 and TODO-204, not this task.

TODO-304: Translate the coverage-award screen strings (de/fr/es/it/nl)
Priority: Medium
Status: Done
Added: 2026-08-12
Closed: 2026-08-17
Description: The 'Complete against LB' coverage screen and its About-dialog entry row added ~60 keys to gui_next/src/renderer/src/locales/en.json; the other five locales are untranslated. Run /gui-next-i18n.
Ran /gui-next-i18n: de/fr/es/it/nl translated for the coverage screen and the new ledger/sync keys (10,508 DeepL chars). Remaining still-English values are cognates/proper nouns.

TODO-305: Coverage award: build the /lbdir/ledger and /lbdir/sync routes
Priority: Low
Status: Done
Added: 2026-08-12
Closed: 2026-08-17
Description: instructions/design_handoff_lb_coverage_award/README.md section 1 specifies four routes. /about/coverage and its certificate modal shipped 2026-08-12; the full per-entry ledger (/lbdir/ledger) and the LB snapshot-sync history (/lbdir/sync) are not built and the shipped screen has no entry points to them. Spec stays in instructions/ until these land.
Built: GET /api/lb/coverage/ledger + GET /api/lb/snapshots (backend/lb_coverage.py), lb_snapshot_history written on master import (backend/db.py), and the two gui_next screens at /lbdir/ledger and /lbdir/sync, wired from the coverage screen's actions. Spec bundle can leave instructions/ now.

TODO-311: Ranker scan must never re-measure a folder that already has metrics
Priority: High
Status: Done
Added: 2026-08-16
Closed: 2026-08-16
Description: A scoring-only config change (one polarity value) made plan_scan fork a new scan_id, orphaning 16,099 measured LBs and queuing a full corpus re-scan; the freshness pill also counted raw my_collection under MAX(scan_id) (16,496) against a real plan of 14,558. Split extraction-relevant config from scoring-only config, reuse/adopt metrics across scans sharing an extraction key, and count the backlog with the planner's own code.
Fixed: concert_ranker/config.py extraction_fingerprint() (SCORING_ONLY_FIELDS = polarity, family_weights); quality_scans.extraction_key + repo.reusable_scan_id/adopt_metrics; plan_scan appends to the richest same-key scan and adopts stranded rows; refresh.py ranker steps count via backlog_fn. Live: pending 16,496 -> 454, active scan 18 (16,099 rows) reused.

TODO-309: Wire up the olof chronicle parser (no registry step runs it)
Priority: Low
Status: Done
Added: 2026-08-16
Closed: 2026-08-16
Description: Found during TODO-308 (2026-08-16). backend/olof_chronicle_parser.py exists with its own run_parse() writing olof_chronicle/olof_new_tapes/olof_events, but nothing calls it: no Flask route, no refresh.STEPS entry, no tool. Chronicle pages are fetched by olof_fetch and then parsed by nothing. Phase 3 scoped olof_parse's backlog_sql to corpus='dsn' to stop a permanently-stale backlog (see the 2026-08-16 CHANGELOG entry), which is correct for the step that exists but leaves chronicle pages with no freshness signal at all. Options: add an olof_chronicle_parse step + POST /api/olof/chronicle_parse and register it in refresh.STEPS/EXECUTORS, or decide chronicles are deliberately unparsed and record that. Note chronologies.htm (the year index) has no year, so the chronicle parser cannot take it either way.
Added the olof_chronicle_parse registry step (backend/refresh.py) + inproc executor (backend/refresh_exec.py) + POST /api/olof/chronicle_parse (backend/app.py), backlog scoped to corpus='chronicle' AND year IS NOT NULL so the yearless chronologies.htm index cannot pin it at 1. song_index gains it as an upstream. Verified live.

TODO-310: Pipeline refresh Phase 4: human review queues as first-class blockers
Priority: Medium
Status: Done
Added: 2026-08-16
Closed: 2026-08-16
Description: Spec: instructions/PIPELINE_REFRESH_PHASE4.md. backend/queues.py registry of the four human review queues, per-step attention + queues in /api/refresh/status, chain advisories, GET /api/refresh/queues, queue panel on DataFreshnessCard, nav badges, /library?view= deep link.
Shipped 2026-08-16 in 4446f413 (backend + tests + CLI) and 630c5cd8 (GUI + locales). Verified live: 129/242/0/3057 match the spec's measured table; no step state changed. Deliberately left open: nothing is incremental (inventory D4), 15 manual steps unchained.

TODO-308: Pipeline refresh Phase 3: chained execution in dependency order
Priority: Medium
Status: Done
Added: 2026-08-16
Closed: 2026-08-16
Description: Spec: archive/specs/PIPELINE_REFRESH_PHASE3.md (written 2026-08-16, decisions signed off by tj). Adds backend/refresh_exec.py (StepExecutor registry + plan_chain + run_chain_claimed), the refresh_chain_runs table, POST /api/olof/parse + /api/bobserve/parse, five /api/refresh/chain/* routes, a refresh_chain activity adapter, and chain buttons + preview dialog on the Home freshness card. Two scopes: per-step unblock and per-trigger. Sequential, one chain at a time; very_slow/human_gate steps opt-in; 15 of 24 steps stay 'manual' with a reason string. Land the planner half (plan_chain + tools/refresh_status.py --chain) as its own commit before any execution code. Phase 4 (human-queue blockers, inventory D5) remains unspec'd.
Shipped 2026-08-16. backend/refresh_exec.py (registry + plan_chain + run_chain_claimed), refresh_chain_runs table, 2 parser routes + 5 chain routes, refresh_chain activity adapter, freshness-card chain buttons + preview dialog, tools/refresh_status.py --chain, locales in all 6 languages. Also fixed a pre-existing Phase 1 signal bug: olof_parse's backlog_sql counted chronicle pages the DSN parser never touches, pinning it permanently stale. Verified live on the real DB: chain ran olof_parse end-to-end (chain + step run records), a second run noop'd in <3s, T3 planned olof_parse -> song_index -> geocode. 1,294 backend tests pass; gui-check PASS; visual verification PASS in Electron. Phase 4 (human-queue blockers, inventory D5) remains unspec'd.

TODO-307: About dialog: Options tab to hide sidebar nav items
Priority: Medium
Status: Done
Added: 2026-08-13
Closed: 2026-08-13
Description: Add a 5th About-dialog tab listing every sidebar nav item (grouped/ordered as in the sidebar) with checkboxes to show/hide each from the left panel, for decluttering.
Shipped: AboutDialog Options tab + lib/navVisibilityStore.ts (zustand persist, key lbb-nav-visibility); AppShell Sidebar filters NAV_GROUPS by hidden set and auto-hides an empty group header. Home stays mandatory (not offered). Verified via /gui-check + /verify screenshots.

TODO-306: Pipeline refresh Phase 2: make the CLI-only steps runnable + add version signals
Priority: High
Status: Done
Added: 2026-08-12
Closed: 2026-08-13
Description: Follow-on to the Phase 1 freshness planner (backend/refresh.py, archive/specs/PIPELINE_REFRESH_PHASE1.md). Phase 2 is the first phase that writes: (a) wrap the four out-of-app roots-of-record — olof fetch, bobserve fetch, concert_ranker scan/rerank — behind routes so the freshness card's copyable CLI strings become buttons; (b) add the 'version' signal from spec 1c (hash of _KNOWN_TAPER_ALIASES and concert_ranker/config.py constants, stored in meta) so config-only changes stop reporting as unknown; (c) add refresh_step_runs at that point, since the newly wrapped steps are the first ones that genuinely need run-records. Phase 3 chains steps in dependency order; Phase 4 gives human queues (taper conflicts, fingerprint suggestions, TapeMatch judgments) first-class blocker treatment.
Shipped: JobState/config_version/ranker_jobs new modules; 8 new routes; olof/bobserve fetcher retrofit; refresh.py version+run-record signals; activity.py 3 adapters; DataFreshnessCard Run/Stop buttons; full test coverage; see CHANGELOG 2026-08-13.

TODO-274: gui_next — Topbar retired (breadcrumbs + global search removed from AppShell)
Priority: Low
Status: Done
Added: 2026-07-27
Closed: 2026-08-06
Description: Reverses the TODO-179 won't-do (2026-07-14), whose closure note said to re-file if the vertical-space itch returned. It returned: the Topbar component was removed in a session that ended without bookkeeping, and this task records the change retroactively.

Change as found in the working tree: gui_next/src/renderer/src/components/AppShell.tsx -145 lines, removing the Topbar component (52px header) and its deriveCrumbs() helper, i.e. the breadcrumb trail, the per-screen actions slot, and the global search field. The appShell.search locale key was removed from all six locale files (en/de/fr/es/it/nl), which remain at 1,725 keys each -- parity intact, and no /gui-next-i18n run is needed since this was a key removal, not an addition.

Verified 2026-07-27 before committing: no dangling references to Topbar, deriveCrumbs, or appShell.search anywhere under gui_next/src; gui-check PASS (node types 0 errors, renderer types 0 errors, production build clean).

OPEN QUESTION FOR TJ -- TODO-179 explicitly required 'a concrete decision on where breadcrumbs/per-screen actions move' BEFORE removal, and that decision is not recorded anywhere. The removal appears deliberate and is self-consistent, but two affordances are simply gone rather than relocated: (1) the breadcrumb trail, which was the only visible indicator of nesting depth for screens reached via drill-down; (2) the global search field ('Find LB#, folder, location...'), which had no other entry point in the shell. If either is meant to reappear inside individual screen headers, that work is not done. Close this task if the loss is intended; otherwise it is the tracking item for relocating them.

Status left Open deliberately -- the code change is shipped, the design decision is not.
Won't-do: breadcrumbs and global search not wanted back; removal is intentional and final. No relocation work needed.

TODO-297: file_integrity: reconcile moved/renamed files by hash instead of missing+new
Priority: Medium
Status: Done
Added: 2026-08-05
Closed: 2026-08-06
Description: backend/file_integrity.py's scan_mount() has no move detection: nothing in the app's move/rename code paths (backend/filer.py) touches file_inventory, so relocating a file inside the app (or on disk) makes the old rel_path show up as 'missing' and the destination gets rehashed as a brand-new row on the next index scan, even though it's byte-identical content. Confirmed live on 2026-08-05: of 1,443 rows flagged missing on DYLAN1 after an index run, 23 had an exact xxh3 match already sitting under a different rel_path/mount (a 2021 short-clips folder reorg onto DYLAN3) but were never relinked -- both the stale missing row and the pre-existing ok row for the same content coexist. Fix: before declaring a file missing in scan_mount's missing-sweep, check whether its xxh3 already has an 'ok' row elsewhere in file_inventory (any mount); if so, treat it as moved -- drop/relabel the old row and skip rehashing the new one.
Fixed: scan_mount's missing-sweep now batch-checks each candidate's xxh3 against other 'ok' file_inventory rows (idx_finv_xxh3_ok) before flagging missing. A match elsewhere drops the stale row (files_moved) instead of leaving a missing+new pair. Upserts are force-flushed before the sweep query so same-scan destinations are visible. Verified with a live simulated move (old row dropped, destination stays ok, files_missing=0).

TODO-301: checksum-audit: decide whether 'uncorrected'/'corrected' belong in the suspect-source regex
Priority: Low
Status: Done
Added: 2026-08-06
Closed: 2026-08-06
Description: Found while reviewing the TODO-300 report (2026-08-06). LB-08638's uploader manifest is named LBF-08638-uncorrected-bd-19960417-Burlington.md5.txt -- the filename says its own values are the pre-fix ones, so the 6 'receipt_fault' rows it produces are really 'Jeff shipped the corrected files', not 'Jeff received a damaged transfer'. _SUSPECT_RE in backend/checksum_provenance.py matches bad/old/wrong/orig/prev/broken/corrupt/obsolete/superseded/unfixed/incorrect/error but not uncorrected or corrected. Adding 'uncorrected' would downgrade those to medium confidence; 'corrected' is the inverse signal (the source is the good one) and arguably deserves an upgrade rather than a downgrade, so it is not a one-line regex change. Grep the mirror for both words to size the effect before deciding.
Won't-do: uncorrected only appears in 2 files (1 LB, the TODO-300 case already reported); corrected spans 97 files/40 LBs and would need asymmetric upgrade logic tj judged not worth building. Sized via grep of data/site/files/ 2026-08-06.

TODO-302: checksum-audit: split receipt faults by audio impact, and harvest uploader sidecars from collection folders
Priority: Medium
Status: Done
Added: 2026-08-06
Closed: 2026-08-06
Description: Two gaps exposed by running LB-15933 (the entry TODO-296 was opened on) through the verify/lookup/lbdir pipeline. (1) The mirror is not complete evidence: LB-15933's site attachment is FFP-only, so the uploader's MD5 -- which is the value that actually disagrees -- exists nowhere in data/site/files/, only in the .md5 sidecar inside the collection folder. A mirror-only audit structurally cannot see this class of finding. Add collection-folder sidecars as a source (excluding app-written *_mychecksums_* and lbdir*.txt copies). (2) receipt_fault conflated two very different things: an MD5-only disagreement whose FFP agrees means the audio is bit-identical and only the container was retagged, not that the file arrived damaged. Split it in the report.
Shipped 2026-08-06. (1) backend/checksum_provenance.py: classify_collection_source() + iter_collection_sources() read uploader .ffp/.md5/.st5 sidecars from my_collection folders (skipping app-written *_mychecksums_* and lbdir*.txt), recorded with source_kind='collection'; run_audit(include_collection=True) / lb checksum-audit --include-collection. Offline folders are skipped quietly so an unmounted drive never reads as absence of evidence. (2) tools/checksum_dispute_report.py: split_receipt_verdicts() replaces receipt_fault with audio_differs (FFP moved -> different/damaged audio), retag (MD5-only with an agreeing FFP -> identical audio, rewritten container) and receipt_unknown (no FFP to decide). Full run: 84,157 sources (21,973 from collection folders) -> 570 isolated mismatches, 312 findings across 93 LBs: 191 db_error, 13 audio_differs, 27 retag, 9 receipt_unknown, 72 lbdir_only; 49 findings visible only via collection sidecars. LB-15933 d1t14 -- the case TODO-296 was opened on and which the mirror-only audit could not see -- is now detected at high confidence and correctly classified 'retag' (uploader MD5 b54789c5 vs DB/lbdir 5840da36, FFP c8d16745 agreeing everywhere). 55 tests pass.

TODO-300: Judge checksum sources against both the DB and Jeff's lbdir manifest
Priority: Medium
Status: Done
Added: 2026-08-06
Closed: 2026-08-06
Description: Follow-up to TODO-296. The audit had a single reference (the checksums table) and could only ask 'is the DB value wrong?'. Jeff generates his own checksums from the folder after downloading it rather than transcribing the uploader's, so the lbdir manifest is an independent witness to a second question: did Jeff receive the fileset exactly as the uploader published it? Add a Reference abstraction with db and lbdir loaders, run every source past both, and record reference_kind/reference_checksum/reference_file/displaced_to. Ship an HTML report that pairs the two references per track to derive the culprit (db_error / receipt_fault / lbdir_only).
Shipped 2026-08-06. backend/checksum_provenance.py: Reference class + load_db_reference()/load_lbdir_reference(); run_audit() stores one row per reference; kind is now structural (isolated_mismatch | set_divergence) with reference_kind carrying which reference; new displaced_to column names a track already holding the source's value under another name. lookup_checksums()'s rescue path filters to reference_kind='db' so API/GUI behaviour is unchanged. tools/checksum_dispute_report.py renders .debug/checksum_disputes.html. Live: 62,184 sources in 30s -> 454 isolated mismatches (187 high/99 medium vs the DB, reproducing the prior audit; 147 high/19 medium vs the lbdir on 39 LBs), paired into 289 findings across 78 LBs: 180 db_error, 38 receipt_fault, 71 lbdir_only, 159 with an orphan value. 36 tests pass.

TODO-296: db — detect/document LB-database checksums that don't match the original uploader's checksum file
Priority: Medium
Status: Done
Added: 2026-08-04
Closed: 2026-08-05
Description: Found by inspection: LB-15933 d1t14's checksum stored in the LB database does not match the checksum the original uploader provided for that fileset (i.e. the DB value was corrupted/mistyped/wrongly-sourced at some point, independent of whether the audio file itself is fine). This is a distinct failure mode from a user's local file mismatching the DB — here the DB's own reference value is wrong relative to its own provenance. Need: (1) a way to flag/annotate specific LB entries+files as "DB checksum known bad / disputed" so lookups against them don't silently report false mismatches to users, and (2) ideally a detection pass that cross-checks stored checksums against original uploader-provided checksum files (FFP/MD5/ST5) where those source files are still available, to find other instances of this. Start by cataloguing how many such source checksum files exist and whether provenance per-entry is already tracked anywhere in the schema.
Shipped backend/checksum_provenance.py: classifies every LBF-* attachment in data/site/files/ as a checksum source (lbdir vs uploader, self vs xref, suspect-name detection), re-parses it with parse_lbdir_file, and compares against the checksums table by (lb, basename, chk_type). Isolated disagreements (source agrees on >=3 rows, disagrees on <=25%) are recorded as kind=db_mismatch — the corrupted-DB-value signature; whole-set disagreements are recorded as kind=set_divergence (a different version filed under the same LB) and never presented as DB errors. New MASTER table checksum_disputes holds the findings plus a curator verdict (open/confirmed/dismissed) that survives re-running the audit. lookup_checksums() now indexes source_checksum, so a NOT FOUND explained by a known-bad DB value comes back annotated with dispute{lb_number, db_checksum, source_file, confidence}. CLI: lb checksum-audit [--lb N] [--list] [--all] [--include-lbdir]; routes GET /api/checksum-disputes and PUT /api/checksum-disputes/<id>. Catalogue: 98,718 attachments over 15,205 LBs; 34,502 non-lbdir files carry 744k hash rows over 14,357 LBs; provenance was not tracked anywhere in the schema before this. First full pass (8s over 62,184 files): 287 db_mismatch rows (188 high / 99 medium) and 9,627 set_divergence rows; 78 of the high-confidence source values are absent from checksums entirely, so those users currently get a bare NOT FOUND on a good file. LB-15933 itself produced no dispute — its lbdir manifest, its .ffp attachment and the DB all agree on d1t14, so that report needs a source outside the mirror. Triage of the 188 findings and GUI surfacing left to TODO-299.

TODO-276: tapematch — re-run the 7 BUG-277 self-pair dates to clear the stale wrong-LB rows
Priority: Medium
Status: Done
Added: 2026-07-29
Closed: 2026-07-31
Description: BUG-277 (fixed 2026-07-29, commit 89ca6e39) stopped NEW runs from resolving two distinct folders to the same LB number, but the rows already written under the old first-match regex are still in observations.db and the app DB. The 7 affected dates: 1989-07-16/LB-2204, 1988-06-07/2564, 1988-06-25/6295, 1988-07-20/1475, 1988-09-11/2585, 1988-09-23/3164, 1993-06-19/1929. Their pair/family rows are attributed to the WRONG LB entry, so recording_families membership for those sources is incorrect; two of the 7 have corr ~0.003, i.e. genuinely different recordings collapsed onto one LB number.

Work: re-run each date (live tapematch session) and re-sync families to the app DB. Deferred out of the fix session because live sessions must not run concurrently with the nightly cron -- schedule this when the cron is idle.

Watch item: 1993-06-19 (LB-1929/LB-2072) cannot be resolved from the folder name at all -- both numbers appear ambiguously positioned -- so it depends entirely on the DB-authoritative name_to_lb path. If that path misses, the new _assert_no_self_pair() guard will ABORT the run rather than write a bad row. Expect that date to fail loudly if the DB map does not cover both folders; resolving it may need a manual folder rename or a name_to_lb correction first.
Done 2026-07-31. All 7 dates re-run live (34 min, all exit 0) with the BUG-277 fix in place, then re-synced. observations.db: new runs carry 0 self-pairs; 1993-06-19 correctly resolves both LB-01929 and LB-02072 via the DB-authoritative my_collection path (folder-name extraction alone still collides there, as predicted — its own number is the bracketed [LB-02072], inverting the strip-brackets convention). App DB: 0 self-pairs in tapematch_pairs, all 7 dates now point at the 20260731 runs with corrected recording_families membership. The 7 stale lb_a==lb_b rows remain in observations.db attached to their original June run_ids; _pick_best_run no longer selects those runs, so they are inert history. Side effect: each date now has an un-analysed new run, so all 7 re-entered the /tapematch-batch backlog (eligible 1545 -> 1548); 6 of 7 triage as 'attention' on R1_contradiction, which is expected — the xref lineage claims are real.

TODO-294: tapematch — rule-based auto-triage flagger (autoflag.py)
Priority: High
Status: Done
Added: 2026-07-31
Closed: 2026-07-31
Description: Implement instructions/TAPEMATCH_AUTOFLAG_SPEC.md: compute a machine-derived clear/attention verdict per date from observations.db (rules R1 contradiction, R3 duration outlier, R5 label_suspect, R7 all-zero-multi), store as new auto_triage/auto_triage_reasons columns on tapematch_family_meta (do NOT overload review_flag), populate in _sync_one_date, and reorder the /tapematch-batch queue by it. Calibrated on the 1,362 labelled dates: clear-bucket purity 97.4%, retires 783 of 1,640 un-analysed dates to low priority.
Shipped 2026-07-31. backend/tapematch_autoflag.py (rules R1/R3/R5/R7; R2/R4 rejected as below-base-rate, R6 deferred pending real staircase detection), auto_triage/auto_triage_reasons columns on tapematch_family_meta, populated for all 3,037 dates by tapematch_sync, and tools/tapematch/next_batch.py reordering the /tapematch-batch queue. Calibration: clear-bucket purity 0.974, attention precision 0.19 / recall 0.84. review_flag verified unchanged (440 rows / 130 dates). 1,070 backend tests pass.

TODO-184: tapematch — rescue same-source false-negatives (channel-polarity inversion + partial overlap)
Priority: Medium
Status: Done
Added: 2026-06-24
Closed: 2026-07-27
Description: Across the Jun-22 analysis batch, tapematch repeatedly contradicts LB curator
  "same recording" commentary with near-zero correlation (~37 contradicted vs 3 corroborated
  among verdicts that cite an explicit same-source claim). Root-cause audit:
    - SPEED OFFSET — ALREADY HANDLED. estimate_ratio search is ±30000 ppm, lag-slope
      refine_speed_ratio (config refine.enabled) and the high_ppm secondary_corr_pair path
      were committed 2026-06-21. The opus Winnipeg (1990-06-17) analysis that flagged speed
      as the cause was written 2026-06-20, i.e. before that fix landed.
    - CHANNEL-POLARITY INVERSION — NOT handled. Curator notes like "right channel inverted"
      / "channels swapped and wavs inverted" (e.g. 1991-11-05 LB-10660) defeat correlation
      because Pass 1 ingests MONO ONLY (cli.py:143 mono=True, a deliberate RAM optimisation),
      so the L-R side signal needed to detect a one-channel polarity flip is discarded before
      matching. residual_corr's abs() only catches a WHOLE-signal flip (both channels), not
      one inverted channel, and a pure L<->R swap (no inversion) already survives the L+R
      mixdown. So the unhandled subset is specifically single-channel polarity inversion.
    - PARTIAL OVERLAP / PATCHWORK COMPOSITES — partially handled. secondary_corr_pair's
      windowed-coverage fraction can link a partial match, but whole-recording median corr
      still collapses and the verdict reports needs-review.
  PLAN (staged):
    1. [done] Config-gated polarity block + polarity-aware correlation helper + unit test
       (synthetic inverted-channel pair must be rescued; independent pair must NOT merge).
    2. [done] Wired stereo ingest behind the flag: Pass 1 (cli.py) now decodes stereo when
       polarity.enabled and writes an L-R "side" memmap per stereo source (same trim bounds as
       mid); the residual matrix loop re-scores a near-zero pair (med < rescue_corr_ceiling) via
       match.polarity_rescue (mid-side / side-mid, each with its OWN per-anchor lag lock, speed-
       corrected by the pair ratio), keeps the max, logs POLARITY_RESCUE. _mmap_side helper +
       side_paths dict added; default path is flag-guarded and byte-identical. 6 polarity tests +
       22-test matcher subset green.
    3. [todo] Re-run the ~37 contradicted-claim dates with polarity: true on (validate the
       Pass-1 stereo memory profile on real multi-source dates first); confirm rescues are
       genuine (curator-claimed) and no spurious merges appear; then consider default-on.
    DRY-RUN 2026-06-24 (1991-11-05 Madison, 5 sources, polarity:true via temp config, non-
    destructive — staged symlinks, package CLI direct, no archive/DB write):
      - PLUMBING VALIDATED: all 5 sources decoded stereo + got side memmaps; POLARITY_RESCUE
        fired on 4 eligible pairs. Memory peaked RSS ~2.7 GB (vs ~1.1 GB mono estimate) — the
        resample of BOTH mid and side for high-ppm pairs is the spike; acceptable but real.
      - SAFETY VALIDATED: every off-diagonal stayed ~0.002-0.007 (max 0.0065); rescue nudged
        only 0.002->0.003; n_families 5 == baseline 5. No false merge despite all pairs eligible.
      - NO RESCUE WIN HERE: LB-10660's "channels swapped and wavs inverted" is NOT a whole-
        recording single-channel inversion — the curator match is SEGMENT-level ("same clapping
        wavs at end of d1t1/d1t8/d1t10") inside patchwork composites (LB-09174 is cassette+CD,
        perf trimmed to 4934s). A whole-recording cross-term corr averages over mostly non-
        matching material -> stays near-zero. This date is really the PARTIAL-OVERLAP class.
      - IMPLICATION: partial-overlap/segment matching (clapping-wav level) looks like the bigger
        remaining lever for the contradicted-claim dates than polarity. To demonstrate a polarity
        WIN, pick a date whose curator note is a clean whole-recording "right channel inverted"
        (not segment clapping-wav). Consider a new TODO for segment-level overlap rescue.
WON'T SHIP the polarity strand (code retained, flag-off). Stages 1-2 (polarity-aware corr helper, stereo side-memmap ingest, 6 tests) shipped in 359eb3dc and stay in the tree behind polarity.enabled: false. Stage 3 validation turned out to have ALREADY BEEN RUN by an earlier session -- tools/tapematch/validate_polarity.py + validate_polarity_results.jsonl, 448 dates / 4,033 pairs / 64.5 h of compute -- but was never reported here.

Verdict from that run: polarity rescue is a dead end for the contradicted-claim corpus. The largest correlation improvement across all 4,033 pairs is ~0.008 absolute (0.029 -> 0.037), and 5 of the 12 flagged 'rescues' have byte-identical old/new corr. A genuine single-channel inversion rescue would move a pair from ~0.00 to ~0.4; nothing remotely like that appears. cli.py:495 writes the rescued median straight into the correlation matrix the harness diffs, so these deltas are trustworthy. This confirms the 2026-06-24 1991-11-05 dry-run finding at 448x the scale: the contradicted-claim dates are the PARTIAL-OVERLAP class, not the polarity class.

Two defects found and fixed in the validation harness while closing:
- validate_polarity.py:48 POLARITY_RESCUE_RE used (\\S+)/(\\S+) for the source names, but cli.py:486 emits folder names ('1994-10-23 Chicago (LB-12345)') which always contain spaces -- so polarity_rescue_fired was hardcoded-false by construction on every row, which is why the results file reads as 'never fired'. Fixed to double-space-delimited non-greedy matching, verified against 3 real name formats. Note validate_polarity.py:153 deletes each debug log after parsing, so the 64.5 h cannot be re-scored retroactively for the fired flag -- the corr deltas above stand on their own and were sufficient.
- Self-pairs (lb_a == lb_b) from latest_pairs were scored as spurious new merges; now skipped. Underlying cause filed as BUG-277.

Successor work: TODO-273. NOTE — this was first filed as "segment-level overlap rescue", which is a DUPLICATE of TODO-185 (cancelled 2026-06-25; three falsify-first pilots, see BASELINE.md Task 8). Segment-level overlap must NOT be rebuilt. TODO-273 was rescoped the same day to the question that is genuinely open: classifying the 1,822 curator-contradicted pairs across 939 dates into failure classes (label noise / BUG-277 LB-number collision / TODO-185 patchwork / whole-recording alignment failure). The "~37" in this task's description was only the Jun-22 analysis batch, not the corpus figure.

TODO-271: Pipeline: Auto-reconcile toggle for the LBDIR stage
Priority: Medium
Status: Done
Added: 2026-07-25
Closed: 2026-07-25
Description: When on, a row whose LBDIR step lands yellow on missing/extra files is reconciled unattended (MD5-matched renames + site/files copies + extras moved to /extras/), then the lbdir step is re-run so the row flips green if it now passes and stays yellow if it does not. Name-only matches are excluded — applying one turns a missing into a mismatch and would take the row red.
Shipped 2026-07-25 in gui_next/src/renderer/src/screens/ScreenPipeline.tsx: autoReconcile toggle + reconcileRowAuto driver, serialized one folder at a time, one attempt per row.

TODO-270: Retire the standalone Gaps screen — fold coverage into the Library performance lens
Priority: Medium
Status: Done
Added: 2026-07-25
Closed: 2026-07-25
Description: Every known Dylan concert date with no circulating recording should be a first-class Library row, not a separate screen. Backend: gap_analysis.uncirculated_dates() feeds db.get_performances, which unions recording-less rows carrying coverage='uncirculated'|'upcoming'; the four /api/gaps/* routes collapse to GET /api/shows/<iso>/olof for the DetailPanel drill-down. GUI: ScreenGaps.tsx deleted, nav/route/icon/palette entries removed, Library gains an Uncirculated view + Coverage facet states and an OlofShowZone fallback for recording-less rows.
Shipped 2026-07-25. Backend: gap_analysis.py lost get_summary/get_grid/get_year_detail (the whole grid API) and gained uncirculated_dates(); db.get_performances unions 267 recording-less olof rows (259 uncirculated + 8 upcoming at ship time) keyed by date_iso, skipping dates that already have entry-derived rows. Routes: /api/gaps/summary|grid|year/<y>|date/<iso> all removed; the drill-down survives as GET /api/shows/<iso>/olof. GUI: ScreenGaps.tsx (586 lines) deleted along with its route, nav entry, 'gaps' NavId, gaps icon and command-palette note; ScreenLibrary gained an 'uncirculated' view + Uncirculated/Upcoming coverage facet states (rollupOf now branches on the backend's explicit coverage marker before recording-count inference), and DetailPanel gained OlofShowZone, which fetches the show drill-down for rows that have no lbNumber to key /api/olof/date or /api/olof/compare on. Dead library.coverage.noSource / coverageValue.undocumented keys dropped from all 6 locales; docs/index.html showcase tile + docs/screenshots/gaps.png removed. Verified: 1042 backend tests pass, tsc both configs + production build clean, Tier A /verify PASS (Library renders 4,104 shows, facet counts reconcile: 3,807 Covered / 7 Upgrade / 8 Gap / 275 Uncirculated / 7 Upcoming, detail panel 'No recording circulates' chip + Olof tab both render).

TODO-250: Disk Scanner — find audio folders on disk for bulk collection add
Priority: Medium
Status: Done
Added: 2026-06-03
Renumbered: from TODO-107 on 2026-07-15 (TODO-248 — id collided with the unrelated done
  TODO-107 "Master publish upload progress" in TODO_DONE.md)
Closed: 2026-07-24
Description: Add a Disk Scanner screen that walks user-defined root paths (e.g. /mnt/nas,
  /home/user/music) using os.scandir() with early pruning, finds all directories containing
  lossless audio files (FLAC, WAV, APE, ALAC, AIFF), and presents them as candidates to
  add to the collection DB.

  Backend:
  - POST /api/scanner/scan — accepts {"roots": [...], "extensions": [...]}; walks each root
    with os.scandir(), skips hidden dirs and a configurable exclude list (system paths,
    node_modules, .git, etc.); returns list of {path, file_count, extensions, in_collection}
    where in_collection is True if the path already exists in lbdir.
  - Scan runs in a background thread; streams progress via SSE or returns a job ID to poll.
  - No persistent index — one-shot on demand. plocate can be used as an optional fast-path
    if installed (locate -r '\.flac$' | dirname | sort -u).

  GUI (new ScreenScanner.tsx):
  - Left panel: editable list of root paths to scan + exclude patterns; Scan button.
  - Right panel: results table — path, file count, extensions found, "In Collection" badge.
  - Checkboxes for bulk selection; "Add Selected to Collection" button calls existing
    LBDIR add logic.
  - Progress bar / spinner during scan; cancel button to abort background job.
  - Already-in-collection rows shown but greyed out so user can see full picture.

---
Shipped 2026-07-24. backend/disk_scanner.py (os.scandir walk with hidden/exclude/symlink pruning, background job mirroring integrity_monitor, LB resolution + bulk add), 4 /api/scanner/* routes, scanner_roots/scanner_excludes settings keys, ScreenScanner.tsx in the Ingest nav group, 20 tests in tests/test_disk_scanner.py.

TODO-269: Saved smart views — named Library filter sets pinned to the sidebar (UI5)
Priority: Medium
Status: Done
Added: 2026-07-24
Closed: 2026-07-24
Description: FABLE_IDEAS UI#5. Save the Library recording-lens filter set as a named view in the sidebar with a live count badge; apply/rename/delete from the sidebar, create from the Library toolbar.
Shipped 2026-07-24: lib/libraryRows.ts (shared RecordingRow data layer extracted from ScreenLibrary), lib/libraryFilterStore.ts (persisted filter store + snapshot/apply helpers), lib/savedViewsStore.ts (persisted views), components/SavedViews.tsx (sidebar section with live counts, rename, delete), ScreenLibrary 'Save view' toolbar button + naming modal. Verified via Tier A driver: create -> sidebar entry, survives reload, click restores filters, badge count matches the table (204).

TODO-268: Timeline navigator (FABLE_IDEAS UI-2) — zoomable Decade→Tour→Night grid colored by best grade, drill-down opens the dossier
Priority: Medium
Status: Done
Added: 2026-07-24
Closed: 2026-07-24
Description: Execute FABLE_TIMELINE.md: backend/timeline.py live rollup + 3 routes, ScreenTimeline zoom UI, --lbb-seq-* grade ramp, in-app dossier viewer.
Shipped 2026-07-24, B1-B5 same session. backend/timeline.py (get_summary/get_decade_detail/get_tour_detail, live-computed like gap_analysis, 21 tests) + GET /api/timeline/summary|/decade/<int>|/tour?name=&decade=; ScreenTimeline.tsx (Decade->Tour->Night zoom + breadcrumb); sequential --lbb-seq-* ramp in tokens.ts (dataviz-validated light+dark); in-app dossier iframe viewer with DossierExportModal hand-off. Two corrections beyond spec: three-state model (graded/circulating-ungraded/no-tape) keeps ungraded-but-held 2020s nights clickable to their dossier; inline=1 opt-out added to /api/dossier/html (attachment disposition rendered blank in iframe). gui-check + /verify (light+dark) PASS.

TODO-267: File-level collection integrity — per-file bit-rot inventory
Priority: Medium
Status: Done
Added: 2026-07-23
Closed: 2026-07-23
Description: Durable per-file xxh3_128 + sha256 inventory over every file on every mount, to detect bit rot / silent corruption that stat-keyed caches (pipeline_file_hash) and the lbdir-manifest monitor (collection_integrity_status) cannot see. Index mode (stat-skip) + Deep Verify mode (full re-read) + nightly rolling verify (oldest-last_verified first). Backend engine, API, scheduler, GUI screen.
Shipped in 3 bites: (1) backend/file_integrity.py engine + file_inventory/file_integrity_scans tables + db helpers; (2) /api/file-integrity/* routes + opt-in rolling-verify scheduler (file_verify_* meta); (3) File Integrity GUI screen. 16 backend tests, gui-check + /verify --electron green. Measured ~125 MB/s on real mounts → deep verify ~15h/mount, hence the rolling nightly slice.

TODO-266: GUI for the preservation stack — Preservation tab + /api/preservation service layer
Priority: Medium
Status: Done
Added: 2026-07-23
Closed: 2026-07-23
Description: TODO-265 shipped the preservation stack (mirror verify/baseline, sealed snapshots, restore link test) as three standalone CLI tools with no backend routes and no GUI. Add a service layer + API so the stack is driveable from the app: single-instance background job runner, progress + cooperative cancellation, snapshot/report inventory; and a Preservation tab in ScreenScraper (curator-gated /scraper, which already owns the mirror these tools operate on).
Shipped 2026-07-23 in two commits. backend/preservation.py: single-instance job runner (verify/baseline/linkcheck/snapshot) on a daemon thread, crawler-shaped pollable status, snapshot inventory (manifest stats + seal, no re-hashing) and report list/reader with traversal-checked paths. The three tools gained optional progress_cb/should_stop hooks (back-compatible defaults); cancelling a snapshot deletes its partial directory. Routes /api/preservation/{start,status,stop,snapshots,reports,report}. GUI: Preservation tab in ScreenScraper with job chips + per-job options, Run/Stop, live progress, per-job result StatGrid, Open report, and a Snapshots-on-disk table. 19 new tests; full backend suite 983 passed; gui-check green; verified in Electron with a GUI-driven 504-page link check.

TODO-265: Preservation stack — mirror verification, sealed snapshots, restore test (FABLE_PRESERVATION_STACK.md)
Priority: High
Status: Done
Added: 2026-07-23
Closed: 2026-07-23
Description: Spec: instructions/FABLE_PRESERVATION_STACK.md (roadmap §5). Goal: the losslessbob.com data cannot be lost. Four bites. B1 DONE 2026-07-23: site_inventory.local_sha256 column + crawler records it + tools/verify_site_mirror.py (baseline/verify, missing/drift/orphan/unbaselined, --report); real mirror baselined 114,915 files, verify clean with zero false HTML drift. REMAINING: B2 sealed snapshot builder (tools/make_site_snapshot.py + embedded stdlib verify_snapshot.py, BagIt-style manifest+seal, master export channel='full' in-process, hardlink staging, --tar); B3 restore test (tools/check_mirror_links.py, internal link resolution over a seeded 500-page sample, --full); B4 docs (PROJECT.md, roadmap status line, instructions/README.md row). Order: B2/B3 either order, then B4. Constraint: zero upload paths anywhere — distribution is a manual human act, mirror stays local/friends-only.
All four bites shipped 2026-07-23. B1: site_inventory.local_sha256 + crawler write + tools/verify_site_mirror.py — 114,915 files baselined, verify clean (0 missing/drift/verbatim-mismatch, zero false HTML drift). B2: tools/make_site_snapshot.py — real snapshot of 116,150 files (2.9GB apparent, 359MB real via hardlinks) built in 39.8s, confirmed by its own embedded verifier run under /usr/bin/python3 with no repo and no venv. B3: tools/check_mirror_links.py — all 4 seed pages resolve; 2 dead links found in the 500-page sample (detail/LB-00718.html -> LB-00000.html; lbbcd/LBBCD-song-1096.html -> LBBCD-tuit94-319.html), left as findings per spec. B4: PROJECT.md preservation section + roadmap/README status; spec moved to archive/specs/. 27 new tests, suite 964 green. Open findings for tj: 171 files in data/site/ have no site_inventory row (entry scraper writes entry_files instead) — benign, snapshots stage the filesystem so they are included anyway.

TODO-263: Command palette (Ctrl+K) — FABLE_COMMAND_PALETTE.md
Priority: Medium
Status: Done
Added: 2026-07-21
Closed: 2026-07-21
Description: Ctrl+K fuzzy palette: shared nav registry, LB/date/venue jumps, checkUpdate action, registerCommands extension contract for future specs.
Shipped B1-B5 same day: lib/navigation.ts (shared screen registry), lib/commandRegistry.ts (extension contract), lib/fuzzyMatch.ts (scorer), components/CommandPalette.tsx; i18n across 6 locales; gui-check green. SSE-backed actions deferred to activity center per spec D4.

TODO-262: Implement FABLE activity center (unified job tray)
Priority: Medium
Status: Done
Added: 2026-07-21
Closed: 2026-07-21
Description: Execute instructions/FABLE_ACTIVITY_CENTER.md. Bites B1 (backend/activity.py aggregator + /api/activity/jobs + busy re-base + tests) -> B2 (SSE tee registry) -> B3 (GUI tray + store + i18n) -> B4 (docs). Bites tracked in-spec. Started 2026-07-21.
Shipped all 4 bites B1–B4 (commits 1a0e3f0c/5541871c/6de2260d/a5521fe3). backend/activity.py aggregator + /api/activity/jobs + busy re-base + SSE tee registry; gui_next status-bar activity tray + adaptive-poll store + i18n. Verified: 12 backend tests, gui-check PASS, live crawl surfaces in tray.

TODO-261: CI on GitHub Actions + synthetic fixture DB generator (FABLE_CI_FIXTURE.md)
Priority: High
Status: Done
Added: 2026-07-21
Closed: 2026-07-21
Description: Spec: instructions/FABLE_CI_FIXTURE.md (D-1..D-4 locked 2026-07-21). Bites B1-B6: LOSSLESSBOB_APP_ROOT env override, tools/make_fixture_db.py (deterministic ~101-entry synthetic install), tools/ci_smoke.py (fixture-backed boot smoke), .github/workflows/ci.yml (backend-tests/backend-smoke/gui-check on every push+PR), triage of real CI failures, docs contract (CLAUDE.md/PROJECT.md/README badge).
Shipped B1-B6. .github/workflows/ci.yml live with 3 jobs (backend-tests, backend-smoke, gui-check) — all green on real GitHub Actions HEAD (kuddukan42/losslessbob, run 29869608572). tapematch-tests job dropped per tj's D-3 call: its suite shells out to live tapematch_session.py/.venv-nmfp subprocesses, unsafe to run locally against a live crawl and not meaningful in CI (no real audio fixtures). Along the way found + fixed 3 real pre-existing bugs surfaced by running the suite in a genuinely clean environment for the first time: BUG-261 (bloom filter race), BUG-262 (migrate_lb_master background-thread blocking pileup), BUG-263 (init_db() background-thread FD leak, the actual segfault cause). Docs contract done: CLAUDE.md CI-citation rule, PROJECT.md file-structure entries, README Actions badge.

TODO-166: Collection screen — view/filter folders stored in nonstandard locations (not matching mount routing)
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-07-21
Description: Add a view or filter on gui_next/src/renderer/src/screens/ScreenCollection.tsx
  to surface my_collection folders whose disk_path doesn't match the expected mount/year
  routing — i.e. _mount_for_path (backend/integrity_monitor.py:115) resolves to a mount
  other than the one upsert_collection_routes (backend/db.py:5057) says that folder's year
  should route to, or resolves to no configured mount at all. Lets the user spot folders
  that drifted to a nonstandard location instead of finding them by accident.
Added a 'Misrouted' filter to the Collection screen: backend _route_status() annotates each folder with its mount/year routing verdict (wrong_mount/no_mount/etc.); frontend surfaces a conditional filter chip + ⚠ Disk Path marker with an expected-vs-actual tooltip.

TODO-249: Improve xref handling
Priority: Medium
Status: Done
Added: 2026-06-22
Renumbered: from TODO-155 on 2026-07-15 (TODO-248 — id collided with the unrelated done
  TODO-155 "Pipeline stage icons" in TODO_DONE.md)
Closed: 2026-07-21
Description: xref handling needs improvement. Current xref logic lives in the `checksums`
  table (backend/db.py:114, idx_lb_xref0 partial index at :121-122), importer.py:65-164,
  and flat_file.py:362-530 (sync/diff logic comparing xref values between incoming and
  current rows). Lookup-side, the Pipeline Lookup UI surfaces an "Xref" status pill
  (see BUG-201, LookupDetail.tsx STATE_TONE). Specific improvements not yet scoped —
  needs follow-up on what's currently breaking/missing in xref handling before
  implementation.
Superseded — xref improvements already complete; specific scope never materialized and current xref handling (checksums table, importer/flat_file sync, Lookup Xref pill) covers the need.

TODO-195: Backend pipeline step.label strings need i18n key+params, not rendered English
Priority: Low
Status: Done
Added: 2026-07-01
Closed: 2026-07-21
Description: BUG-201's frontend-generated Pipeline UI vocabulary (stage names, step states,
  bucket labels) is now fully translated, but backend/app.py's pipeline step results
  (verify/lookup/lbdir/rename/file `label` and `error`/`error_code` payload fields) still return
  pre-rendered English strings — e.g. "Pass", "Missing 3", "Incomplete match", "Filed to
  Vault_A" — which the frontend displays as-is (see ScreenPipeline.tsx step.label usages and the
  no_checksums/shntool_missing/mismatch paths). Some are static enough for a frontend lookup map
  (done for STATE_LABEL/ERROR_MSG, keyed by stable status/error_code enums), but others embed
  dynamic data (counts, filenames, mount names) baked into the string server-side, which can't be
  cleanly localized without the backend returning a translation key + params instead of a
  finished sentence. Requires backend route changes (pipeline check/lookup/rename/file handlers
  in app.py) plus a frontend mapping layer — deferred out of BUG-201's scope by user decision.
Backend pipeline steps now emit label_key + label_params (app.py _pipeline_process_folder); frontend PIPELINE_LABEL map + stepLabelText() render via t(key, params) with raw-label fallback (ScreenPipeline.tsx); 29 en.json pipeline.stepLabels.* keys added. Additive/backward-compatible; other locales are a follow-up /gui-next-i18n pass. typecheck+build clean.

TODO-255: Staircase corroboration gate: consider hiss_median floor (boundary pass observed)
Priority: Low
Status: Done
Added: 2026-07-17
Closed: 2026-07-21
Description: 1995-12-09 rescore: 6083-6104 passed the corroboration gate at exactly hiss_frac 0.05 == min_hiss_frac with hiss_median .05 (noise level) — the frac floor has no median requirement, so noise-level hiss corroborates a staircase-relaxed fp merge. Candidate sweep: add a small hiss_median floor to the gate or raise min_hiss_frac. Requires calibration sweep vs frozen set + tj sign-off per CALIBRATION_PROGRESS protocol. Evidence in TODO-234 review doc. Related: [TODO-234].
Added min_hiss_median floor (0.05) to the staircase corroboration gate; frozen-set sweep −2 fp / 0 tp cost, tj sign-off 2026-07-21. Blocks the 1995-12-09 LB-06083/06104 noise-hiss relaxed-bar merge. verdict.py + config.yaml + tests; evidence in CALIBRATION_PROGRESS.md.

TODO-259: GUI to edit a collection folder — reassign LB, rename, or clarify override workflow
Priority: Medium
Status: Done
Added: 2026-07-18
Closed: 2026-07-21
Description: Add a GUI interface to edit a collection folder's LB assignment. Needs: (1) reassign a folder to a different LB number (correcting a wrong/ambiguous auto-assignment), (2) rename the folder, and (3) manually override the LB assignment. Either build an inline edit affordance on the folder/collection view or document/clarify the existing override workflow so users can correct mis-assigned folders. Scope TBD: confirm whether an override path already exists in backend/app.py + ScreenPipeline before building new UI.
Added collection-view right-click Reassign LB… (new /api/collection/reassign + reassign_collection) and Rename Folder… (existing /api/folder/rename). Pre-filing override already shipped via pipeline OverridePanel (BUG-257).

TODO-235: Persist per-segment staircase lag curves in tapematch runs (unblocks TODO-233 pt2 A/B)
Priority: Medium
Status: Done
Added: 2026-07-14
Closed: 2026-07-20
Description: Prerequisite for TODO-233 part 2 (staircase/splice A/B listening). Investigated 2026-07-14: the staircase per-segment lag curve is computed transiently during a tapematch run and only RENDERED AS TEXT into analysis.md (gen_analysis.py '### <lb> — staircase lag curve'); it is NOT persisted numerically anywhere the backend can read. results.json sources rows carry only summary fields (trim_head_sec, speed_ppm, speed_kind); observations.db sources likewise. anchors_sec in results.json is run-level, not per-source segment offsets. So backend/ab_clips.py cannot build the piecewise perf->source time map staircase A/B needs (unlike constant-speed-offset, which was fully derivable from speed_ppm+trim_head — see TODO-233 pt1, shipped 2026-07-14). Work: (1) in the tapematch engine (tools/tapematch/), persist the per-source staircase lag curve — segment breakpoints + per-segment offset/rate — to results.json and/or a new observations.db sources column (idempotent CREATE/ALTER per CLAUDE.md); this re-runs the frozen calibration pipeline so coordinate with CALIBRATION_PROGRESS.md and re-score the corpus. (2) Then TODO-233 pt2: ab_clips builds a piecewise map, and clip extraction handles a window that straddles a segment boundary (discontinuity) — resample each segment span independently before concat. Note the A/B window is short (~20s) so most picks land inside one segment; the boundary-straddle case is the tricky part. speed-unknown (TODO-233 pt3) remains out of scope (no time mapping exists).
Rescore persisted per-segment staircase lag curves: observations.db sources.lag_segments_json populated for 2,272 sources (was 0). Unblocks TODO-233 pt2 (staircase/splice A/B piecewise time map).

TODO-254: Corpus rescore batch in flight — run completion runbook when it drains
Priority: High
Status: Done
Added: 2026-07-17
Closed: 2026-07-20
Description: 561-date targeted rescore (rescore_queue_20260717.txt) launched 2026-07-17, detached setsid batch, ETA ~2026-07-20. When 561/561 done: follow RESCORE COMPLETION RUNBOOK at tail of tools/tapematch/CALIBRATION_PROGRESS.md (sync via -m backend.tapematch_sync, taper_attribution.recompute(), spot-checks, then close TODO-235 if lag_segments_json populated). If batch died, resume: cd tools/tapematch && ../../.venv/bin/python3 tapematch_session.py --batch rescore_queue_20260717.txt (detached; # done lines skip). Never run other live tapematch sessions concurrently. Related: [TODO-234] [TODO-235].
Batch drained 561/561 (2026-07-20T07:45); completion runbook executed — sync (6,112 families, 0 errors) + recompute (8,159 total, 130 conflict) + gate validated across 205 flip-sig dates (515 uncorroborated relaxed-fp pairs correctly split, no fp-only leaks). See CALIBRATION_PROGRESS.md completion record.

TODO-260: Show Dossier high-fidelity redesign (design handoff LosslessBob 3.zip)
Priority: Medium
Status: Done
Added: 2026-07-18
Closed: 2026-07-18
Description: Recreate the sepia design-handoff dossier in the production template + backend. Bite 1: template restyle on existing data (theme toggle, glance strip, table setlist, sources comparison table, ledger, xref grid, print CSS). Bite 2: backend map/AI-grade fields (lat/lng/country/city_line/_COUNTRY_MAP_META, abs_score /100). Bite 3: server-side pre-rendered inline SVG locator map (bundled world-atlas GeoJSON) so the downloadable dossier is self-contained/offline/print-safe.
Shipped bites 1-3 same session. Template fully rebuilt to the sepia system; backend surfaces map coords + numeric AI grade; locator map pre-rendered to self-contained inline SVG (no CDN/JS/network). Deferred (no data / marginal): band-ordinal label, venue-level coord precision. Optional future hardening noted: none outstanding.

TODO-258: Known Tapers curation widget on DB Editor screen
Priority: Medium
Status: Done
Added: 2026-07-18
Closed: 2026-07-18
Description: Sidebar panel to list/add/remove known-taper aliases and launch a derived-data recompute; backend routes already existed (TODO-241).
Shipped: TaperPanel SideSection in ScreenDbEditor.tsx (filterable alias list w/ builtin/user origin, curator-gated add/remove via /api/tapers/aliases, SSE recompute via /api/derived/recompute). Backend pre-existing; GUI + i18n only. Typecheck+build PASS.

TODO-257: Show dossier / liner-notes export
Priority: High
Status: Done
Added: 2026-07-17
Closed: 2026-07-17
Description: instructions/FABLE_SHOW_DOSSIER.md (FABLE_IDEAS §5, HIGH PRIORITY per tj 2026-07-13). One command renders everything the app knows about a date into a printable/shareable dossier: setlist with rarities, sources grouped by master-tape family with taper credit/pick ranking/quality verdicts, historical context, provenance footer. Self-contained HTML + Electron PDF export, plus a BBcode digest for forum posts.
Shipped B1/B2/B3/B5 same session (2026-07-17): backend/dossier.py (build_dossier/filter_dossier_sections/render_bbcode), GET /api/dossier + /api/dossier/html + /api/dossier/bbcode, backend/templates/dossier.html (self-contained print-first Jinja render, first template in repo), Library row action + DetailPanel ActionBar 'Export dossier...' + options modal (channel/sections/format, remembered via useSettingsStore) + Electron PDF IPC (hidden BrowserWindow + printToPDF), i18n in all 6 locales. B4 docs done same session. Verified against real production data (1987-07-04 Dylan/Dead show: 17 source buckets, real pick evidence/quality verdicts, correct 'live debut' rarity flag); 11 new backend tests + full suite green (891); /gui-check PASS. Found and fixed a real design bug during verification: entries.location free-text has a dozen spellings per real show, so ambiguity detection was redesigned to key off the clean olof_events.venue field instead.

TODO-256: Gaps view — living Kokay list of uncirculated shows
Priority: Medium
Status: Done
Added: 2026-07-17
Closed: 2026-07-17
Description: Read-only /gaps screen (year-by-year grid, colored by coverage) per instructions/FABLE_GAPS_VIEW.md. Bites: B1 date helpers, B2 gap_analysis.py + API, B3 ScreenGaps GUI, B4 docs/i18n. No new tables, no writes.
Shipped B1-B4 same day (2026-07-17): backend/gap_analysis.py + 3 read-only routes (feature-detect olof_events), ScreenGaps at /gaps, i18n synced, docs updated. Live-DB check: 4,131 concert dates (matches spec's verified count), 3,797 covered / 34 partial / 287 gap / 13 future. See instructions/FABLE_GAPS_VIEW.md.

TODO-253: Decide master-export handling of private-entry metadata (per-channel privacy call)
Priority: High
Status: Done
Added: 2026-07-16
Escalated (2026-07-16): NOT a hypothetical — /api/master/github_release uploads master
  snapshots to the PUBLIC repo kuddukan42/losslessbob (hardcoded _REPO, app.py; repo public
  since 2026-05-19) and the channel is active (master-2026-07-14 is two days old). The next
  master release from the app would put Jeff's private metadata (lineages, setlists, his
  '-- private notes --' comparisons) on a public URL. DO NOT publish a master release until
  export-time stripping ships. Note: existing public master releases already carry the
  checksums table incl. the 1,403 private LBs' filenames+md5s (pre-dates TODO-245; separate,
  milder exposure tj may want to assess).
Closed: 2026-07-16
Description: TODO-245 filled entries rows for 1,405 private LBs (metadata_source='private_import', entries.status='private'). export_master_db() snapshots the whole DB minus USER_TABLES, so master snapshots now carry Jeff's private metadata. Fine while snapshots go only to friends (Jeff's intent: local + friends), but TODO-245 mandates a per-channel decision: if a master snapshot is ever published to a public URL (repo release, archive.org, shared mirror), private rows must be stripped or blanked at export time (filter: entries.status='private' OR metadata_source='private_import'; also lb_master rows are harmless — numbers only). Options: (a) status quo + documented friends-only rule; (b) --public flag on export_master_db that blanks private metadata; (c) always two artifacts (friends/full + public/stripped). Related: [TODO-245] (TODO_DONE), FABLE_PLATFORM_ROADMAP.md §1.
Shipped same day (option b, tj sign-off 'do it'). export_master_db(include_private=False): public channel (default) blanks private-entry metadata + rebuilds entries_fts + verify step fails the export if residue remains; manifest carries channel + private_rows_stripped. /api/master/export takes channel ('public' default / 'full' friends-only); /api/master/github_release refuses non-public manifests (400 private_data), legacy channel-less manifests included. GUI publish flow unchanged and safe by default. Checksums retained by design (clients derive 'private' status from them; pre-existing, milder exposure — filenames+md5s were already in every published master release, tj can revisit). No actual leak occurred: all existing GitHub master releases predate the TODO-245 import. Verified: 14/14 tests incl. new strip test; live export stripped 1,405 rows, 0 residual metadata/FTS hits; guard tested against full + legacy manifests.

TODO-245: Import private LB entry metadata (Jeff's unpublished numbers)
Priority: High
Status: Done
Added: 2026-07-15
Closed: 2026-07-16
Description: 62 of the 92 site_inventory not_found URLs are /detail/LB-XXXXX.html pages (verified 2026-07-15: e.g. LB-00000, LB-09075, LB-09599, LB-10723, LB-14093, LB-08893/94) — "private" entries: Jeff assigned the numbers and wrote full metadata but deliberately never published them (friends-only, not for public www). They currently sit as blank rows; entries has 1,446 status='missing' rows (private + never-assigned holes; lb_missing has only 36 confirmed non-existent). tj holds copies of SOME private-entry metadata. Work: (1) inventory tj's holdings and map to the 62 numbers; (2) import into entries/checksums/entry_files with a provenance marker (came from private material, not scrape); (3) MANDATORY privacy flag so private metadata is excluded from every public surface (public repo derivatives, docs/schema.html Cloudflare deploy, archive.org uploads, any future published mirror) — friends-only channels decided per-channel; (4) reconcile the three absent populations (private / lb_missing / numbering holes) so the DB distinguishes them. Respect Jeff's intent: local + friends only, never on a public URL. Full context: instructions/FABLE_PLATFORM_ROADMAP.md §1. Related: [TODO-246].
Shipped 2026-07-16. Document pass: tools/import_private_metadata.py parses data/private/lb_summary_all_private.html (2,213 LBs, cp1252) + 'No Torrent -LB number overview.xlsx' (2,355 LBs); targets only CURRENT lb_master lb_status='private' rows, fill-blank-only (public/scraped metadata never overwritten — the docs are old snapshots and 1,035 of their numbers are public today, verified untouched). 1,405 entries.status flipped missing->private; 1,361 rows filled (date/location/description/rating/taper/source_chain/lb_category); Jeff's comparison notes appended under '-- private notes --' marker (1,240 rows). Folder pass (--folders): 1,372 private collection folders' info txts -> 1,210 setlists (sequential-chain-validated) + 117 lineage descriptions. Provenance: new entries.metadata_source='private_import' (1,368 rows), NULL=scraped; scraper re-checks 'private' like 'missing' on live scrapes so later publication supersedes via INSERT OR REPLACE. MASTER_SCHEMA_VERSION 10->11. Checksums NOT imported (already covered 1,403/1,405 — the source of 'private' status). Residual: 36 private LBs fully blank (no doc row, no parseable txt; mostly LB-15355+), 54 folders without info txt. Population reconciliation was already satisfied by lb_master statuses (private/missing/nonexistent). Public-surface check: data/ git-ignored, schema.html carries no row data; master-export channel decision split to follow-up TODO.

TODO-242: Clarify taper propagation and "Needs review" flags in library view
Priority: Medium
Status: Done
Added: 2026-07-14
Findings (2026-07-15): (1) Propagation WORKS — taper_attributions has ltf on BOTH LBs:
  LB-10678 confidence='confirmed' (series_code) and LB-14922 confidence='propagated'
  (evidence same_as LB-10678, computed 2026-07-14 17:57). _propagate_strong does traverse
  same_as (taper_attribution.py:473). The asymmetry seen in the library is the SPEC'D
  confirmed-only pill policy: ScreenLibrary.tsx:103-106 gives a taper pill only to
  confidence='confirmed' rows; propagated rows are surfaced via the 'taperReview' filter
  instead. Decision needed: keep confirmed-only pills, or add a visually-distinct
  (e.g. outline) pill for propagated tier. (2) "Needs review" is NOT attribution conflict —
  it is tapematch_family_meta.review_flag (family-level, set from tapematch analysis
  verdicts), and the pill ALREADY shows the specific review_reason as a hover tooltip
  (ScreenLibrary.tsx:2485, falls back to generic text). Residual gap: 17 flagged families
  have NULL review_reason → generic tooltip only. Optional follow-ups: backfill those 17
  reasons from their runs' analysis.md, and/or a legend entry.
Closed: 2026-07-16
Description: Two UI clarity issues discovered in library view (1996 filtered): (1) Taper propagation across families — LB-14922 is tagged "ltf" but links to same_as LB-10678; the library view doesn't clarify whether these should show matching tapers or if the propagation failed. Check recording_families flood-fill logic (backend/taper_attribution.py _propagate_strong) — does it traverse same_as links? If yes, why isn't LB-10678 also showing "ltf"? If no, should it? (2) "Needs review" badge visibility — multiple recordings (LB-07911, LB-16158, Family A, LB-13789, LB-03987, LB-18258, LB-14779, LB-13159) display "Needs review" without clear signal what triggered it. Is it: attribution conflict? quality concern? incomplete metadata (missing venue/tour/notes)? The backend must set this flag somewhere — trace it (likely taper_attributions.conflict=1 or a quality_flag column, or missing venue gazetteer entry). Add a tooltip or legend in the library UI to explain. Related: [TODO-241] (taper curation), [TODO-236] (attribution flowchart), [TODO-234] (series-vs-series conflicts).
Both questions answered (07-15 investigation) and the decision shipped 2026-07-16: tj chose to display propagated attributions as visually-distinct outline pills. Backend emits taperPropagated (conflict-free propagated rows) in /api/library/badges + /api/library/performances; ScreenLibrary renders outline info pills with explanatory tooltip at all three pill sites; locales synced. 'Needs review' was confirmed to be tapematch_family_meta.review_flag with reason tooltips already present. Follow-up shipped same day per tj: _parse_verdict fixed to accept 'needs review: <r>' and '(<r>)' variant forms (root cause of the NULLs), all 17 NULL review_reason rows backfilled (4 runs re-parsed, 1 hand-derived from analysis body), and a Library Legend popover added (both lenses) explaining every row badge incl. the new outline pill. Nothing left open.

TODO-241: Build UI/CLI conduit for taper curation — add/remove from known list without code changes
Priority: Medium
Status: Done
Added: 2026-07-14
Closed: 2026-07-16
Description: Discovered while reviewing library/recording views: several legitimate tapers (cartoonist, 10kat, greeney55, nak300, markp) appear in recording descriptions but do NOT badge as taper attributions because they're missing from backend/db.py _KNOWN_TAPER_ALIASES. Current workflow requires manual code edits to backend/db.py + re-deploy. Build a low-friction curation path: (1) add a /taper-admin page (or extend /taper-review) with controls to add/remove handles from the known list, (2) persist to a .db table (e.g., user_taper_aliases) with approval_flag, (3) export the merged list on backend startup, (4) add a button/endpoint to trigger taper_attribution.recompute() after updates (or schedule overnight). This unblocks rapid taper onboarding (TODO-213 taper curation was manual mention-downgrade; this is handle discovery). Bonus: compare learned handles vs FABLE_TAPER_ATTRIBUTION.md mention-tier rules to flag borderline cases. Related: [TODO-236] (attribution flowchart), [TODO-213] (conflict curation).
Shipped 2026-07-16: user_taper_aliases USER-tier table + reload_taper_aliases() in-place merge (db.py); GET/POST/DELETE /api/tapers/aliases (writes curator-gated); 'Taper aliases' admin section on /taper-review; tools/taper_aliases.py CLI (list/add/remove, --recompute). Recompute stays the existing POST /api/derived/recompute. 14 new tests; full suite 850 green; live-smoked incl. out-of-band CLI edit convergence. Bonus alias-vs-mention-tier comparison not done (fold into TODO-242/234 curation if wanted).

TODO-252: Site-mirror xref ingest as reviewed import path (B8 promoted per tj D-2 decision 2026-07-16)
Priority: High
Status: Done
Added: 2026-07-16
Closed: 2026-07-16
Description: tj promoted B8 (archive/specs/FABLE_XREF_INCORPORATION.md) from report-only to a reviewed import path. Pattern: backend/flat_file.py (staging table + review + audited apply). Scope: parse data/site/files/LBF-*-xref-*-text.txt, stage filesets absent/partial in checksums (staging table = audit trail/provenance; no checksums schema change — master import is additive INSERT OR IGNORE so ingested rows survive), API scan/report/approve/reject, GUI review card. Approvals are tj's — never auto-approve. Bites: P1 backend module+API+tests, P2 GUI card+i18n, P3 scan run + tj review (after crawl session 33 lands the 109 missing xref attachments).
Shipped same day as opened. P1 backend (commit 2d3ace65): backend/xref_ingest.py scan/approve/reject + staging tables xref_ingest_filesets/xref_ingest_rows (audit/provenance, USER tables) + 4 /api/xref_ingest/* routes + 9 tests (suite 836 green). P3 executed with tj's explicit one-go bulk directive: scan parsed all 2,087 mirror xref text files (0 unparseable) — 1,801 already covered by master flat-file import, 286 filesets staged, all 286 approved → +6,632 rows into checksums (705,352 → 711,984); verified end-to-end via /api/lookup (xref-1143 compilation resolves fully, zero NOT FOUND). Private-linkage check per tj: none of the staged LBs are among the 62 private detail pages, entries.status='missing', or lb_missing. P2 GUI review card DROPPED per tj's bulk-import directive — API path suffices for future scans (rerun POST /api/xref_ingest/scan after crawls).

TODO-246: Xref audit — document semantics, fix badge usage and pipeline wiring
Priority: High
Status: Done
Added: 2026-07-15
Closed: 2026-07-16
Description: tj: xref badges in the app are probably not used correctly, and xref numbering is not properly wired in the pipeline. Not a corner case: 70,751 checksums have xref>0 across 1,507 distinct LB numbers (~9% of catalog, verified 2026-07-15). Step 1: write the intended semantics (what an xref number means on the site, how Jeff assigns them, what a folder named LB-N-xrefXXXX implies) — one page, BEFORE touching code. Step 2: audit every touchpoint against it: backend/db.py, app.py, importer.py, flat_file.py; GET /api/checksums/xref_lb_numbers + xref_map; GUI (9 files: lookupStore.ts, lookupState.ts, LookupDetail.tsx, ScreenLookup/QuickLookup/Search/Collection/Library, library/DetailPanel.tsx). Known wobble to check first: Collection "Xref only" filter matches folder_name LIKE '%xref%' (string heuristic) instead of the master DB xref list (PROJECT.md changelog 2026-05-16). Step 3: fix wiring so the pipeline resolves xref checksums to their primary LB consistently and badges mean one documented thing everywhere. Full context: instructions/FABLE_PLATFORM_ROADMAP.md §2. Related: [TODO-245].
Xref incorporation complete per instructions/FABLE_XREF_INCORPORATION.md: B1 (lookup matched_xref/xref_groups), B2 (naming/schema/pipeline), B3 (gui copy-level pill + Cross-refs bar), B4 (gui entry-level surfaces, filter split), B5 (dff_reports keying), B6 (cli cleanup), B7 (PROJECT.md docs) all shipped. Definition of done verified: fixture LB-2 xref-961 returns MATCHED + matched_xref 961 end to end; /gui-check green; 826 backend tests pass; entry-level vs copy-level use distinct i18n keys. B8 site-mirror ingest NOT built per D-2 default (master import remains the only checksums write path) — revivable if tj promotes it.

TODO-240: Trigger geocoder run_batch once the 2026-07-14 venue resolve batch completes
Priority: Medium
Status: Done
Added: 2026-07-14
Progress (2026-07-15): the 07-14 resolve batch had died early (1,710/4,071 resolved).
  Re-run sequenced AFTER the TODO-239 setlist.fm coord backfill (done first, deliberately,
  so the remaining 2,361 venues can anchor on zero-cost setlistfm_city pins instead of
  Nominatim) — resolve re-launched 2026-07-15, running detached (~10 venues/min;
  setlistfm_city pins confirmed appearing). Still to do when it finishes: resolve
  --retry-failed pass, then geocoder run_batch + /api/map/data spot-check as described.
Closed: 2026-07-16
Description: Operational follow-up to TODO-223 (closed): a full 'python -m backend.venue_gazetteer resolve' batch was still running at session close 2026-07-14 (652/4071 resolved; per-venue commits, durable, detached). When it finishes, trigger geocoder run_batch (POST /api/geocode/run or CLI) so the ~6,584 un-geocoded entries.location values inherit venue_geocoded pins — mostly zero Nominatim calls via the TODO-223 bite-3 inheritance. Then spot-check /api/map/data marker counts and city_level flags. If the resolve batch died early, re-run it (idempotent: processes source='seeded' remainder only).
Done 2026-07-16 (chained from TODO-239 backfill): 07-14 resolve batch had died at 1,710/4,071 — re-run completed 4,071/4,071 (final gazetteer: 2,125 bounded_venue, 1,388 setlistfm_city, 419 wikidata, 124 city_geocode, 15 failed; pre-backfill city_geocode pins reset+upgraded — 587/726 improved, old pins snapshotted in _city_geocode_backup_20260715, drop when satisfied). geocoder run_batch then geocoded all 6,584 remaining entries.location values: 6,008 via free gazetteer inheritance (4,003 venue + 2,005 city), 531 skipped_not_concert, only 9 live Nominatim calls. Spot-check via db.get_map_data(): 11,090 markers, 0 ungeocoded, city_level 4,506/11,090 (40.6%).

TODO-236: Build a flowchart of the taper attribution process
Priority: Low
Status: Done
Added: 2026-07-14
Closed: 2026-07-15
Description: Document the end-to-end taper attribution pipeline as a flowchart — the path from raw source metadata to a confirmed/inferred taper credit. Cover the layered evidence tiers (Layer 0 mentions, series_code/explicit strong signals, Layer 2 token-profile inferred tier — see TODO-214), the _NOT_TAPER / _KNOWN_TAPER_ALIASES filtering in backend/db.py, the mention-downgrade and strong-wins propagation rules in taper_attribution._propagate_strong, family flood-fill via recording_families, and the conflict-queue outcomes (mention-vs-mention hand-curation vs series-vs-series family over-merge — see TODO-234). Sources: FABLE_TAPER_ATTRIBUTION.md (spec), backend/taper_attribution.py, backend/db.py, and the /taper-review page. Likely a Mermaid diagram in docs/ (consider docs/wiki/ so /wiki-update keeps it fresh). Related: [TODO-213], [TODO-214], [TODO-234].
Done 2026-07-15: docs/wiki/Taper-Attribution-Flow.md — two Mermaid flowcharts (full pipeline Layer 0→1→disabled Layer 2→curator loop; conflict-queue split mention-vs-mention vs series-vs-series→TODO-234) + wordlist filtering and key-rules prose. Indexed in wiki Home; /wiki-update keeps it fresh.

TODO-156: Populate all the LB problem entries
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-07-15
Description: The lb_problems table (backend/db.py:497-503, CRUD in db.py:4803-4894, API at
  app.py:3827+) exists but is not populated for all known problem LB numbers. Need to go
  through known problem cases (e.g. lookup conflicts in BUG-118, verify mismatches in
  BUG-120, reconcile issues in BUG-252) and add corresponding lb_problems rows so they
  surface consistently via get_lb_problem_count()/the lb_problems UI instead of only living
  in BUGS.md.
Done 2026-07-15: 32 lb_problems rows added covering all BUG-118 conflict pairs (incl. phantom quartet 04994/03029/06748/11900 and the 16054/16101/16440/16511/16547/16621 six-way cluster from the shared-hash report), BUG-120 verify mismatches (06548, 12181), and BUG-252 reconcile entries (16216, 13333). Surfaces via get_lb_problem_count()/lb_problems UI.

TODO-239: Backfill setlist.fm city coords (force re-scrape) to upgrade venue gazetteer anchors
Priority: Medium
Status: Done
Added: 2026-07-14
Closed: 2026-07-15
Description: Discovered during TODO-223 bite 2: setlistfm_shows.city_lat/city_lon/city_state are entirely NULL (0/4131 rows) — the TODO-222 step-1 columns exist but were never populated because the force re-scrape that stores venue.city.coords at scrape time has not run. Consequence: the venue_gazetteer resolution ladder (backend/venue_gazetteer.py) cannot anchor on a stored city coord, so it falls back to a per-city Nominatim geocode (source='city_geocode') and can never use the zero-cost 'setlistfm_city' pin. Action: run POST /api/setlistfm/update {force:true} to backfill, then re-run 'python -m backend.venue_gazetteer resolve --retry-failed' so city-level pins get a chance to upgrade to bounded_venue precision. No code change expected — operational. Verifies TODO-222's backfill claim.
Done 2026-07-15: run_update(force=True) standalone walked all 208 pages — 4,147/4,149 setlistfm_shows rows now carry city_lat/city_lon (was 0/4131). venue_gazetteer resolve re-run kicked off immediately after; setlistfm_city pins confirmed appearing (zero-cost anchor path working).

TODO-248: Ledger ID integrity: 20 duplicate BUG numbers, 17 duplicate TODO numbers, 2 IDs both open and fixed
Priority: Medium
Status: Done
Added: 2026-07-15
Closed: 2026-07-15
Description: Pre-existing (NOT introduced 2026-07-15; no session touched BUGS.md in the range). Found by /session-close step 7. Distinct bugs share a number: BUG-107 names 5 different bugs in BUGS_DONE.md. Worse, BUG-175 and BUG-200 each exist in BOTH BUGS.md (Open) and BUGS_DONE.md (Fixed) as entirely different bugs — BUG-175 is both 'LBDIR reconcile MD5 mismatch' (open) and 'Windows fonts render badly' (fixed); BUG-200 is both 'tapematch report.md cross-contamination' (open) and 'Verify tab no checksums' (fixed). Consequence: 'tools/ledger.py bug-close 175' is ambiguous, and any BUG-<N> reference in CHANGELOG/commits may resolve to the wrong bug. New IDs are safe (next-id takes max: BUG-251/TODO-248). Counts: 20 dup BUG ids within BUGS_DONE.md, 17 dup TODO ids across TODO.md/TODO_DONE.md, 0 dups within open BUGS.md. tools/ledger_dedup.py exists and may already cover part of this — assess it first. Renumbering rewrites archive history and breaks existing cross-references, so decide the policy (renumber-with-alias vs leave-archive-frozen and only fix the 2 open/done collisions) BEFORE editing. Repro: grep -hoE '^BUG-[0-9]+' BUGS.md BUGS_DONE.md | sort | uniq -d
Option 1 (tj sign-off 2026-07-15): archive duplicates left frozen as historical; only open/done collisions fixed. Bugs: open BUG-200 (tapematch report contamination) -> BUG-251, open BUG-175 (LBDIR reconcile MD5 mismatch) -> BUG-252. TODOs (3 collisions of the same class found during the closing consistency check, missed by the original census): open TODO-155 (Improve xref handling) -> TODO-249, open TODO-107 (Disk Scanner) -> TODO-250, open TODO-106 (Trading multi-friend batch compare) -> TODO-251. Every renumbered entry carries a 'Renumbered:' alias note for traceability; the done copies keep their numbers. Live cross-ref in TODO-172 updated (BUG-175 -> BUG-252); CHANGELOG/PROJECT.md historical references intentionally untouched. Within-archive duplicates (20 BUG ids in BUGS_DONE.md, 14 TODO ids) remain by decision. ledger.py next-id unaffected (max-based). NOTE: next-id scans ALL id mentions in the ledger text, not just headers — never write a not-yet-assigned id in ledger prose or it gets skipped.

TODO-247: Electron visual-verification driver (Tier B) — bite 3b (progress fixture) only
Priority: Medium
Status: Done
Added: 2026-07-15
Closed: 2026-07-15
Description: Drive the real gui_next Electron app (not just Chromium vs the Vite build) so screens, window resize, display scale and progress meters can be verified as PNGs on this machine. 4 bites per spec §8; THREE AND A HALF ARE DONE — only bite 3b is left, and this entry stays open solely for it. Bite 1 DONE 2026-07-15 (tools/electron_preflight.mjs, probe matrix, Xvfb selected + recorded in tools/electron_driver.config.json). Bite 2 DONE 2026-07-15 (tools/electron_driver.mjs MVP + tools/driver_core.mjs shared action runner + LB_NO_BACKEND_SPAWN gate). Bite 3a DONE 2026-07-15 (resize/size-matrix/scale-matrix/watch/main-eval via a shared `caps` object; matrix PNGs verified exact; findings 9-11). Bite 4 DONE 2026-07-15 (/verify --electron mode in .claude/skills/verify/SKILL.md, all 7 driver files added to PROJECT.md tools/ listing, CLAUDE.md exception note, spec moved to archive/specs/; full 17-screen Tier B tour re-verified). Acceptance criteria 1/2/3/5/6 MET. REMAINING — bite 3b, the dev-gated progress fixture, which is the whole of unmet criterion 4 (watch a meter fill 0->100%): read spec finding 12 FIRST — the meter is FileProgressBar (/api/pipeline/file/start + /file/status, _FILE_JOB in backend/filer.py), NOT the /run/status per-folder job; feeding _FILE_JOB alone fails twice (the screen renders the bar off client state set by clicking File, and a pre-armed job makes the real start_file_job return `busy`), so it needs an intercept INSIDE start_file_job past its busy/stale-verify/resolve_destination_for_lb guards, a simulated _run() with no filesystem IO, and a staged row with a real folder + valid LB in entries (status.path must match the row's folder path or ScreenPipeline.tsx:1968 reports a job mismatch). This is a backend design job, not driver plumbing — design it with tj before writing code; do not let an agent improvise it. Verification stays user-invoked only. Full spec: archive/specs/FABLE_VISUAL_VERIFICATION.md.
DONE 2026-07-15 for bites 1, 2, 3a and 4 — /verify --electron drives the real Electron app on Xvfb (screen tour, size-matrix, scale-matrix, watch, main-eval); acceptance criteria 1/2/3/5/6 met. Bite 3b (dev-gated progress fixture) CLOSED WON'T-DO by tj sign-off 2026-07-15: not enough animation in the app to be worth it. Consequence accepted: acceptance criterion 4 (watch a meter fill 0->100% against a fixture) is permanently unmet, and the FileProgressBar mid-fill state is not machine-verifiable. What that cost would have been: a test-only intercept inside start_file_job in backend/filer.py past its busy/stale-verify/resolve_destination_for_lb guards, a simulated _run(), and a staged pipeline row — production code touched to animate one meter (spec finding 12). The 'watch' driver action itself is BUILT AND WORKING (bite 3a) and still runs against real jobs; only the synthetic fixture is dropped. Revisit only if a future screen has progress/animation worth machine-verifying. Spec: archive/specs/FABLE_VISUAL_VERIFICATION.md.

TODO-243: Audit 26 renderer fetch sites with silent .catch(() => {}) — keep only on polling loops (STRUCTURE_REVIEW item 15)
Priority: Medium
Status: Done
Added: 2026-07-15
Closed: 2026-07-15
Description: gui_next renderer has 26 fetch calls swallowing errors via .catch(() => {}) (heaviest: ScreenScraper x5, ScreenPipeline x3, ScreenLBDIR x3, ScreenCollection x3). Fine for interval polls, wrong for user-initiated actions which should Toast. Audit each site; keep silent-catch only on polls. See archive/specs/STRUCTURE_REVIEW.md item 15.
Audited all 29 renderer silent-catch sites: 23 kept (mount-time/passive fetches, polls, 2 deliberate best-effort calls), 6 fixed to surface user-action failures (Pipeline copy-report toast, Scraper copy-log feedback, Library copied-claim gating, DbEditor loadSchema setStatus, Spectrograms stop toast, TapeMatch play-state revert). gui-check PASS.

TODO-244: STRUCTURE_REVIEW P1: regenerate PROJECT.md reference sections from code
Priority: Medium
Status: Done
Added: 2026-07-15
Closed: 2026-07-15
Description: Items 1-8 of instructions/STRUCTURE_REVIEW.md: 88 undocumented Flask routes, 14 undocumented tables, file tree omits gui_next/ + 11 backend modules, stale screens/IPC/port/GUI-conventions sections, stale data/pages refs. Prefer generating routes/schema/tree from code (@app.route decorators, CREATE TABLE statements, disk) so it cannot drift again. Also fold in: item 19 concert_ranker module listing (quality_score.py/text_features.py), item 12 error-shape convention note ({"error": ...} + JSON errorhandler, added 2026-07-15).
PROJECT.md reference sections regenerated from code (items 1-8 + item 19 listing + item 12 convention note): +428 lines — 78 routes, 12 schema blocks, file tree from disk incl gui_next/, screens/IPC/port/conventions sections rewritten, data/pages->data/site refs fixed. New tools/check_project_refs.py drift checker (294 routes, 62 tables, 24 screens, 42 modules -> 0 missing) wired into /session-close step 5. fingerprints/audio_tracks tables from the review don't exist in code — nothing to document.

TODO-183: Concert Ranker — audio quality scoring & ranking
Priority: Medium
Status: Done
Added: 2026-06-23
Closed: 2026-07-15
Description: New `concert_ranker/` package (repo root) that scores the audio quality of the user's
  own copies and ranks the best transfer of each show. The "scoring brain" (config/scoring/features/
  calibrate/audio.cache) arrived pre-built + synthetic-tested in the v1 package; this session wired it
  to the real machine per instructions/CC_CONCERT_RANKER.md — DONE: DB integration (lb/repo.py + USER
  tables quality_scans/quality_recording_metrics/quality_recording_scores), source-class derivation
  (lb/source_type.py), commentary mining (lb/commentary.py), real ffmpeg decode (audio/io.py),
  per-folder scan + producer/consumer staging loop (scan.py/runner.py, crash=scrap), recording_families
  ranking + standalone fallback (families.py), calibration harness orchestration (calibration.py), and
  the scan/calibrate/rerank/report CLI (cli.py). 11 pytest tests pass; verified end-to-end on real
  generated audio (scan→rank→rerank→report).
  CALIBRATION (done 2026-06-23): ran `calibrate` on a 117-show sample (73 AUD + 44 SBD), staged via
  /mnt/DATA2, recorded as scan_id 3. Replaced the first-principles SIGNED/SEVERITY/QUALITY band cutoffs
  + crowd_snr "buried" disqualifier in config.py with values fitted from the AUD percentiles (label-fires
  476→171; muddy/dull/boomy no longer fire on ~everything; harsh/hissy/thin/bright now functional).
  Source-class derivation switched to trust the curator entries.source_type column. Staging added to
  scan/calibrate CLI.
  ROUND 2 (done 2026-06-23): de-confounded harsh_ratio_db (now a local 2-5 kHz bump; rating rho
  +0.44->+0.06) and hiss_floor_db (now quiet-vs-loud HF persistence; rho +0.31->-0.52, correctly
  negative). Re-scanned the 117-show sample as scan_id 4, refit harsh/hiss bands — "hissy"/"harsh"
  now fire only on B-/C/D shows (zero A-tier false positives, verified against LB comments).
  ROUND 3 (done 2026-06-24): reworked dropout_count (isolated-discontinuity detection + worst-track
  aggregation; clean shows now 0, glitchy tracks surfaced) and hum_excess_db (50/60 Hz harmonic comb;
  no longer confounded by bass). Added decade-stratified sampler + `calibrate --by-decade`. Launched
  overnight scan_id 6 = 697 recordings across all 6 decades (all bad-tier included) for further iteration.
  ROUND 4 (done 2026-06-24): ran the overnight 697-show decade scan (scan_id 6, 696/697 ok), fixed a
  score_separation None-handling crash, and refit ALL bands + the dropout disqualifier (->6900, worst-
  track p95) from the 697-set into config.py. De-confounding held at scale (hiss -0.64 = top predictor);
  crowd-heavy recall restored. label-fires 1117->930; verdicts validated vs LB comments.
  ROUND 5 (done 2026-06-24): PER-DECADE bands implemented — config.DECADE_BANDS (1960s-2010s, AUD
  percentiles from scan_id 6); scoring.all_bands/explain_recording + families.rank_scan band each
  recording against its own era (global fallback when decade unknown). 'hissy' now ~10%/decade instead
  of vintage-over-flagged / modern-never-flagged. 13 tests pass.
  ROUND 6 (done 2026-06-24): PER-CLASS bands (hybrid). config.CLASS_BANDS["SBD"] + resolve_band_set();
  SBD/FM band hiss + tonal against soundboard norms. crowd_snr held GLOBAL/absolute for all classes —
  full per-class relativization wrongly made ~60% of soundboards read "crowd-heavy"; within-class
  fairness is already in the MAD-z ranking. 14 tests pass.
  ABSOLUTE SCORE (done 2026-06-24): concert_ranker/quality_score.py + config.QUALITY_MODEL — ridge
  model gives every recording a 0-100 score + A+..F grade (prepended to verdicts; stored as
  quality_recording_scores.abs_score/abs_grade). Middle filled via scan_id 7 (C tier 7->132).
  AUD MODEL REFIT (done 2026-06-25) on scan_id 8 = 2798 rated AUD (the full by-decade overnight
  scan, 6x the prior 466). 5-fold CV (3 seeds) to LB rating: Spearman 0.659, 75.6% within one tier.
  Predictors forward-selected from a 17-metric pool (alpha=0.3): hiss_floor_db, bass_ratio_db,
  mud_ratio_db, onset_clarity, directness, crowd_snr_db, harsh_ratio_db, presence_ratio_db — every
  weight sign matches its univariate direction (no confound). The old HF metrics (hf_ceiling/
  centroid/air/crest) dropped as collinear. The previous 466-fit "0.65" was small-sample-optimistic:
  it scored only 0.561 / 46%-within-1 on the full set, mostly from a mis-centered intercept (fit on
  a middle-focused sample vs the collection's true mean rank ~9.8). New model verified via the live
  predict_rank path: Spearman 0.661 / 75.9% in-sample; 16 tests pass.
  SBD QUALITY MODEL (done 2026-06-24, refit 2026-06-25): config.QUALITY_MODEL_SBD — dedicated ridge
  model for SBD/FM (predictors hiss_floor_db, hf_ceiling_hz, crest_factor_db, air_ratio_db,
  harsh_ratio_db, directness; AUD's mud_ratio_db/presence_ratio_db/spectral_centroid_hz/crowd_snr_db
  don't separate SBD tiers). Initial fit (2026-06-24) on 223 recordings (scans 3-7): Spearman 0.53,
  69% within one tier. Refit (2026-06-25, scan_id=9): 506 SBD+FM recordings all scanned with the
  current detector. dropout_count tested: rho=-0.077 (p=0.082), weight ~0 — not predictive with
  consistent detector values (old rho=0.375 was a scan-version artifact). Excluded. Same 6-predictor
  model, Spearman 0.562, 80.2% within one tier (5-fold CV, alpha=0.5). AUD model on same set:
  Spearman 0.429, 73.5% within one tier. 24 tests pass.
  FILTERING + FLOORS (done 2026-06-29, scan_id=18 = full-library rescan post hum-fix):
    - Non-concert recordings (studio/interview/tv/compilation/rehearsal/radio/soundcheck) excluded
      from scan worklist + rerank metrics (`concert_ranker/cli.py` `_NON_CONCERT_CATEGORIES` /
      `_filter_non_concerts()`); 469 entries removed (15630 vs 16099 rows).
    - hf_ceiling_hz forced back into QUALITY_MODEL as 10th predictor (w=+0.42, rho_uni=+0.341;
      forward selection had dropped it as collinear, but D/D-/F recordings showed 26-43%
      incidence of hf_ceiling < 5kHz vs 0.17% for A-tier). CV impact neutral.
    - Private/missing/nonexistent entries excluded (`_collection_worklist` LEFT JOIN lb_master
      filtered to lb_status='public', `_filter_non_public()`); xx-date (multi-date, day/month
      unknown) entries reclassified to 'compilation' tier-0 in `classify_entry_categories`
      (344 reclassified, 183 of them non-concert). 1377 non-public + 808 non-concert removed
      (13914 rows).
    - `_HF_FLOOR_RULES` hard ceiling caps added in `concert_ranker/quality_score.py`
      `_apply_hard_floors()` (post-`predict_rank()`): hf_ceiling_hz < 4000 Hz -> D- ceiling
      (rank 2); < 6000 Hz -> D ceiling (rank 3). D- now produced (26 recordings); D 1->150.
    - `_MIN_CONCERT_DURATION_SEC` = 1800s gate in `cli.py` (`_filter_short_recordings()`)
      excludes sub-30-min recordings from metrics (162 excluded). Final scored set: 13752 rows.
  REMAINING:
    - SBD-per-decade bands (deferred — sparse, esp. 2010s n=7); per-decade DISQUALIFIERS (still global).
    - dropout_count RETIRED AS MODEL PREDICTOR 2026-06-25. Reworked 2026-06-25 to detect
      3 defect types modelled on DFF (silence gaps / stuck samples / digipops). However the
      DFF pipeline (dff_vert_occ, 89% corpus coverage) supersedes it for model purposes:
      DFF drop/horz had near-zero rho; DFF vert_occ already captures the digipop signal with
      ground-truth data from the reference tool. No validation re-scan needed. Code kept
      in features.py — useful for per-recording defect display in the UI; not a model input.
    - POP/CLICK DETECTOR: the digipop arm of dropout_count covers single-sample anomalies
      (width-2 first-diff spike). A broader multi-sample click detector (2–20 samples, ~0.1–1ms)
      is NOT worth building for this corpus — DAT/cassette transfers are already well-covered by
      DFF vert_occ; vinyl clicks are rare here. Deferred/low-priority.
    - DFF ON LINUX (deferred, low priority): DFF is a Windows-only tool (sffog.com, 2009).
      New recordings added to the collection won't have pre-existing DFF HTML reports; for those
      LBs the model falls back to the training median (~2 verticals = A-/B+ level). Investigate
      whether DFF runs under Wine, or whether a comparable open-source tool exists, only if the
      fraction of unanalysed new recordings becomes large enough to matter.
    - DFF PIPELINE COMPLETE 2026-06-25: parse_dff_reports.py (12,523 LBs in dff_reports);
      dff_vert_occ = log1p(vert_occ) added to QUALITY_MODEL via forward selection — 7th
      predictor, CV rho 0.659→0.664 (+0.005), weight -0.1274; injected at rerank time by
      _inject_dff() in cli.py (89% scan_id=8 coverage; falls back to model median). Scan_id=8
      reranked. fitting script: tools/fit_aud_quality_model.py.
    - hum_excess_db FIXED 2026-06-25: root cause was PSD frequency resolution (nperseg=4096,
      Δf≈5.4 Hz) — G1 bass (49 Hz) and 50 Hz mains shared the same bin; 100 Hz and 250 Hz
      harmonic windows were EMPTY (no bin within ±2 Hz), making detection unreliable. Fixed
      with dedicated high-res Welch (nperseg=sr×2, Δf=0.5 Hz) and tight ±0.5 Hz peak window.
      Synthetic tests pass. RE-SCANNED 2026-06-26/27 (scan_id=18, full-library scan, fixed
      detector) — confirmed negative rho(hum_excess_db, rating_rank) = -0.213 (n=11723 AUD,
      p=2.4e-120; no nulls). Direction matches expectation (more hum -> worse rating).
      EVALUATED 2026-06-30 (`tools/fit_aud_quality_model.py --scan-id 18`, n=11723): full
      forward selection over the 17-candidate pool does NOT pick hum_excess_db — air_ratio_db/
      onset_clarity/crest_factor_db/hiss_floor_db/directness/dff_vert_occ/brickwall_score/
      hf_ceiling_hz already cover its signal. Isolated test (current 10 production predictors
      +hum_excess_db, no reshuffle) on the same scan: CV rho 0.6674->0.6696 (+0.0022, right at
      the 0.002 inclusion threshold), within-1 +0.07pp — within noise, not worth the added
      complexity. NOT added to QUALITY_MODEL. Closed.
    - SIDE FINDING (2026-06-30) — EVALUATED, DECLINED, CLOSED: the CURRENT production
      QUALITY_MODEL's 10 predictors score CV rho=0.6674 on scan_id=18 (full-library, post-filter
      corpus, n=11723) vs the documented 0.659-0.664 fit on scan_id=8 (n=2799) — most of that gap
      is dataset size/cleanliness, not predictor choice. A full forward-select refit on scan_id=18
      reaches rho=0.686/within-1=84.9% with a DIFFERENT 8-predictor set (drops bass_ratio_db/
      mud_ratio_db/crowd_snr_db/harsh_ratio_db/presence_ratio_db; adds air_ratio_db/
      crest_factor_db/brickwall_score) — isolated from the dataset effect, the predictor swap
      itself is only +0.019 rho / +0.16pp within-1 over running the CURRENT predictors on the
      same scan_id=18 data. DECISION: too small a gain for the blast radius (would re-rank all
      ~13,752 scored recordings and change which signals drive every score) — not applied.
      config.py unchanged. No further action.
    - lossy_flag never fires — NOT calibratable without labeled known-lossy files; needs a handful of
      known-lossy recordings to tune the 25 dB brick-wall. Parked/inert.
    - SIBILANCE DETECTION implemented 2026-06-30, calibration OPEN QUESTION (see below):
      `concert_ranker/features.py` `_sibilance_native()` produces real `sibilance_ratio_db`
      (native 5-9 kHz band local excess vs its flanking bands — 2-5 kHz below, 9-14 kHz above)
      and `sibilance_crest` (loudest-window vs median-window excess in the band, from
      `NativeProbe.window_psds_db`). Wired into `extract_hf_native()`; the `test_pipeline.py`
      stand-in (`sibilance_ratio_db = harsh_ratio_db`) removed. `POLARITY`/`SEVERITY_BANDS`/
      `FAMILY_METRICS["tonal"]`/calibration `_FIT_METRICS` already referenced `sibilance_ratio_db`
      and needed no changes. 6 new tests in `tests/test_concert_ranker.py` (synthetic NativeProbe
      PSDs). Neither metric is in `QUALITY_MODEL` yet.
      CALIBRATION INVESTIGATION (2026-06-30, scan_id=20 then 21, 107 recordings each, ~19 min/scan):
      First pass used a plain `sib - ref_mid` ratio — found it correlated POSITIVELY with rating
      in all 4 source classes (rho +0.50 to +0.67), the opposite of its polarity=-1. That's the
      same overall-brightness confound `harsh_ratio_db` had pre-ROUND-2 (brighter recordings rate
      higher in this corpus — see `hf_ceiling_hz` rho=+0.80 AUD). Rewrote to the local-excess form
      above (mirroring the proven `harsh_ratio_db` fix) and re-scanned (scan_id=21): rho dropped
      but stayed positive (+0.50 SBD/+0.50 AUD/+0.57 UNKNOWN; FM not significant). Root cause
      found from the scan_id=21 per-recording data WITHOUT a third rescan: when `hf_ceiling_hz`
      falls inside/near the sibilance band, the band + flanks read noise floor asymmetrically
      (the lower 2-5 kHz flank straddles the ceiling and still carries real signal; the band and
      upper flank don't), producing deep spurious-negative values for band-limited (low-rated)
      recordings — an `hf_ceiling_hz` artifact, not sibilance. Splitting scan_id=21 by ceiling:
      recordings with `hf_ceiling_hz` < 9000 show rho≈0 (pure floor noise, AUD 0.0/UNKNOWN -0.20);
      recordings with `hf_ceiling_hz` >= 9000 (real spectral content in-band) still show rho=+0.34
      (p=0.005, n=66 pooled) — weaker but not fully neutral, possibly an irreducible residual of
      the same brightness-correlates-with-source-quality pattern `air_ratio_db`/`hf_ceiling_hz`
      already carry in this corpus. `sibilance_crest` has NO such problem — validated cleanly in
      BOTH scans with the correct sign (rho -0.34 to -0.65, p<0.05, SBD/AUD/UNKNOWN).
      DECISION NEEDED (not yet made): (a) gate `sibilance_ratio_db` to NaN below ~9000 Hz ceiling
      and re-scan once more to see if the residual +0.34 is an acceptable "useful but imperfect"
      tonal metric, (b) drop its defect framing — set polarity=0 (informational, like
      `air_ratio_db`) and lean on `sibilance_crest` as the real sibilance signal, or (c) something
      else. Code currently left as the local-excess form (b above's polarity=-1 unchanged) pending
      this decision — do not wire `sibilance_ratio_db` into `QUALITY_MODEL` or trust its
      `SEVERITY_BANDS` labels until resolved.
    - dynamic_range_dr from the NativeProbe still not produced by the scan.
    - Polish band-label phrasing; GUI surface for quality scores/verdicts (backend + CLI only so far).
  GUI QUALITY TAB (2026-07-01): `/api/quality/<lb>` now also returns a banded `metrics` sub-dict
  (stereo/mono + width, clip_fraction, crowd_snr_db, bass/mud/harsh tonal ratios, source-type flags)
  read from `quality_recording_metrics.metric_json` and banded via `concert_ranker.scoring.band_metric()`
  (`backend/app.py:_quality_metrics_for()`); `DetailPanel.tsx` Quality tab renders these as tone-colored
  meters (`QualityMetricsPanel`/`MetricBar`/`FlagChip`) below the LB Rating/AI Quality Index tiles.
CLOSED 2026-07-15 (tj sign-off: remaining items not worth the value). Core pipeline shipped and in production since 2026-06/07: scan/calibrate/rerank/report CLI, per-decade + per-class bands, AUD model (CV Spearman 0.66) + SBD model (0.56), DFF integration, filtering + hard HF floors, 13,752 recordings scored, GUI Quality tab. Closing action: sibilance_ratio_db demoted to informational (POLARITY 0, SEVERITY_BANDS entry + tonal-family fusion removed) — never de-confounded from brightness (+0.34 rho above 9 kHz ceiling; hf_ceiling artifact below); sibilance_crest (validated, rho -0.34..-0.65) kept as the sibilance defect signal, polarity -1. WON'T-DO: sibilance_ratio_db 9kHz-gate rescan, SBD-per-decade bands (sparse), pop/click detector, DFF-on-Linux, lossy_flag calibration, dynamic_range_dr production, band-label phrasing polish. 49 tests pass.

TODO-214: TAPER phase 3 — Layer 2 token-profile fingerprints (inferred tier)
Priority: Low
Status: Done
Added: 2026-07-09
Closed: 2026-07-15
Description: FABLE_TAPER_ATTRIBUTION.md §4.3/§6 phase 3: per-taper token profiles (>=~8 attributed entries), write 'inferred' rows above a precision threshold calibrated against held-out confirmed entries (>=~90%). Deliberately sequenced after phase 2 (shipped 2026-07-09) so its output is reviewable via the DetailPanel Taper tab + 'needs review' filter. Never renders a pill (confirmed-only per spec §7).
Won't-ship (tj decision 2026-07-15): Layer 2 fully implemented, tested (tests/test_taper_fingerprints.py, 44/44) and calibrated, but gated OFF via taper_fingerprints.LAYER2_ENABLED=False — 96.2% holdout precision does not transfer to the unattributed pool (~60-75% by spot-check; profiles latch onto era/setlist vocabulary, formatting style, format boilerplate; era-matched and gear-only variants prototyped, leakage persists). Revisit options documented in WORK_PACKAGE_2026-07-14.md Session 6 (rare-token evidence gate, or curator suggestion queue); TODO-213 curation growth may improve the source set. Spec FABLE_TAPER_ATTRIBUTION.md moved to archive/specs/.

TODO-226: Surface BobTalk + Olof narrative in GUI (search, show pages) and add Olof/bobserve.com credits to About screen
Priority: Medium
Status: Done
Added: 2026-07-10
Closed: 2026-07-14
Description: Two parts. (A) BobTalk surfacing — depends on TODO-162 P2 (olof_events.bobtalk already in spec schema): full-text search over bobtalk + notes (backend endpoint, e.g. /api/olof/bobtalk_search with LIKE or FTS5), display the night's BobTalk quote + Olof notes + NET concert # on gui_next show pages; optional 'on this day' widget from olof_chronicle later. (B) Attribution — independent, can ship NOW: add credit to Olof Bjorner and bobserve.com (source: 'About Bob', https://www.bobserve.com/olof/) in the gui_next About screen credits section, alongside existing setlist.fm/bobdylan.com credits; run /gui-next-i18n after copy change. Part B should land with or before the first Olof-derived data appearing in the GUI.
Complete 2026-07-14. Part B (Olof/bobserve + setlist.fm/bobdylan.com credits, About screen) shipped 07-11. Part A show-page surfacing (BobTalk quote, notes, NET concert #, chronicle, new tapes) had already shipped with the TODO-162 P5b Olof tab in DetailPanel — the entry text was stale. The genuinely missing piece, BobTalk/notes full-text search, shipped 0d277297: GET /api/olof/bobtalk_search (LIKE, escaped wildcards, snippets, bobtalk-before-notes ordering, 10 tests) + BobTalkSearch dropdown in the Library performance lens (debounced, results jump to the show's detail panel, not-in-library dates disabled) + de/fr/es/it/nl locale sync (d2e50aa0). Optional 'on this day' chronicle widget deliberately not built — re-file if wanted.

TODO-223: Venue gazetteer table — one curated coordinate per distinct venue, incl. demolished venues
Priority: Medium
Status: Done
Added: 2026-07-10
Closed: 2026-07-14
Description: Follow-on to TODO-220/222. Shows repeat venues, so build a venue-level coordinate table (e.g. venue_geocoded: venue_norm, city, lat, lon, source, confidence, manual_override, note) keyed by normalized (venue, city) — solve each of the ~1000-1500 distinct venues ONCE and every show/entry at that venue inherits the pin; manual fixes persist forever. Resolution ladder per venue: (1) bounded Nominatim venue-name search near the setlist.fm city coord (TODO-222 step 2); (2) Wikidata SPARQL by venue label + city (P625 coordinates) — covers DEMOLISHED notable venues (old Boston Garden, Chicago Stadium, historic theaters) that Nominatim/OSM lack because OSM only maps what exists now; (3) one-time enrichment pass for the tail: find historical street address (research/LLM), then Nominatim STRUCTURED query (street=..., city=...) — street grids outlive buildings; sanity-check result lands within ~20km of city coord to reject bad addresses; (4) fallback = setlist.fm city coord, confidence=city. place_manual() should write into this table too so a manual venue fix applies to all dates at that venue. Map screen: flag city-level-only pins so precision can be improved incrementally.
All 3 bites shipped 2026-07-14: venue_geocoded table + seeding (8c9e27f7), resolution ladder (6d7af58d), geocoder wiring + map city-level flag (609aec6b) + resolve_venues per-venue-commit lock fix (d1f49dc9). Manual venue fixes propagate venue-wide via place_manual. Operational tail: full resolution batch running at close (~2h, per-venue commits, durable); then trigger geocoder run_batch so the 6,584 un-geocoded locations inherit pins. TODO-239 (setlist.fm city-coord backfill) remains the open anchor-quality upgrade.

TODO-233: LISTENING §2 follow-up — expand A/B eligibility beyond reference/aligned speed kinds
Priority: Medium
Status: Done
Added: 2026-07-13
Closed: 2026-07-14
Description: Only ~1/3 of sources qualify for aligned A/B listening (TODO-231 v1: both sources must be speed_kind reference/aligned in their latest common run), so most pairs on ScreenTapeMatch show 'Not cleanly aligned for A/B listening yet'. Re-running tapematch does NOT help: the 2026-07-06 confidence gate (commit 936e0a64, ratio_confidence_min=6.0) made classification stricter — June-script runs were 34% eligible, July-script runs 28%, with speed-unknown (1,406 sources) absorbing most of what the old script called constant-speed-offset (1,744 -> 103). Expansion order: (1) constant-speed-offset — the time mapping IS known (rate + offset), so backend/ab_clips.py can scale t per source (t*rate + offset) and optionally ffmpeg-resample (atempo/asetrate) the clip to reference speed; check what rate detail observations.db sources rows / run archives store per source. (2) staircase/splice — needs per-segment offsets from run archive lag curves; substantially more work. (3) speed-unknown — unservable without new analysis; out of scope. Also handle the stale-label asymmetry: pairs eligible only via an old June run may carry 'aligned' labels the confidence-gated script would demote to speed-unknown — consider trusting only post-936e0a64 runs for eligibility, or re-verifying old 'aligned' labels. Related: [TODO-232] auto-pick start point.
  DONE 2026-07-14 — part (1) constant-speed-offset: served from the sources table alone (rate = 1 + speed_ppm/1e6, offset = trim_head_sec — no run-archive parsing). ab_clips.speed_factor()/raw_take_sec() + a factor arg on source_offset() generalise the map to `trim_head + t*factor`; _finalize_clip() speed-corrects the raw span to reference via asetrate/aresample (only above 50 ppm). Stale-label asymmetry resolved via is_run_eligible() — only runs >= 2026-07-06 (post-936e0a64) count, enforced in generate_ab_clips (409) and the pairs ab_eligible enrichment.
  REMAINING — part (2) staircase/splice: BLOCKED on [TODO-235] (per-segment lag curves are not persisted — investigated 2026-07-14); part (3) speed-unknown (out of scope, no time mapping exists).
Closed by rescope 2026-07-14: part (1) constant-speed-offset shipped 2026-07-14 (ab_clips speed_factor/raw_take_sec, is_run_eligible post-936e0a64 gate). Part (2) staircase/splice is fully tracked under TODO-235 (persist per-segment lag curves) and continues there. Part (3) speed-unknown declared out of scope (no time mapping exists).

TODO-179: Consider removing the top bar to gain vertical space
Priority: Low
Status: Done
Added: 2026-06-22
Closed: 2026-07-14
Description: Tentative idea (user said "maybe") — consider removing the Topbar component
  (gui_next/src/renderer/src/components/AppShell.tsx:565+, breadcrumbs + actions, 52px height)
  to reclaim vertical space for screen content. Needs a decision on where breadcrumbs/
  per-screen actions would go instead (e.g. fold into each screen's own header) before
  actually removing it — not yet committed, just flagged as worth considering.
Won't-do (user decision 2026-07-14): was a tentative 'maybe' from 06-22. If the vertical-space itch returns, re-file with a concrete decision on where breadcrumbs/per-screen actions move.

TODO-209: Ledger duplicate-ID audit — 17 TODO + 22 BUG header IDs reused across open/done files
Priority: Low
Status: Done
Added: 2026-07-08
Deferred (2026-07-09): report re-run and reviewed — all 39 ids sit in closed/archived
  entries and each renumber needs manual cross-ref attribution (hours, cosmetic only).
  Out of scope for the 7/09–7/12 window (WORK_PACKAGE_2026-07-09).
Progress (2026-07-08): audit script shipped — tools/ledger_dedup.py (report-only default;
  --apply exists but is experimental and unused). Report finds 21 duplicated BUG ids and the
  TODO set, proposes keep/renumber per entry, and lists every cross-reference (CHANGELOG,
  archive, other ledger files) that needs manual attribution before renumbering. Remaining
  work: review the plan, attribute shared cross-refs, then renumber via next-id.
Closed: 2026-07-14
Description: Found while closing TODO-198 (2026-07-08): header-line grep (^TODO-N / ^BUG-N across the open+done pairs) turns up 17 duplicated TODO ids (024, 086, 102, 106-113, 140, 151, 153-155, 198) and 22 duplicated BUG ids (107-118ish, 167, 168, 175, 176, 193, 195, 200, 214-218). Almost all are low-numbered and predate tools/ledger.py (added 2026-07-07, TODO-205) — legacy manual-numbering debt from before next-id existed. TODO-198 was the one recent exception: its number was hand-set rather than assigned via next-id, bypassing the tool's own duplicate protection (_collect_ids scans both open+done files correctly, so the tool itself cannot produce a collision). Fix requires, per id: confirm which of the N entries is authoritative (check dates/content), grep every cross-reference (CHANGELOG.md mentions, [[TODO-NNN]]/[[BUG-NNN]] links in other entries, instructions/ docs) before renumbering the duplicate(s) via next-id, then verify no reference breaks. Do this as a batch script, not by hand — 39 ids is too many for manual edits to stay safe. Low priority: cosmetic/traceability issue, not a functional bug.
Won't-fix (user decision 2026-07-14): all 39 duplicated ids sit in closed/archived entries, ledger.py next-id prevents new collisions, and the renumber needs hours of manual cross-ref attribution for zero functional gain. tools/ledger_dedup.py (report mode) remains available if it ever matters.

TODO-281: Python best practices — BP document and code review
Formerly: TODO-109 (duplicate, opened 2026-06-03)
Priority: Low
Status: Done
Added: 2026-06-03
Closed: 2026-07-14
Description: Create a BEST_PRACTICES.md document summarising agreed Python conventions for
this project. Then do a pass over existing backend files to apply improvements: add missing
type hints to older public functions (db.py, app.py, etc.), break up oversized functions
(e.g. init_db), remove late imports, and fill in missing docstrings on exported functions.
Start with db.py as the reference — it was rated 8/10 and has the most surface area.
Note: BEST_PRACTICES.md written 2026-06-09. ruff + pre-commit configured 2026-06-09.
Code-pass over backend files deferred. 36 pre-existing ruff violations remain (E701 x12,
B023 x9, F841 x5, B905 x3, B007 x2, B904 x2, LOG015 x2, F821 x1) — will surface as
blockers when those files are next edited. E501 suppressed in pyproject.toml until then.
Closed 2026-07-14 (user decision): BEST_PRACTICES.md + ruff/pre-commit shipped 06-09 and enforce the bar on every edit. The 36 pre-existing ruff violations listed here no longer exist — verified 2026-07-14 (ruff check clean across backend/, full pytest 752 passed / 5 skipped); the pre-commit auto-fix hook and ~15 feature commits since 06-09 eliminated them incidentally. The open-ended retroactive type-hint/docstring/refactor pass is declined as churn.

TODO-228: Olof 2022+ chronicles are PDF-only — fetch + extract appendix setlists from PDFs
Priority: Medium
Status: Done
Added: 2026-07-10
Closed: 2026-07-14
Description: P4 finding: bobserve.com publishes 2013+ Yearly Chronicles as PDF only (except 2016 HTML) — chronologies.htm links '2022 Philosopher Pirate.pdf' … '2025 …pdf'. olof_fetcher mirrors HTML only, so the P4 appendix path (2022+ setlists -> olof_events/olof_songs synthetic IDs, backend/olof_chronicle_parser.py) is dormant: 0 synthetic events. Needed to extend setlist coverage past DSN's 2021 cutoff (spec §2.3/§6 P4; feeds TODO-224/225 for recent shows). Scope: fetch chronicle PDFs into the mirror + PDF text extraction feeding the existing appendix parser; also revisit _is_show_para false-positive risk on full-page scans when real 2022+ content arrives.
Shipped 2026-07-14: the PDF premise didn't hold — extracting real 2022/2023 chronicle PDFs found
  no per-show setlists at all (a calendar diary + a bare tour-itinerary table only). bobserve.com's
  own current site instead publishes a full setlist database, one page per show at
  /setlist?event=<id>, with real per-song setlists incl. cover credits, confirmed against real
  2022 (Oslo) and 2023 (NYC) pages. Built backend/bobserve_fetcher.py (eventsperiod?period=<year>
  index -> per-event page mirror; event ids are NOT chronologically assigned so the index is the
  only reliable discovery path) + backend/bobserve_parser.py (parses each page's
  data-clipboard-text blob into olof_events/olof_songs, source='bobserve', event_id =
  9,000,000 + bobserve's own id). Full crawl 2022-2026: 391 pages, 0 fetch errors -> 391 events /
  6137 songs; 373 pages clean, 18 partial all legitimate (15 not-yet-played 2026 shows, 3 non-dated
  entries). The chronicle-appendix path (source='chronicle_appendix') stays superseded/dormant for
  its documented reason. Feeds TODO-224/225 with no further wiring (existing /api/olof/date,
  /api/olof/event, and the fingerprint scan query olof_events/olof_songs unfiltered by source).

TODO-222: Better venue coordinates — capture setlist.fm city coords + bounded Nominatim venue search
Priority: Medium
Status: Done
Added: 2026-07-10
Closed: 2026-07-14
Description: Nominatim free-text is weak on venue names (especially historic/renamed venues). Improvements, cheapest first: (1) setlist.fm API already returns venue.city.coords.lat/long (and venue.city.stateCode) in every setlist response — backend/setlistfm.py currently discards them and setlistfm_shows has no coord columns. Add city_lat/city_lon (+ state) columns (PRAGMA table_info guard per repo SQLite rules), store on scrape, backfill via one re-scrape or the API. Gives a guaranteed city-level coordinate with zero geocoding. (2) Two-step venue lookup: geocode/lookup the city first (from setlist.fm coords or Nominatim), then re-query Nominatim for the bare venue name with viewbox=<~30km box around city>&bounded=1 — venue-name hit rate improves dramatically when spatially constrained. (3) Optional last resort for famous venues: Wikidata SPARQL (P625 coordinate) by venue label. Fold into the TODO-220 cascade: bobdylan venue string -> bounded venue search near city -> setlist.fm city coords (confidence=medium, source='setlistfm_city') -> city string geocode. Respect Nominatim 1 req/s throughout; setlist.fm API needs the existing API key + its own rate limit.
Shipped 2026-07-14: setlistfm_shows gains city_lat/city_lon/city_state (TODO-222 step 1, zero-geocoding city pin from the setlist.fm API); geocoder cascade (TODO-220) gains a bounded Nominatim venue-name search around that city coordinate (source=bounded_venue) plus a direct setlistfm_city fallback pin when all Nominatim attempts miss (step 2). Step 3 (Wikidata SPARQL for demolished venues) deferred to TODO-238's venue-level table, which already plans it. 700 tests passed.

TODO-213: Show-pick / badge data curation — weight tuning pass on pick_rank + attribution signals
Priority: High
Status: Done
Added: 2026-07-09
Closed: 2026-07-14
Description: tj eyeballed the new Library badges (2026-07-09, RANKING phases 3-4 ship): verdict 'lots of obviously wrong badges but more are accurate' — the pipeline works but the underlying derived data needs curation before the badges are trustworthy. Matches FABLE_UNIFIED_RANKING (now archive/specs/) §8 acceptance note: pick disagreements are a weight-tuning session, not a bug. Likely levers: picks.py term weights (§4), taper_attributions conflicts (168 flagged rows), curated-list vintage, stale/absent quality scans. Approach: collect concrete wrong-badge examples from tj first (which LB, what was wrong), then trace each through evidence_json (the Picks tab shows the full trail per recording) before touching weights. CLARIFIED 2026-07-10: tj says the wrong badges he saw were TAPER NAME badges, not show-pick badges — start the curation pass with taper_attributions (the 168 flagged conflicts + _KNOWN_TAPER_ALIASES coverage), not picks.py weights.
PROGRESS 2026-07-13 (taper_attributions curation pass, via /taper-review page): tj worked the conflict queue (68 confirm/reject decisions) and named a repeating pattern — NON-TAPER CREDITS colliding with real tapers. Rule captured in code (_NOT_TAPER / _KNOWN_TAPER_ALIASES in backend/db.py): (1) `lk` is a curator, (2) `captain acid` remasters, (3) `jtt` transfers/masters ("Mastered to Digital by JTT") — all three excluded from the taper universe, so a mention colliding with a real taper (e.g. LB-1945: ltd vs captain acid) auto-resolves to the real taper with NO conflict, no curation. (4) `cb master` renamed to canonical `cb` (cb is the taper; "master" = a master tape from cb) — 185 lineage + 19 confirmation rows migrated. Full recompute run + DB backed up (data/backups/…_pre_todo213_curation.db). Then removed `robert` from _KNOWN_TAPER_ALIASES entirely (generic bare token matching songwriter credits "Robert Hunter"/"Robert Friemark"; 179/198 false), and added a MENTION-DOWNGRADE rule to taper_attribution._propagate_strong: a bare mention (Layer 0's only non-confirmed tier) no longer conflicts against a family's single confirmed series/explicit taper — strong wins silently, mention member flood-filled to it (spec §4.2). Conflict queue arc: 121 stale 07-09 (~191 fresh) → 161 (non-taper credits+cb) → 126 (robert) → 53 (mention-downgrade); ~1200 spurious rows dropped. REMAINING 53 = (a) 31 genuine MENTION-vs-MENTION ambiguities — the real /taper-review hand-curation queue; (b) 22 SERIES-vs-SERIES (two real tapers on one family, e.g. ltc vs ltg, net taper a vs net taper i) — genuine, point at tapematch family OVER-MERGING (family-split review, different subsystem, NOT a wordlist fix). Next: keep working the review queue + escalate the 22 family over-merges to tapematch calibration.
PROGRESS 2026-07-14 (conflict queue cleared): split the queue by kind — added `_is_series_vs_series` + a `conflict_kind` filter (`list_attributions`) and pointed /taper-review at `conflict=1&kind=mention` so the 22 series-vs-series (TODO-234, un-pickable in the hand queue) no longer appear. Added a "can't determine" verdict for genuine historical two-taper conflicts (same recording, two documented tapers, no ground truth): `mark_unresolved()` + `POST /api/tapers/attributions/<lb>/unresolved` + `_apply_unresolved` (sticky across recompute, suppresses every taper → no pill), and a review-page button. Bulk-parked all 31 mention-vs-mention as 'unresolved' (DB backed up: data/backups/…_pre_unresolved_bulk.db) — hand queue now EMPTY. taper_confirmations ledger: 58 confirm / 10 reject / 31 unresolved. Attribution-curation portion of TODO-213 is DONE; what REMAINS under TODO-213 is the show-pick/badge WEIGHT-TUNING pass (needs tj's concrete wrong-badge examples first) and pushing the finalized curation into badges via /api/derived/recompute. The 22 series-vs-series stay open under [TODO-234].
Done 2026-07-14. The attribution-curation half shipped (non-taper credit filtering, mention-downgrade, cb-master rename, conflict-queue split by kind, 'can't determine' verdict; mention queue cleared to empty). The remaining show-pick/badge WEIGHT-TUNING pass is deliberately NOT pursued: tj's call — only ~22 taper-badge conflicts remain, all series-vs-series and well understood, owned by [TODO-234] (tapematch family over-merge), not a weight-tuning problem. Taper badge state is trustworthy enough; no further action needed here.

TODO-232: LISTENING §2 follow-up — auto-pick A/B clip start point (quiet vocal passage) + RMS level matching
Priority: Medium
Status: Done
Added: 2026-07-13
Closed: 2026-07-14
Description: TODO-231 v1 shipped with manual t_sec only (GUI defaults to 0s = start of performance time). Original spec (archive/specs/FABLE_LISTENING_INSIGHT_IDEAS.md §2) called for auto-picking t when not given, per the LB curator method (TODO-187): a 15-30s quiet vocal passage. Method: decode one side of the pair via the ranker ffmpeg path (concert_ranker/audio/io.py), build a TrackCache (concert_ranker/audio/cache.py — per-frame STFT, frame_energy_db, quiet-frame mask); score candidate ~20s windows where broadband energy is low (musically quiet) but vocal/speech-band (1-4 kHz) level sits well above the mid-band crowd floor (cf. extract_clarity/extract_crowd in concert_ranker/features.py); skip first/last ~60s (tuning/applause); return best window's performance-time t. Backend: POST /api/ab_clip accepts omitted t_sec and auto-picks; GUI start field pre-fills with the picked value so the user can still override. Also from spec, not shipped in v1: RMS level-match the two clips before serving.
  DONE 2026-07-14 — RMS level-match: every served clip is normalised to AB_RMS_TARGET_DBFS=-20 (ab_clips._measure_rms_dbfs via ffmpeg volumedetect + compute_gain_db) with a no-clip peak ceiling and a 30 dB max-gain cap; independent-to-fixed-target so single-clip caching stays pair-independent.
  REMAINING — auto-pick start point (quiet-vocal-passage detection via concert_ranker decode/STFT + GUI start-field pre-fill). This is the larger half and pulls in the ranker audio pipeline.
DONE 2026-07-14. Part 1 (RMS level-match) + Part 2 (auto-pick quiet-vocal start point via concert_ranker TrackCache scoring + GUI blank-means-auto prefill) both shipped. Backend: ab_clips.pick_start_frame/auto_pick_t_sec/_resolve_auto_t_sec; POST /api/ab_clip t_sec now optional. GUI: AbPlayerPanel auto placeholder + response prefill. 37 tests + real-ffmpeg smoke + gui-check green.

TODO-212: Recording-lens pick/grade/curated badges + combined 'any curated pick' view
Priority: Low
Status: Done
Added: 2026-07-09
Closed: 2026-07-13
Description: Deferred from TODO-186's close (2026-07-09, RANKING phase 4): pickRank/absGrade/curated only ride the extended /api/library/performances payload, so the badges/filters shipped on the Performance lens only. The flat Recording lens sources rows from /api/search + /api/collection/prefetch, which carry none of these fields. To surface them there: either extend /api/search's payload or add a client-side merge endpoint (the /api/tapematch/families pattern). Also deferred: a combined 'any curated pick' filter view (TODO-186 listed it; only per-curator views shipped). [2026-07-10: the GET /api/picks?date= item shipped with the tonight-card session (70392d14) — show_picks.concert_date_iso now populated, ISO reconciliation done. Remaining scope is the Recording-lens badges + combined view only.]
Shipped: backend get_pick_badges() + GET /api/library/badges (flat lb_number->badge map, reuses get_performances loaders); recording lens merges it by lb_number client-side (F4 families/prefetch pattern) and renders star-recommended/curated/absGrade/confirmed-taper badges; perf lens gains combined 'Any curated pick' (curatedAny) view. i18n synced. gui-check PASS.

TODO-187: Concert ranker / project — document LB rating philosophy and artifact taxonomy
Priority: Low
Status: Done
Added: 2026-06-25
Closed: 2026-07-13
Description: The LB site's two "what the information means" pages define the authoritative
  semantics behind the rating scale and the controlled vocabulary used in recording descriptions.
  This knowledge should be captured in a project document so it informs future feature
  development, calibration decisions, and new contributor onboarding — rather than living only
  in the source HTML of a page with a self-signed certificate and cp1252 encoding.

  Sources:
    - http://www.losslessbob.wonderingwhattochoose.com/LosslessBob-what.html
    - http://www.losslessbob.wonderingwhattochoose.com/LosslessBob-what-images.html

  Content to document:
    1. Rating scale semantics (from what.html):
         A+ / 5 = outstanding — casual Bob fans can enjoy
         A / A- / 4 = excellent — casual fans can enjoy
         B+/B/B- / 3 = very good — "a little more into Bob" needed
         C+/C/C- / 2 = average/good — serious devotees only
         D+/D/D- / 1 = poor — completionists only; "probably listened to once"
         F / 0 = very poor — completionists only
       These map exactly to RATING_RANK in `concert_ranker/calibrate.py:27`.
    2. Comparison methodology (from what.html): 15–30s sample from a quiet vocal passage,
       levels matched, bias toward warmer/less harsh sound; binaural > cardioid; wider capture
       > narrower. Most remasters that fiddle with tone add harshness; clipping / midrange boost
       = bad; vocal peaks clipping = especially penalised.
    3. Rating subjectivity caveats: can drift ±1 letter tier across sessions; more likely to
       move down by one tier than up; up moves ≤ 1 sublevel. Not all recordings have letter
       ratings (older ones may only have numeric 0–5).
    4. Audience annoyance policy: brief/resolved talking/singing not cited; noted when
       persistent enough to be annoying.
    5. Full artifact taxonomy (from what-images page) — all 17 named artifact types with their
       spectral/waveform signatures and quality implications (DAT, cassette, mini-disc "lego
       parapets", floating parapets, 32k DAT, digital clipping, limiting, brickwalling,
       compression, digi-pops, discontinuity pop, square wav static, digital drops, between-track
       gap, mic hit, TV band, high-end streaking).
    6. EAC match note: "exact eac match" or "close eac match" in description = recording is a
       CDR rip of a prior version, offers nothing new. The ranker could use txt_eac_match as a
       strong negative feature (see [[TODO-188]]).

  The document should also include the 22 reference image filenames and what each depicts,
  since the images add visual precision the text alone doesn't convey:
    lb_dat_spectral_view.JPG — full-spectrum DAT benchmark (reference "good" state)
    lb_cassette.JPG — dense HF noise above 18k, fuzzy grain vs. clean DAT
    lb_parapet.JPG — continuous alternating step ceiling at 15-17k (mini-disc staircase)
    lb_floating_parapet.JPG — scattered rectangular islands at irregular intervals (MP3/streaming)
    lb_dat_at_32k.JPG — perfectly clean wall at 16kHz, completely black above (most distinctive)
    lb_clipping.JPG — flat-topped peaks at 0dB
    lb_limiting.JPG, lb_limiting2.JPG — rounded/plateaued peaks, two asymmetry examples
    lb_brickwall.JPG/.2/.3 — diagonal/curved lines filling the VALLEYS BETWEEN peaks
    lb_heavily_compressed.JPG — solid rectangle waveform at full-track zoom (no dynamics)
    lb_heavily_compressed_before.JPG — natural dynamic range on same track pre-compression
    lb_digipops.JPG — isolated narrow high-amplitude spikes above quiet music
    lb_discontinuity.JPG — abrupt step-change in signal level (not silence, a DC jump)
    lb_square_wav_static.JPG — repeating rectangular/square waveform shapes (DAT error)
    lb_drops.JPG — multiple multi-second silence segments through a track
    lb_gap.JPG — abrupt step in noise floor level at a precise timestamp (sector boundary)
    lb_mic_hit.JPG — single-channel only spike (other channel flat); distinguishes from digipop
    lb_tv_band.JPG — thin horizontal stripe at 15-16k pulsing in brightness over time
    lb_high_end_streaking.JPG — chaotic vertical noise above 15k during loud passages
    lb_high_end_streaking_done_right.JPG — same track, clean professional transfer (no streaks)
  Images are from http://www.losslessbob.wonderingwhattochoose.com/lbjpg/ and were downloaded
  2026-06-25 (the site uses self-signed HTTPS and cp1252 encoding; curl -sk required).
  Suggested location: `concert_ranker/LB_KNOWLEDGE.md` (new file). Keep it factual/reference,
  not opinionated — this is the curator's own words, not our interpretation.
  Relates to: [[TODO-188]] (text features use this vocabulary), [[TODO-189]], [[TODO-190]], [[TODO-191]].
Verified complete: concert_ranker/LB_KNOWLEDGE.md diffed 1:1 against both live LosslessBob 'what-it-means' source pages (rating scale, comparison methodology, EAC convention, notes policy, all 17 artifact terms / 22 reference images). Doc already existed and needed no edits; local cache (2 HTML + 22 JPGs) present.

TODO-225: Setlist fingerprinting — identify entries with garbage/'various' metadata via Olof setlist match
Priority: Medium
Status: Done
Added: 2026-07-10
Closed: 2026-07-13
Description: Depends on TODO-162 Olof scraper P3 (olof_songs). PURPOSE: date/show identification for entries whose location/date metadata is unusable ('various', 'vsrious', '4 rare tracks from 1966', 'various 98-99', empty/xx dates) — NOT bulk re-dating: mislabeled dates are rare in this archive per tj, so this targets the unknown/junk-metadata tail only. METHOD: take an entry's tracklist (folder track titles), normalize titles (cp1252/curly-quote helpers exist), and score against olof_songs setlists per event (set overlap + order similarity, tolerate partial tapes); setlists are near-unique per show, so a strong best-match pins the date -> venue -> geocode pin. OUTPUT: suggestions only — a curator-mode review queue (entry, best-match event, score, matched/missing songs), never auto-applied to entries. Start with entries that have no parseable date or a location in the skipped_not_concert/'various' bucket (TODO-221). Also reusable in tapematch as a cheap same-show discriminator (song-count/encore-structure mismatch = different shows) before audio comparison.
Shipped 2026-07-13: backend/setlist_fingerprint.py (candidate selection, containment-tolerant title matching reusing db.titles_match, LIS order scoring, wholesale scan with dismissed-status preservation), setlist_fingerprint_suggestions table, 3 curator-gated-on-dismiss /api/fingerprint/* routes, ScreenFingerprint.tsx review queue (Curator nav group), i18n all 5 locales, 10 backend tests. Live full-catalog scan: 408 candidates, 242 matched, 691 suggestions written in ~35s.

TODO-158: Batch forum posting via multi-select or pasted LB list
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-07-13
Description: Forum posting (backend/forum_poster.py:post_lb_topic, UI in
  gui_next/src/renderer/src/screens/ScreenCollection.tsx) currently posts one LB at a time.
  Add a batch mode: either multi-select rows in the Collection screen or paste/enter a list
  of LB numbers, then post_lb_topic for each in sequence (with per-item success/failure
  reporting) instead of requiring one post action per LB.
Multi-select batch posting already existed (2026-06-01, cfa19f07); added the missing paste/enter-LB-list input path via new ForumListModal + shared runForumBatch() helper, satisfying the TODO's 'either/or' batch-entry requirement.

TODO-157: Auto-create torrent + add to qBittorrent on forum post when no torrent exists
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-07-13
Description: When posting to the forum for a recording that has no torrent yet, the forum-post
  flow should automatically generate the torrent (backend/torrent_maker.py) and add it to
  qBittorrent (backend/qbittorrent.py) as part of a single one-click "post" action in
  backend/forum_poster.py, instead of requiring the torrent to be created/added manually
  beforehand.
Implemented in backend/app.py post_forum: when no torrent record exists (and no torrent_id given), auto-generates one via torrent_maker.make_torrent(lb, my_collection.disk_path) and adds it to qBittorrent via qbittorrent.add_torrent_from_db, reusing the same qbt_host/port/credentials resolution pattern as the existing /api/torrent/*/qbt_add route. Runs after the TODO-159 integrity gate (won't auto-torrent a folder that already failed LBDIR verify). qBittorrent-add failure is reported in the response (qbt_auto_add) but does not block the forum post — the .torrent file itself was still created and can be added manually. Response gains torrent_auto_created/qbt_auto_add when this path fires.

TODO-159: LBDIR verify prior to forum post, to ensure integrity before posting
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-07-13
Description: Before calling post_lb_topic (backend/forum_poster.py), run an LBDIR verify pass
  (backend/checksum_utils.py:verify_folder, same check used in the Pipeline verify step) on
  the folder being posted, to confirm the on-disk audio still matches its checksums. Currently
  nothing blocks a forum post if the folder's integrity has degraded (see BUG-120 for examples
  of verify-fail folders); add a pre-post integrity gate so a bad/modified recording can't be
  posted without at least a warning.
Implemented: POST /api/entry/<lb>/post_forum (backend/app.py) now looks up the entry's my_collection.disk_path and runs checksum_utils.verify_folder() on it before contacting WTRF; blocks with 400 + mismatch/missing counts when status is fail or incomplete (the BUG-120 swapped/re-encoded-audio scenario). No gate when the LB isn't in my_collection (nothing to verify).

TODO-280: Collection tab — fix header UI problems
Formerly: TODO-108 (duplicate, opened 2026-06-03)
Priority: Medium
Status: Done
Added: 2026-06-03
Closed: 2026-07-13
Description: Investigate and fix UI problems with column headers on the Collection tab.
  Exact issues to be identified on investigation (misalignment, overflow, sticky behaviour,
  sort indicators, etc.).

---
Root bug: gui_next/src/renderer/src/components/table.tsx TH had whiteSpace:nowrap with no overflow/textOverflow, unlike TD — a resized-narrow column's header label spilled unclipped into the next column instead of ellipsizing. Wrapped header content in a clipped inner span (resize-handle hit target untouched). Also found 2 hardcoded English column headers (Type/Notes in ScreenCollection.tsx) skipping i18n; added collection.table.type/.notes keys, translated via DeepL to de/fr/es/it/nl.

TODO-291: New DB field for r#### source info (e.g. r9453)
Formerly: TODO-154 (duplicate, opened 2026-06-22)
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-07-13
Description: Add a new database field to capture "r####"-style source info seen in info
  filenames (e.g. LBF-04929-bd1990-08-16.info.r9453.txt — see
  data/tapematch/runs/20260616_200028_1990-08-16/analysis_input.md:95). This r#### id is not
  currently parsed or stored anywhere in backend/db.py or the importer; need to determine
  which table it belongs on (likely tied to the recording/LB record or a per-file source
  table) and what the r#### value actually identifies (taper/source catalog id) before
  implementing.
Investigated (2026-07-13): grepped data/site/files/ archive-wide — 57/7371 *.info.txt attachments carry a '.r9453.' filename suffix, and ALL 57 share the identical value r9453, spanning dates 1978-2004 with no date/taper correlation. The 57 LB numbers cluster tightly in LB-04856..05215, a single narrow band — meaning the suffix tracks a one-off import/scrape batch (collision-avoidance or session artifact from whatever tool fetched those particular attachments), not a per-recording taper/source catalog id. Since the value never varies, it carries no discriminating signal and isn't worth a DB column. No source elsewhere in the archive uses a different r#### value to compare against. Closing as not-applicable — re-open only if a future scrape run turns up a *different* r#### value that would make the field meaningful.

TODO-231: LISTENING §2 — aligned A/B listening (clip service + player)
Priority: Medium
Status: Done
Added: 2026-07-11
Closed: 2026-07-12
Description: v1 restricted to cleanly-aligned pairs (both sources speed_kind IN ('reference','aligned') in tools/tapematch/observations.db). Backend: POST /api/ab_clip {date, lb_a, lb_b, t_sec, dur_sec<=60} — resolves each LB's folder via my_collection.disk_path, locates t within the folder's FLAC track sequence (ffprobe durations, cached), applies per-source trim_head_sec from observations.db sources so both clips are performance-time-aligned, extracts WAV clips via ffmpeg into data/ab_clips/ cache (bounded, LRU-pruned), returns clip URLs served by GET /api/ab_clip/<name>. 400/409 for ineligible pairs (staircase/speed-unknown/insufficient/constant-speed-offset in v1), 404 unresolvable paths. GET /api/tapematch/pairs enrichment adds ab_eligible (live best-effort, human_judgment pattern). GUI: A/B player widget in ScreenTapeMatch below JudgmentPanel — two synced HTML5 Audio elements, instant A/B source toggle at same position, duration select, disabled when !ab_eligible. Rider: dup-encodes GUI (TODO-210 read-only surface, GET /api/tapematch/dup_encodes). Scoping findings 2026-07-11: no cached audio in runs; lag ephemeral; trims+speed survive in sources table.
GUI part 2/2 shipped 2026-07-12: AbPlayerPanel in ScreenTapeMatch (synced audio elements, instant A/B toggle, disabled when !ab_eligible). Also fixed ab_eligible enrichment staleness bug (per-pair latest-common-run resolution now shared with generate_ab_clips).

TODO-230: LISTENING §3 — song-centric index (olof_songs spine)
Priority: Medium
Status: Done
Added: 2026-07-11
Closed: 2026-07-11
Description: Invert the catalog: browse by song. (a) song_canonical alias table (curator-editable, seeded from olof_songs.song_title norm-groups; canonical = most frequent raw spelling); (b) song_performances derived table (event_id+position PK, song_norm/song_canonical/concert_date_iso/is_encore/take_status/event_type, wholesale recompute via backend/song_index.py + tools/compute_song_performances.py, appended feature-detected to the /api/derived/recompute chain); (c) GET /api/songs?q= + GET /api/songs/performances?song= (recordings joined via show_picks/abs_grade) + curator POST /api/songs/alias; (d) ScreenSongs browser (search, performance list best-first, LB deep-links via /library?lb=). Spec: archive/specs/FABLE_LISTENING_INSIGHT_IDEAS.md §3 amended by WORK_PACKAGE_NEXT slot 2 (olof_songs spine, NOT setlist.fm). Canonicalisation feeds TODO-225.
Shipped 2026-07-11: backend/song_index.py (normalization, curator-sticky song_canonical seeding, song_performances wholesale recompute guarded against empty replace), tools/compute_song_performances.py, 4th step in /api/derived/recompute chain, GET /api/songs + GET /api/songs/performances + curator POST /api/songs/alias, ScreenSongs at /songs with LB deep-links and best-first sort. 61,707 rows / 1,298 songs / 3,994 events on real DB; 13 tests; tsc+build clean; live-verified (visions of johanna: 227 performances, 201 dates with recordings).

TODO-215: TapeMatch screen v2 — pair corrections, run management, LB deep-links
Priority: Medium
Status: Done
Added: 2026-07-10
Closed: 2026-07-11
Description: Remainder of the original TODO-170 wish list deferred from screen v1 (2026-07-10): (1) [DONE 2026-07-11] curator feedback on a match — matrix-cell action writing human_judgment/human_notes back into tools/tapematch/observations.db pairs (POST /api/tapematch/pairs/judgment + GET /api/tapematch/pairs enrichment + JudgmentPanel in ScreenTapeMatch.tsx); (2) kick off/manage TapeMatch runs from the screen (start/stop wrapping tools/tapematch/crawl_start.sh|crawl_stop.sh; the status readout already exists via GET /api/tapematch/crawl/status); (3) LB deep-links from matrix/family chips into the Library DetailPanel — needs an in-app deep-link mechanism first (ScreenSearch never consumes ScreenBootlegs' /search?lb= param; fix or add a Library equivalent).
All 3 sub-features shipped 2026-07-11: (1) curator match feedback — POST /api/tapematch/pairs/judgment + live pairs enrichment + JudgmentPanel; (2) crawl run management — POST /api/tapematch/crawl/start|stop wrapping crawl_start.sh/crawl_stop.sh (script stays single-instance authority) + Start/Stop buttons on the crawl strip; (3) LB deep-links — LbLinkButton → /library?lb=<n>, one-shot param consumption in ScreenLibrary, drag-resizable DetailPanel + scrollable tab strip. 10 endpoint tests in tests/test_tapematch_routes.py. A/B player + dup-encodes GUI riders carry to the LISTENING §2 stream.

TODO-224: Olof as geocoder location source + authoritative concert-type filter
Priority: Medium
Status: Done
Added: 2026-07-10
Closed: 2026-07-11
Description: Rider on TODO-221/222/223; depends on TODO-162 (Olof scraper, spec instructions/FABLE_OLOF_FILES.md) P1-P2 landing. olof_events has venue/city/region/country as SEPARATE clean fields for every event 1956-2021 plus event_type (concert|session|rehearsal|broadcast|interview|other). Use: (1) add olof_events to the geocoder structured-source chain in backend/geocoder.py — slot it directly after bobdylan_shows (cleanly split fields beat comma-soup); build query 'venue, city, region, country'. (2) Make TODO-221's concert-only filter authoritative: when a date matches an olof_event, trust event_type — geocode only event_type='concert'; label sessions/interviews/broadcasts as skipped_not_concert with the event_type recorded in note. (3) Seed TODO-223's venue gazetteer from SELECT DISTINCT venue, city, region, country FROM olof_events WHERE event_type='concert' — the definitive list of venues Dylan played, pre-split by locality.
Parts 1+2 shipped 2026-07-11 (sonnet agent, Fable-reviewed): olof_events in _STRUCTURED_SOURCES after bobdylan_shows (split-field query + city-only cascade variant, concert-preference tie-break); _is_concert_location() returns (eligible, skip_note) with olof event_type authoritative (non-concert -> skipped_not_concert + event_type in note), heuristic fallback unchanged; feature-detected via _table_exists. 12 new tests pass. Part 3 (gazetteer seeding from olof_events DISTINCT venues) deferred into TODO-223 where the gazetteer table gets built.

TODO-229: Geocoder GUI: render skipped count + 'stopping' badge in ScreenScraper
Priority: Low
Status: Done
Added: 2026-07-11
Closed: 2026-07-11
Description: Rider from TODO-219/221 close (2026-07-11): backend now returns skipped and stop_requested in /api/geocode/status and skipped in /api/geocode/stats, but gui_next ScreenScraper.tsx GeocoderStatus/GeoStats TS interfaces don't declare them, so nothing renders. Add the fields, show skipped in the stats row, and switch the run badge to 'stopping' while stop_requested && running. Locale updates via /gui-next-i18n.
Shipped 2026-07-11 (sonnet agent, Fable-reviewed): GeocoderStatus/GeoStats interfaces gain skipped/stop_requested; Skipped row in Cache Stats grid; StripCard badge override shows 'stopping' while running && stop_requested. i18n all 5 locales via DeepL; tsc + build clean; live-verified against restarted backend.

TODO-220: Geocoder cascading fallback on Nominatim miss + query provenance in note
Priority: High
Status: Done
Added: 2026-07-10
Closed: 2026-07-11
Description: PROBLEM: run_batch() (backend/geocoder.py ~432-497) picks ONE structured query (bobdylan_shows -> setlistfm_shows -> dylan_performances -> raw entries.location) and gives Nominatim one shot; venue-level queries often miss (Nominatim is weak on venue names, e.g. 'Abilene Auditorium, Abilene, Texas' -> failed) and the row is stored source='failed' with note=NULL, so it looks like LB metadata was used. FIX: on a Nominatim no-result, cascade: (1) next structured source's string, (2) venue-stripped variant of each structured string (city/state/country only — for bobdylan_shows that is the 'location' column alone; for setlistfm 'city, country'), (3) raw entries.location last. Record every attempted query in note (e.g. 'tried: bobdylan_shows:<q1> | bobdylan_shows-cityonly:<q2>') on BOTH success and failure. Keep 1.1s sleep between every Nominatim call including fallback attempts. Set source to the source that actually succeeded; add suffix '-city' when the venue-stripped variant won and cap its confidence at medium. NOTE: 48/117 rows from the 2026-07-10 run are failed; after implementing, re-run with retry_failed=True.
Shipped 2026-07-11: cascade full structured strings -> city-only variants ('-city' source suffix, confidence capped medium) -> raw entries.location; note records every attempted query on success+failure; 1.1s between all Nominatim calls. Re-ran the 48 failed rows: 17 geocoded, 31 skipped_not_concert, 0 failed remain; coverage 69->86.

TODO-221: Geocoder concert-only eligibility filter (skip studio/compilation/interview entries)
Priority: High
Status: Done
Added: 2026-07-10
Closed: 2026-07-11
Description: DESIGN INTENT: geocoding = 'Bob held a concert at this venue, here is where the venue is'. Only routine single-date concert entries with LB numbers qualify; studio bootlegs, multi-date compilations, interviews, radio/TV do NOT. CURRENT: run_batch() geocodes every distinct entries.location, so '1974 Tour Anthology', '65 Outtakes Compilation', 'ABC TV 20/20 Interview' etc get geocoded or fail-spam (and a date match alone is not a concert test: 'ABC TV 20/20 Interview' date-matches dylan_performances and would geocode to Bob's Malibu home). FIX: in the candidate SELECT / loop of run_batch() (backend/geocoder.py ~386-455), only geocode a location when at least one of its entries has a single clean parseable date (no 'xx', no ranges) AND that date matches a bobdylan_shows or setlistfm_shows row (i.e. a documented show). Everything else: write row with new source value 'skipped_not_concert' (lat/lon NULL, manual_override=0) so it is cached, excluded from the map JOIN, not retried every run, and NOT counted in the errors stat — count separately as 'skipped' in _progress and the /api/geocode/stats payload. Keep manual place_manual() as the escape hatch for edge cases. Consider also skipping locations matching obvious non-venue keywords (compilation, outtakes, interview, rehearsal, soundcheck, demos, various) as a secondary guard.
Shipped 2026-07-11: _is_concert_location() keyword guard + clean-date match against bobdylan_shows/setlistfm_shows (dylan_performances excluded); ineligible rows cached as source='skipped_not_concert', excluded from failed stat, counted as skipped in _progress + /api/geocode/stats. Live run: 31/48 previously-failed rows correctly skipped. Known edge: non-venue text on a documented show date (hotel-room recordings) still passes — place_manual() escape hatch.

TODO-219: Geocoder stop support — stop flag in run_batch + POST /api/geocode/stop
Priority: High
Status: Done
Added: 2026-07-10
Closed: 2026-07-11
Description: BUG: GUI Stop button (ScreenScraper.tsx:797) posts /api/geocode/stop but the route does not exist (silent 404), and run_batch() in backend/geocoder.py has no stop-flag check, so a batch can only be killed by restarting the backend. FIX: (1) add module-level _stop_requested bool + threading.Lock use in backend/geocoder.py; check it at the top of each loop iteration in run_batch() and break cleanly (finally block already resets progress); reset the flag at batch start; also honor it inside the 60s rate-limit sleep (sleep in small slices). (2) add POST /api/geocode/stop in backend/app.py next to /api/geocode/run (~line 5747) that sets the flag and returns current progress; mirror the pattern of /api/bobdylan/stop. (3) expose stop_requested in get_progress() so the GUI badge can show 'stopping'.
Shipped 2026-07-11: stop() flag + sliced 429 sleep in backend/geocoder.py, POST /api/geocode/stop in backend/app.py (GUI Stop button 404 fixed), stop_requested exposed in get_progress(). Live-verified: stop endpoint returns progress dict; flag resets at batch start.

TODO-227: run_crawl.sh: backoff / same-date failure guard to prevent hot crash-loops
Priority: Low
Status: Done
Added: 2026-07-10
Closed: 2026-07-11
Description: run_crawl.sh continues on any exit code other than 75 (queue empty) and 130 (Ctrl+C) with no delay, so an unhandled per-date exception hot-loops forever on the same date (BUG-247 looped ~3 h at ~1.2 s/iteration with full clean+copy disk churn each pass). Add: small sleep between iterations after a failure, and abort or skip-with-log after N consecutive failures on the same date (tapematch_session.py could write the date to a skip list that --next respects).
run_crawl.sh: 30s sleep on failure rc, 3 consecutive same-date failures append the date to data/tapematch/crawl_skip.txt (next_run now honors it + writes crawl_last_attempt.txt), 10 consecutive failures overall abort. Latent stale-$rc bug fixed. Live crawl untouched (mv replacement); guard active from next crawl restart.

TODO-210: Detect exact-quality-match splits as family-matching signal (LB-1594/LB-5065)
Priority: Medium
Status: Done
Added: 2026-07-08
Closed: 2026-07-11
Description: User found LB-1594 and LB-5065 have identical quality ratings and are audibly the exact same recording — only difference is track splits a few seconds apart. Investigate using exact/near-identical quality-score equality as an additional signal in family matching (e.g. as a corroborating feature or a targeted check for split-only duplicates), since a quality-rating match this precise is unlikely by chance for unrelated masters.
  Update 2026-07-09 (investigation done; implementation remains): 1594/5065 are ALREADY in
  family 1996-11-20#1594-5065 (conf 0.0156 — the signal's value is corroborating low-conf
  families, not surfacing new ones). abs_score equality alone is unusable library-wide:
  515 same-date exact-score pairs vs 325,858 cross-date coincidences (>99.8% noise; wider
  tolerances get worse). Full metric_json identity is near-collision-free (13 same-date
  candidates vs 6 cross-date library-wide) but only comparable within one scan config version.
  Recommendation: (a) small confidence bump in the tapematch family-sync conf step when a
  same-date shortlisted pair has abs_score within ~0.5 + same grade letter; (b) surface
  same-scan-config metric_json-identical same-date pairs as a "likely duplicate encode"
  review flag (never auto-merge). 429 same-date exact-score non-family candidate pairs exist;
  the 13 metric-identical ones (e.g. 3136/7538 7/8/78, 3147/7523 7/4/78) are prime curation bait.
Implemented per 07-09 investigation: (a) family-sync conf bump +0.05 when a member pair shares scan_id with abs_score within 0.5 and same grade letter (corroboration only, feature-detected columns); (b) read-only duplicate-encode surfacing — duplicate_encode_candidates(), --dup-encodes CLI, GET /api/tapematch/dup_encodes (15 pairs live incl. LB-3136/7538, LB-3147/7523); never auto-merges. GUI surfacing deferred to TODO-215.

TODO-290: Library/perf screen — backfill good tour names across all dates
Formerly: TODO-153 (duplicate, opened 2026-06-22)
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-07-10
Description: The Library screen's tour column (gui_next/src/renderer/src/screens/ScreenLibrary.tsx,
  `p.tour`) is sourced from setlistfm_shows.tour_name joined onto dylan_performances in
  backend/db.py:2121-2206 (tours dict keyed by date_str, applied at line 2204-2206). tour_name is
  empty for a large share of dates, so the column is blank for most performances. Need a way to
  pull/derive good tour names across all dates — likely requires either a better/secondary tour
  data source beyond setlist.fm, or a manual/heuristic backfill (e.g. date-range-based tour
  era tagging) for shows setlist.fm doesn't have tour info for.
Fallback chain setlistfm → olof_events landed in get_performances (backend/db.py, TODO-162 P5a, commit bd48dd4e): setdefault semantics so setlistfm wins, olof concert rows preferred on multi-event dates. Dated shows with a tour name: 3,783 → 4,540 (+757); Olof covers 1956–2021 (e.g. 1974-01-03 'Tour 74'), setlistfm covers recent years. Library tour column now populated for nearly all touring dates.

TODO-162: Add Olof's Files database table + scrape show/tour info into it
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-07-10
Description: Add a new DB table for Olof's Files (Dylan tour/setlist archive) data, modeled
  on the existing setlistfm_shows table (backend/db.py:533-541), and a new scraper module
  (alongside backend/bobdylan_scraper.py and backend/site_crawler.py) to pull show and tour
  info from olofsfiles.com into it. This is a candidate secondary source for the tour-name
  gaps tracked in TODO-290 — setlist.fm's tour_name field is empty for a large share of
  dates, and Olof's Files may have better/more complete tour coverage.
All 5 phases of FABLE_OLOF_FILES.md shipped 2026-07-10: P1 fetcher/mirror (471 pages) + P2 events (4,533) + P3 songs (61,708) + P4 chronicles (1,244 calendar + 79 new-tapes rows) + P5 surfacing (/api/olof/* endpoints, tour-name fallback, POST /api/olof/compare setlist matcher, gui_next Olof panel + About credit, i18n). olof_* stays local-only (not MASTER_TABLES) pending a redistribution decision. Follow-ups tracked separately: TODO-228 (2013+ PDF chronicles), TODO-226 Part A remainder (BobTalk search), TODO-224/225 (geocoder/fingerprinting riders).

TODO-218: ONBOARDING P4 — README.md rewrite (retire PyQt flow docs)
Priority: Low
Status: Done
Added: 2026-07-10
Closed: 2026-07-10
Description: Spec §6 (instructions/FABLE_ONBOARDING_SYNC.md): quickstart via GitHub Releases installer + first-run wizard, data-model note (master release vs site data vs monthly flat-file), dev setup (.venv, run_backend.py, gui_next dev), keep flat-file/checksum format reference sections. Can run any time; no dependencies.
Shipped 2026-07-10: README.md rewritten per spec §6 — Releases-installer quickstart + first-run wizard, master/sitedata/flat-file data-model table, .venv + run_backend.py + gui_next dev setup, flat-file/checksum reference sections kept, all PyQt flow docs retired. ONBOARDING spec moved to archive/specs/.

TODO-217: ONBOARDING P3 — first-run wizard + Home setup-checklist card + Setup/Scraper copy
Priority: Medium
Status: Done
Added: 2026-07-10
Closed: 2026-07-10
Description: Spec §5+§6 (instructions/FABLE_ONBOARDING_SYNC.md): OnboardingWizard modal over ScreenHome when entries_count==0 (4 steps: master install, sitedata install checkboxes, mounts navigation, done — Done fires POST /api/derived/recompute per F1), Home checklist card while onboarding/status complete==false, flat-file 'Monthly update' rewording + ScreenScraper curator-only note. Ends /gui-next-i18n + /gui-check. Depends: P2 (TODO-216).
Shipped 2026-07-10: OnboardingWizard.tsx 4-step modal (master install SSE, sitedata core/files install, mounts/pipeline navigation, done + derived/recompute per F1), ScreenHome setup-checklist card + once-per-launch auto-open (sessionStorage dismiss), Setup flat-file 'Monthly update' rewording, ScreenScraper curator-only note. /gui-next-i18n run (5 locales via DeepL), /gui-check PASS (tsc node+web clean, vite build ok).

TODO-216: ONBOARDING P2 — sitedata github_check/github_install + onboarding/status endpoint
Priority: High
Status: Done
Added: 2026-07-10
Closed: 2026-07-10
Description: Spec instructions/FABLE_ONBOARDING_SYNC.md §3 item 3 + §4. GET /api/sitedata/github_check (latest sitedata-* release; assets carry collision suffixes — match by _core_/_files_ pattern + manifest sidecar pairing, never exact filename), POST /api/sitedata/github_install (SSE; download to data/imports/, verify manifest SHA256 BEFORE extraction, extract into SITE_DIR reusing package_restore's path extended to sitedata_core/sitedata_files manifest types; idempotent re-runs), GET /api/onboarding/status (spec §4 shape; cheap counts + meta reads). Test against the real sitedata-2026-07-10 release. NOTE: a partial, UNVERIFIED implementation from an interrupted agent sits uncommitted in backend/app.py + tests/test_sitedata_packaging.py (2026-07-10) — all 3 routes present and compiling, agent's own P2 tests unwritten; review it rather than trusting it.
Shipped in a9759209: sitedata github_check/github_install (SSE, SHA256-before-extract, install markers) + onboarding/status endpoint; 7 new tests, live-verified against sitedata-2026-07-10 release.

TODO-170: Add a dedicated TapeMatch screen — visualize results, review logs, provide user
  feedback/corrections, and manage running the scripts
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-07-10
Description: There is currently no GUI screen for TapeMatch at all — only backend sync
  endpoints (/api/tapematch/sync, /api/tapematch/families in backend/app.py:4255-4304,
  backend/tapematch_sync.py) that ingest tools/tapematch/observations.db family clusters
  into recording_families/tapematch_family_meta for display on the Library screen. TapeMatch
  itself is run/managed entirely outside the app via tools/tapematch scripts, with run output
  (results, logs, report.md) in data/tapematch/runs/ (per project memory) and
  observations.db + last_run_report.md at root. Add a new screen that: (1) visualizes
  TapeMatch results/family clusters per run, (2) lets the user review run logs and
  analysis.md/report.md write-ups in-app, (3) provides a way to submit user feedback or
  corrections on a match (e.g. wrong family grouping) that feeds back into the
  observations.db / tapematch_family_meta data, and (4) lets the user kick off/manage
  running the TapeMatch scripts themselves rather than only via the command line.
v1 shipped 2026-07-10: dedicated ScreenTapeMatch (route /tapematch, Library nav group) — date rail with all/conflicts/no-analysis views + text filter, per-date similarity-% matrix (calibrated banded blend from tapematch_pairs, raw corr/emb/fp in tooltip), family chips, collapsible analysis.md viewer, crawl status strip. Backend: LISTENING §1 pairs sync (tapematch_pairs USER table + 4 GET routes + sync chaining). Deferred remainder (pair corrections, run management, LB deep-link) → follow-up TODO.

TODO-173: Confirmed taper tag on LB entries (soomlos, spot, hide, lta, etc.) — only show when confirmed
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-07-09
Description: entries.taper_name (backend/db.py:137) already exists and is populated
  heuristically by extract_taper_and_source() (db.py:678-811), which parses free-text
  descriptions for "Taper:" labels etc. — but it's unconfirmed/best-guess text, no curation
  or confidence flag, and nothing gates whether it's shown. Add a real taper tag concept:
  a curated set of known taper names (soomlos, spot, hide, lta, and others as identified)
  with a confirmed flag per entry, and only display the tag in the UI when an entry's taper
  is confirmed — not just whatever extract_taper_and_source guessed from the description text.
  Needs a DB field/table for the confirmed flag (separate from or alongside taper_name) and
  UI work to surface the tag (e.g. as a pill) on confirmed entries.
  Known tapers now implemented in _KNOWN_TAPER_ALIASES (backend/db.py). Curated list:
  soomlos, spot, hide, lta, mk, southside butcher (ssb), iar, mjs, bw, dolphinsmile, jtt,
  pl, cedar, holy grail, vw, cck, jt, cta, tyrus, zimmy21, fine wine, hv, condor, lowgen,
  schubert, mb, jersey john, theodore, mike savage, m&a, wario, mani (=manie), bach, romeo,
  cb master, lk, hhtfp, jf, sullylove, ebr, tom moore, dk-wi, tk, bt, vito, glen dundas,
  nightly moth, csheb, streetcar visions, sk, jerseyboy, spyder9, bob meyer, markp,
  downfromtheglen, mrsoul, sh, sm, gs, rcm, mike millard (=mm), billie, jgb, tom paine (tp/tompaine56),
  mango farmer, ironchef, soledriver, goodnitesteve, clapberry, bigjim, teddy ballgame,
  theshadow, robert, sfy, caretaker, beer (=beerly=mikebeerly), caspar (=jon caspar), kuddukan,
  pdub, audiowhore, arashi, dopersan, markitospb, krw co, maloney, radioshack, kingrue,
  warburton (=jimmy warburton), captain acid (=captainacid=acidproject), andrea82, pike1957,
  sway, whofan70, two of us, mcforce, thelonius (=thelonious), jems, tarantula, lbp51,
  unwanted man music (uww), travelin man records (tmr), stevemtl, bobby bourbon (=bourbon),
  elliot, jvs, v4tx, lta–ltz (legendary taper series), nta–ntz (net taper series)
TAPER phase 2 shipped: confirmed-only taper pill in Library performance lens (taperConfirmed payload field), 'Confirmed taper' + 'Taper: needs review' filter views, DetailPanel Taper tab (tier/conflict/evidence via shared EvidenceList) with curator confirm/reject writing sticky MASTER taper_confirmations (F2). GET/POST /api/tapers/attributions* routes. Heuristic taper_name remains display-fallback only per spec.

TODO-186: Library UI — quality grade + curated-pick badges, saved curated-list filter views
Priority: Medium
Status: Done
Added: 2026-06-24
Closed: 2026-07-09
Description: Surface the two new "best of" signals on the Library screen as at-a-glance chips
  rather than leaving them buried in detail views:
    - Quality grade chip: render concert_ranker's `quality_recording_scores.final_score` /
      A+..F grade (TODO-183) on each recording row/card — likely the recording lens row and
      DetailPanel.tsx, following the existing "Unconfirmed" pill pattern used for
      fam_needs_review (ScreenLibrary.tsx).
    - Curated-pick chip(s): for any LB present in `curated_list_entries`, show a small badge
      naming the curator(s) (e.g. "carbonbit's pick", "10haaf's pick") — a date/recording can
      carry more than one.
    - Saved filter views: add "carbonbit's picks" / "10haaf's picks" (and a combined "any
      curated pick") as selectable filters alongside the existing activeDecade/activeStatus
      filter sets (ScreenLibrary.tsx:336-340), backed by the still-open GET /api/curated_lists
      route from TODO-181.
  Depends on / relates to: [[TODO-181]] (curated_lists DB + import done; GET routes + filter
  wiring explicitly deferred from that pass — this TODO is that deferred UI work plus the new
  badge requirement), [[TODO-183]] (grade field this surfaces).
Shipped 2026-07-09 (RANKING phases 3-4): pickRank/absGrade/curated ride /api/library/performances (flat fields, no N+1, F4 pattern); star + grade + curated-pick badges on performance-lens rows, family MemberRow, and DetailPanel identity block; recommended/superseded/carbonbit/10haaf filter views; Picks tab with shared EvidenceList (F3). Flat recording-lens badges + combined 'any curated pick' view spun off to a follow-up TODO.

TODO-181: Add curated "best of" lists as filter views (carbonbit, 10haaf)
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-07-09
Description: No curated-list mechanism currently exists in backend/db.py. Add support for
  named curated lists of best LB recordings (starting with carbonbit and 10haaf's lists) —
  needs a new table (e.g. curated_lists + curated_list_entries mapping lb_number to a list
  name/source) and a way to import each curator's picks. Surface as a filter option on the
  Library screen (alongside the existing activeDecade/activeStatus/etc. filter sets in
  ScreenLibrary.tsx:336-340) so users can filter to "carbonbit's picks" or "10haaf's picks".
  DONE (2026-06-24): curated_lists/curated_list_entries MASTER tables (schema v9->v10) +
  CRUD in backend/db.py; tools/import_curated_lists.py (stdlib-only xlsx/zip parsing) imports
  carbonbit's data/lists/FLglist.xlsx (4503 entries, multiple LB picks per date allowed) and
  10haaf's data/lists/dylan_boots.zip + years.zip (7572 entries, union of both archives — they
  disagree on ~1,100 LB numbers between an older per-year snapshot and a newer allboots.html
  dump, neither a clean superset of the other). Ran once against the live DB.
  REMAINING: GET (and curator-gated POST/DELETE) routes for /api/curated_lists; wire a
  "carbonbit's picks" / "10haaf's picks" filter into ScreenLibrary.tsx. Explicitly deferred —
  this pass was scoped to DB + import only.
Remainder shipped 2026-07-09 (RANKING phase 4): GET /api/curated_lists (open) + curator-gated POST/DELETE routes in backend/app.py; 'carbonbit's picks' / '10haaf's picks' filter views wired into ScreenLibrary.tsx performance-lens Views dropdown. DB + import half was done 2026-06-24.

TODO-203: Tier C retrain with family-aware hard negatives (label-noise fix)
Priority: Low
Status: Done
Added: 2026-07-04
Closed: 2026-07-09
Description: Tier C's HardNegBatchSampler groups hard negatives by (date, slot) only —
embedding/data.py fetches family_id in select_sources() but never uses it. 16.2% of
same-date cross-source pairs in latest_pairs are pipeline-verified same_family, so with
hard_frac>=25% per batch and source-dense dates preferred, a material slice of the
contrastive "push apart" gradient separated same-tape transfers — training the encoder to
destroy the exact invariance TapeMatch needs. The 2026-07-03 clean-truth probe
(TIER_C_CALIBRATION_PROBE_REPORT.md) condemns the checkpoint, not the approach: it never
tested a cleanly-trained model. Re-run proposal: (1) group negatives by (date, family_id),
never same-family; (2) add pipeline-verified same-family cross-source windows as REAL
positives (corr-verified, no curator text); (3) exclude fn_label_census.py-flagged pairs
from the negative pool; (4) taper-attribution negatives (user 2026-07-04): pairs whose
entries resolve to two DIFFERENT curated tapers (_KNOWN_TAPER_ALIASES, backend/db.py) are
provenance-certified hard negatives — measured 138 such pairs agree with pipeline
different_family vs only 9 conflicts (6 of 9 involve "dolphinsmile", likely a
transferer/seeder miscaptured as taper — curator to confirm; raw taper_name strings are
NOT truth-grade: 381/2366 diff-raw-taper pairs are waveform-verified same_family because
the field mixes tapers, transferers, and generic descriptors). Dividend: same-curated-
taper + different_family pairs (21 curated / 142 raw) are a provenance-backed FN mining
list for TODO-201. Expanding the curated alias list directly grows all of these sets.
Gate: same absolute-FP protocol as Rule D; must beat nmfp's zero-FP recovery to earn a
production slot. Sequenced after TODO-202 densification results.
Closed without implementation: Tier C (contrastive embedding) was rejected on the gap gate twice (2026-07-03 initial, 2026-07-04 re-measurement); calibration frozen 2026-07-09 per WORK_PACKAGE_2026-07-09. Retrain-with-better-negatives premise no longer justifies the compute.

TODO-182: Explore "best LB per date" via user voting — unsure how this would work
Priority: Low
Status: Done
Added: 2026-06-22
Closed: 2026-07-09
Description: Idea: let users vote on which LB recording is the best source for a given
  date, surfaced as a "community pick" per date. Not yet scoped/decided how this would work.
  Key tradeoff: this app is single-user/local (SQLite + local Flask backend, no shared
  server), so real cross-user voting would need either (a) a new shared backend service to
  aggregate votes, which is a big architectural lift, or (b) piggybacking on the WTRF forum —
  e.g. a sticky "best of" thread that gets scraped/parsed similarly to the curated lists in
  TODO-181 — which fits the existing architecture far better. Needs a decision before any
  implementation.
Superseded by FABLE_UNIFIED_RANKING §5 — WTRF-thread-as-curated-list decision covers the 'best LB per date' voting idea (per SPEC_INTEGRATION_NOTES §3).

TODO-083: Export HTML — add column picker with more My Collection fields
Priority: Low
Status: Done
Added: 2026-05-21
Closed: 2026-07-09
Description: The exported HTML has six fixed columns (LB#, Status, Date, Location,
  Folder, Notes). Add a column-picker UI in the Collection tab's export dialog (or as
  query-params on /api/collection/export/html) so the user can choose which columns
  to include and their order.
  Additional columns available from get_collection() / entries / lb_master to expose:
    • disk_path (full local path)
    • confirmed_at (date added to collection)
    • source / lineage / format / bitrate / sbd (from entries if present)
    • venue / city / state / country (if entries has them split out)
    • audio_fingerprint match status (once fingerprinting lands)
  Implementation sketch:
    • Add a small "Columns…" button next to "Export HTML" in the Collection tab.
    • Pass selected column keys as ?cols=lb,status,date,location,folder,notes,... to
      the /api/collection/export/html route.
    • In collection_export_html() (app.py:882) read the cols param, fetch the extra
      fields (may require extending get_collection()), and inject column definitions
      into the HTML template dynamically rather than hardcoding the <th> block.
collection_export_html() (backend/app.py) now takes ?cols= (validated against new _EXPORT_COLUMN_DEFS registry, always includes lb); entries dict always carries the full superset of fields (adds disk_path, confirmed_at, source_type, lb_category, rating) and the HTML template's thead/row-render/CSV-export/search/sort JS was converted from hardcoded 6-column markup to a data-driven COLS array (__COLS_JSON__ placeholder). gui_next ScreenCollection.tsx got a new ColumnPickerModal (checkboxes for the 5 extra fields) + Columns… button next to Export HTML. Locale keys added + synced via DeepL.

TODO-171: Add TapeMatch's observations.db as a selectable database in DB Editor
Priority: Low
Status: Done
Added: 2026-06-22
Closed: 2026-07-09
Description: DB Editor (gui_next/src/renderer/src/screens/ScreenDbEditor.tsx) currently
  only supports two databases via activeDb: 'losslessbob' (main DB) and 'batchverify'
  (BATCH_VERIFY_DB_PATH) — db picker at ScreenDbEditor.tsx:1290-1304, backend resolution in
  _dbedit_db_path()/_dbedit_is_batchverify() (backend/app.py:96-103), used throughout the
  /api/dbedit/* routes (app.py:2742-2973). Add a third option for TapeMatch's observations.db
  (tools/tapematch/, per project memory) so its tables can be browsed/edited the same way,
  likely read-only given it's tool-generated data.
Added TAPEMATCH_DB_PATH (backend/paths.py) pointing at tools/tapematch/observations.db. Generalized _dbedit_db_path()/_dbedit_is_batchverify() in backend/app.py to a _DBEDIT_READONLY_DBS map (batchverify + tapematch, both read-only), extended dbedit_query()'s db param the same way. gui_next ScreenDbEditor.tsx picker widened to a 3-way losslessbob/batchverify/tapematch toggle. Verified read + write-block via curl against all 4 tables (latest_pairs/pairs/runs/sources).

TODO-146: Setup — bundle flac.exe in tools/ like shntool.exe
Priority: Low
Status: Done
Added: 2026-06-15
Closed: 2026-07-09
Description: flac is detected via shutil.which("flac") only, so it shows yellow on
every fresh Windows install. flac.exe is a small static binary (~1 MB). Bundle it in
tools/flac.exe and update _find_flac() logic in app.py's spectrogram_check route to
probe tools/flac.exe before PATH (same pattern as _find_shntool() in checksum_utils.py
lines 24-35). This would make flac silently green on all installs with zero user
friction, matching the shntool experience.
  Source: https://xiph.org/flac/download.html  (Windows builds — grab flac.exe only)
  Winget fallback (for TODO-147 hint): winget install xiph.FLAC
Bundled flac.exe (1.5.0 Win64) + libFLAC.dll in tools/, added _find_flac()/get_flac() to backend/sox_utils.py (bundled-then-PATH-then-WSL probe, mirrors _find_shntool()), wired into spectrogram_check route. Both spec files updated to bundle the two files.

TODO-164: Theme screen — add high-contrast toggle (bright white text on dark themes)
Priority: Low
Status: Done
Added: 2026-06-22
Closed: 2026-07-09
Description: gui_next/src/renderer/src/screens/ScreenThemes.tsx manages the theme CSS vars
  (--lbb-bg, --lbb-surface, --lbb-fg, etc., see vars list starting ~line 83) but has no
  accessibility/high-contrast option. Add a toggle on the Themes screen that, when enabled,
  bumps text color (--lbb-fg and related fg vars) to bright white on dark themes for better
  readability/contrast.
Added ThemeOptions.highContrast; applyTheme() overrides --lbb-fg/-fg2/-fg3 to brighter whites when enabled and mode resolves to dark (no-op in light mode). Toggle added to the Themes screen's Advanced card, disabled outside dark mode (lib/tokens.ts, ScreenThemes.tsx).

TODO-163: Unified Library context panel — show actual attachments list, not just a count
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-07-09
Description: AssetStrip in gui_next/src/renderer/src/components/library/DetailPanel.tsx:506-544
  currently only shows an attachment count (t('library.assets.attachments', { count: attachCount })
  / noAttachments). Add the actual list of attachments (names/links, not just a number) to the
  Unified Library context/detail panel so users can see and open individual attachments
  without leaving the panel.
AssetStripZone's attachments pill now opens an inline popover listing each cached attachment's clean_name, clickable to open via window.api.openPath (using data_dir from /api/db/settings), plus a 'View all in Attachments' link; reuses ScreenLibrary's existing attachments-cached query key so no extra network call (DetailPanel.tsx).

TODO-148: Scraper — persist live log across tab navigation
Priority: Low
Status: Done
Added: 2026-06-17
Closed: 2026-07-09
Description: The live log panel on the Scraper screen is cleared/lost whenever the
user navigates to another tab and returns. Log messages emitted during a run are not
retained, so the full session log is unrecoverable after leaving the screen. Fix should
buffer log lines in component or app state (not re-fetched from backend) so the log
panel re-renders the accumulated history when the screen is revisited. Also consider
a max-line cap to prevent unbounded memory growth during long scrape runs.
Live log state moved out of ScreenScraper's local useState into a new module-level zustand store (lib/scraperLogStore.ts, not persisted to localStorage), so the log buffer survives the screen unmounting on tab navigation.

TODO-161: Pipeline — show inactive/disabled action buttons instead of blank space until they appear
Priority: Low
Status: Done
Added: 2026-06-22
Closed: 2026-07-09
Description: In gui_next/src/renderer/src/screens/ScreenPipeline.tsx, action buttons (e.g.
  Verify/Lookup/Rename/File and similar per-row actions) are currently not rendered at all
  until their step becomes actionable, leaving blank space in the row/detail panel. Render
  them in an inactive/disabled state from the start instead, so the layout stays visually
  consistent and buttons simply enable when their step becomes actionable rather than
  popping in from empty space.
Row action column now always renders a fixed-size Button — enabled Apply/File/Done pill when actionable, a disabled placeholder Button otherwise — so the column no longer pops in from blank space (ScreenPipeline.tsx).

TODO-152: Pipeline — Auto-unselect row when it transitions to Filed / In Collection
Priority: Low
Status: Done
Added: 2026-06-18
Closed: 2026-07-09
Description: When a row's file step completes successfully and its bucket becomes 'done'
  (Filed / In Collection), automatically clear its checkbox (set selected: false) in the
  setRows update inside applyFile (ScreenPipeline.tsx ~line 1787). Without this, bulk-filing
  a batch leaves all processed rows still checked, so the user ends up with a growing set of
  selected rows they've already finished working with.
Same applyFile success branch now sets selected: false when a row transitions to bucket 'done', so bulk-filed rows auto-clear their checkbox (ScreenPipeline.tsx).

TODO-288: Pipeline — Open button uses stale path after rename/collect
Formerly: TODO-151 (duplicate, opened 2026-06-18)
Priority: Low
Status: Done
Added: 2026-06-18
Closed: 2026-07-09
Description: After a folder is renamed or collected (moved), the "Open" button in the
  pipeline detail panel still resolves the old folder name/location. The button should
  use the updated path (post-rename / post-collect destination) rather than the path
  that was current at pipeline run time.
applyFile's success branch now updates row.folderPath/id (and clears its 'selected' flag) to the post-file result.dest, so the detail panel's Open button no longer resolves the pre-move path (ScreenPipeline.tsx).

TODO-180: Show total collection size in GB somewhere in the UI
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-07-09
Description: No metric currently exists for the actual size of the user's recording
  collection content. get_disk_usage_stats (backend/filer.py:61-81) only reports per-mount
  disk free/total/used_pct (filesystem-level, not collection content), surfaced on
  ScreenMounts.tsx. Need to compute total bytes across all my_collection folders (sum of
  on-disk folder sizes for owned LBs) and surface it somewhere in the UI — candidates:
  Collection screen header/stats, Home screen, or the AppShell footer stats bar
  (AppShell.tsx:814-820, alongside checksum_count/bootleg_count).
Added backend/filer.py: _compute_collection_size()/start_collection_size_scan_async()/get_collection_size_stats(), caching total bytes across all my_collection folders in the meta table (collection_size_bytes/folders/computed_at), refreshed via a background thread when >24h stale (COLLECTION_SIZE_STALE_HOURS) rather than walking ~16k folders per request. Wired into GET /api/home/stats as collection_size {bytes,human,folders,computed_at,computing}. Surfaced in AppShell.tsx footer stats bar via new appShell.statusBar.collectionSize/computing keys.

TODO-168: Sidebar bottom-left shows hardcoded fake username — replace with real WTRF username
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-07-09
Description: gui_next/src/renderer/src/components/AppShell.tsx:440-464 hardcodes a fake
  identity in the sidebar's bottom-left: "RW" avatar initials and the name "rolling.thunder"
  (with "Local · 4 mounts" subtitle). Replace with the actual WTRF forum username — the same
  value saved via /api/credentials/wtrf and surfaced in ScreenSetup.tsx (wtrf_username,
  handleWtrfSave/handleWtrfTest) — or render blank/no-name state if no WTRF credential is
  configured.
Added GET /api/credentials/wtrf (username only, never the password) in backend/app.py. AppShell.tsx sidebar now fetches it and shows real initials/username, falling back to a new appShell.noWtrfAccount blank-state string when no WTRF credential is configured. Removed the dead appShell.user/userSub locale keys (never referenced elsewhere).

TODO-192: Library UI — taper name badge on library panel entry rows
Priority: Low
Status: Done
Added: 2026-06-27
Closed: 2026-07-09
Description: Display the taper_name as a small badge/chip on each concert entry row in the library
panel, similar to the quality grade badge. Should be omitted when taper_name is null/empty or a
non-taper source label (e.g. "master", "sbd"). Helps users quickly identify recordings by a
preferred or known taper without opening the detail view.
Added taper_name badge inline in the Location column of the library recording-lens table (ScreenLibrary.tsx), gated by a NON_TAPER_LABELS blocklist (master/sbd/bootleg/soundboard/audience/ald/mixed/incomplete/unknown/n-a). No backend change needed — /api/search already returns taper_name.

TODO-169: Home screen — remove ingest box, doesn't serve a purpose and takes up space
Priority: Low
Status: Done
Added: 2026-06-22
Closed: 2026-07-09
Description: Remove the "Hero ingest card" on gui_next/src/renderer/src/screens/ScreenHome.tsx
  (~lines 187-214, home.ingestNew/home.ingestTitle/home.ingestDesc i18n keys). User finds it
  doesn't serve a purpose and just takes up space on the Home screen. Remove the card and
  its now-unused locale keys from all 6 locale files.
Removed Hero ingest card + STEP_STRIPS const from ScreenHome.tsx; removed 10 orphaned home.* locale keys (ingestTitle/ingestDesc/dragHere/orClickBrowse/stepVerify/stepLookup/stepRename/stepLbdir/primaryWorkflow/pipelineTagline) from all 6 locales; reflowed At-a-glance/Jump-to into a 2-col grid.

TODO-167: Geocode locations from setlistfm_shows and bobdylan_shows tables
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-07-09
Description: backend/geocoder.py (run_batch, _get_performance_location_string) currently only
  geocodes location strings sourced from the `performances` table (raw LB metadata,
  source='performances' in location_geocoded). It does not pull venue/city from
  setlistfm_shows (db.py:530-541, venue_name/city/country columns) or bobdylan_shows
  (db.py:508-518). Extend geocoding to cover these two tables as additional sources — likely
  relevant to fixing the blank Map screen (BUG-305) since more complete location_geocoded
  coverage means more pins on the map.
Added _get_bobdylan_shows_location_string() and _get_setlistfm_location_string() to backend/geocoder.py, wired into run_batch() via a priority-ordered _STRUCTURED_SOURCES list (bobdylan_shows -> setlistfm_shows -> dylan_performances -> raw text fallback). location_geocoded.source now records the matching table. 13 new tests in tests/test_geocoder.py; PROJECT.md updated.

TODO-165: Deprecate old fingerprinting — remove code and UI
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-07-09
Description: Remove the old fingerprinting feature: backend/fingerprint.py, its routes in
  backend/app.py, references in backend/integrity_monitor.py, and the
  gui_next/src/renderer/src/screens/ScreenFingerprint.tsx screen + its nav entry in App.tsx.
  Need to confirm integrity_monitor.py doesn't depend on fingerprint.py for anything still
  in active use before deleting (check usage there first) — being replaced by/superseded by
  whatever the new approach is (not specified yet).
Deprecated feature removed: backend/fingerprint.py + all /api/fingerprint/* routes, gui_next ScreenFingerprint.tsx + nav entry + AppShell/Icon wiring, ScreenCollection.tsx Fingerprinted column/filter/sort/context-action, ScreenSetup.tsx purge option, AboutDialog.tsx dep listing, orphaned i18n keys (6 locales), and now-unused librosa/numba/soxr deps (requirements.txt + PROJECT.md). Legacy gui/ (PyQt6, frozen) and cli.py intentionally left calling now-404 endpoints per user decision.

TODO-205: Pipeline structural tier: implement P7+P1+P2 (+P3/P8) per design doc — shared hash/state cache, async job model
Priority: Medium
Status: Done
Added: 2026-07-07
Closed: 2026-07-09
Description: Implement instructions/PIPELINE_STRUCTURAL_TIER_DESIGN.md (design done 2026-07-07,
reviewed against sources). Phased plan in §9: Phase 1 Schema SHIPPED 2026-07-08 (two cache
tables + db helpers + tests/test_pipeline_cache.py, inert until consumed). Phase 2 async job
plumbing SHIPPED 2026-07-08 (/api/pipeline/run/start|status|cancel, per-st_dev drain threads
+ global worker semaphore; sync /run untouched). Phase 3 P7 state persistence SHIPPED
2026-07-08 (verify/lbdir served cached:true on fingerprint match, lbdir LB-guard, force
param on both routes; see design §9 as-built notes). Phase 4 P1 hash consultation SHIPPED
2026-07-08 (per-file md5+sha256 cache in verify_folder/_lbdir, filing source digest from
cache w/ fallback, stale_verify guard on all filing; tests/test_hash_cache_verify.py).
Phase 5 P3 LBDIR prefetch BACKEND HALF SHIPPED 2026-07-08 (per-LB dedup + 2-worker pool,
pending_fetch marker on lbdir mute, sync-scrape fallback retained; pending verdicts never
persisted/served cached; see design §9 Phase 5 as-built notes). Phase 5 GUI HALF SHIPPED
2026-07-09 (pending_fetch retry effect in ScreenPipeline.tsx: 5s poll, 6-attempt cap, once
lands it clears the autocomplete guard). Phase 6 P8 blocked-as-live-view SHIPPED 2026-07-09
(backend severity split — blocked escalates to attn only for no_date/no_route, transient
codes mount_offline/dest_exists/db_error/unknown fall through to done → GUI re-buckets to
shelf; auto re-resolve once per detail-panel open; bulk "retry blocked collects" toolbar
action; tests/test_p8_blocked_severity.py). Not done: design §6 optional auto-retry-on-
mount-reachability (only the on-open + bulk paths built). Remaining: Phase 7 GUI migration
(swap runSteps to /run/start + poll /run/status, zustand persist on the folder queue,
warm-start buckets from pipeline_folder_state, wire /run/cancel). Quick-win tier
(D1/D2/D3/P5) shipped 2026-07-07.
Phase 7 GUI migration shipped: runSteps→async /run/start+poll /run/status driver, stopRun→/run/cancel, folderQueueStore zustand persist, warm-start via new /api/pipeline/state route + mount hydration. Structural tier (design §9 Phases 1-7) COMPLETE. Verified: gui-check PASS, backend endpoint smoke-tested, 23 pipeline tests pass.

TODO-211: Extract _pipeline_process_folder severity logic into a pure, unit-testable function
Priority: Low
Status: Done
Added: 2026-07-09
Closed: 2026-07-09
Description: tests/test_p8_blocked_severity.py (TODO-205 Ph.6) tests a VERBATIM MIRROR of the severity block, not the real code — _pipeline_process_folder is a closure inside create_app() that boots live file/collection/integrity watchers against the live DB, so it can't be driven from a unit test (test_pipeline_smoke.py set this mirror precedent). Refactor the severity computation (backend/app.py ~6427-6449) into a module-level pure function taking the four step statuses + file_status/error_code + lb_number and returning the severity string; call it from the closure and point the P8 test (and any future severity test) at the real function so mirror/real drift is impossible. Low: current test is correct, just not load-bearing against real-code changes.
Extracted compute_pipeline_severity() as a module-level pure fn in backend/app.py; closure + new /api/pipeline/state warm-start route both call it; test_p8_blocked_severity.py now drives the real fn (mirror deleted). 23 pipeline tests pass.

TODO-174: Investigate consolidating attachment downloading — metadata scraper vs site crawler overlap
Priority: Low
Status: Done
Added: 2026-06-22
Closed: 2026-07-08
Description: Two separate mechanisms both download attachment files: the metadata scraper's
  download_files option (backend/scraper.py:195-247,423,453-501, wired through every scrape
  path in app.py via the scrape_attachments meta flag) downloads attachments while scraping
  an individual LB detail page; site_crawler.py (the incremental site crawler) independently
  discovers and downloads /files/ URLs site-wide and keeps entry_files.downloaded in sync
  (site_crawler.py:412-426). Neither is deprecated — both are still actively used — but the
  overlap may be worth consolidating into one path. Flagged as possibly complicated to
  untangle (the two paths have different triggers/granularity: per-LB vs site-wide), so this
  needs careful investigation before touching either, not a quick fix.
Investigated: keep both mechanisms (different triggers/granularity), consolidation rejected as high-risk/low-payoff. Two guardrails applied: scrape_entry now flags already-on-disk files downloaded=1 (fixes desync when site_crawler fetched first); site_crawler skips network fetch for /files/ URLs already on disk while keeping inventory + entry_files bookkeeping. 2 new tests; full suite 458 passed.

TODO-176: Performance page year dropdown — switch to a tabulated (grid) layout for readability
Priority: Low
Status: Done
Added: 2026-06-22
Closed: 2026-07-08
Description: The Year filter dropdown on gui_next/src/renderer/src/screens/ScreenBootlegs.tsx:
  243-277 (yearsOpen/yearsDropRef) renders years as a single-column scrollable list
  (maxHeight: 280, overflowY: 'auto') — across ~60+ years of touring this is a long, hard-to-
  scan list. Change it to a tabulated/grid layout (e.g. multiple columns of years, decade-
  grouped) so it's easier to read and pick a year at a glance.
Year filter popover in ScreenBootlegs.tsx switched from single-column scroll list to a 5-column CSS grid (~12 rows), 'All years' kept as full-width top row; popover widened 110->240. Typecheck + production build clean; no new i18n keys.

TODO-175: DB Editor LB filter box — support multiple comma/space-separated LB numbers
Priority: Low
Status: Done
Added: 2026-06-22
Closed: 2026-07-08
Description: The LB# filter box on gui_next/src/renderer/src/screens/ScreenDbEditor.tsx:1428-1432
  (lbFilter state, dbeditor.lbFilter label) only matches a single LB number — backend
  /api/dbedit/table/<name>/rows (backend/app.py:2800-2864) requires lb_filter to be a single
  integer (`lb_filter.lstrip("-").isdigit()` → `lb_number = ?`). If the user types multiple
  numbers (e.g. "4929, 5683, 9627") it should pull up rows for all of those LB numbers
  (lb_number IN (...)) instead of only matching/accepting one.
Backend /api/dbedit rows lb_filter now accepts comma/space/mixed-separated LB numbers via parameterized lb_number IN (...); any invalid token falls back to unfiltered (prior semantics). GUI box already passes the raw string through, so it works end-to-end. 7 new tests + 162-test regression pass.

TODO-149: setlist.fm scraper — true incremental update (early-exit pagination)
Priority: Low
Status: Done
Added: 2026-06-17
Closed: 2026-07-08
Description: run_update() in setlistfm.py always walks every API page even when
  force=False. The API returns shows newest-first, so pagination can stop as soon
  as a setlistfm_id is found that already exists in setlistfm_shows. Implement
  early-exit: after INSERT OR IGNORE, check if the row was already present; if a
  full page of shows is all-known, stop paginating. Reduces API calls from ~200
  pages to however many new shows there are since the last sync.
run_update() early-exits when force=False and a full page yields zero newly-inserted rows (INSERT OR IGNORE rowcount); force=True keeps the full walk. stop_reason/pages_fetched logged. 3 new stubbed-API tests; full suite 449 passed / 5 skipped.

TODO-208: SessionEnd hook: flag unrecorded changes on /clear, surface in next session brief
Priority: Low
Status: Done
Added: 2026-07-07
Closed: 2026-07-08
Description: SessionEnd hook (fires on /clear and exit) runs the same staleness check as .claude/hooks/changelog_check.sh; if source files changed but CHANGELOG.md head is not today, write a flag file that .claude/hooks/session_brief.sh surfaces at next SessionStart ('previous session ended with unrecorded changes — run /session-close first'), then clear the flag. Closes the bookkeeping gap across the /clear boundary; Stop hook alone only warns per-turn.
.claude/hooks/session_end_check.sh (SessionEnd, registered in settings.json) writes .claude/state/session_end_stale.flag when source changed but CHANGELOG head is stale; session_brief.sh surfaces the warning at next SessionStart and clears the flag. Round-trip verified; .claude/state/ gitignored.

TODO-207: gui_next locale key-parity check script (spec D6 remnant)
Priority: Low
Status: Done
Added: 2026-07-07
Closed: 2026-07-08
Description: A small key-diff script (keys in en.json missing from de/fr/es/it/nl) runnable standalone and from the Stop hook or /gui-check; the DeepL gui-next-i18n skill only reports parity when run manually. Source: archive/specs/FABLE_PIPELINE_DEVLOOP_IDEATION.md idea D6.
tools/gui_next_locale_parity.py added (dotted-path key diff en.json vs de/fr/es/it/nl, exit 0/1/2). Current status: full parity, 1381 keys in all 6 locales. Standalone only, not hook-wired.

TODO-206: gui_next: fix 14 baseline renderer typecheck errors, then add typecheck to pre-commit
Priority: Low
Status: Done
Added: 2026-07-07
Closed: 2026-07-08
Description: pre-commit currently gates Python only (ruff); the dirty renderer typecheck baseline makes /gui-check's 'no new errors' comparison fuzzy. Known errors include IconButton disabled prop and shiftKey-on-ChangeEvent in ScreenPipeline.tsx. Fix the 14 baseline errors, then wire typecheck into pre-commit alongside ruff.
Done with BUG-236: 14 baseline errors fixed, tsc -b + build clean, typecheck wired into pre-commit alongside ruff.

TODO-292: TapeMatch recall recovery (CC_TAPEMATCH_FIXES) — remaining Tasks 2-7
Formerly: TODO-198 (duplicate, opened 2026-07-02)
Priority: Medium
Status: Done
Added: 2026-07-02
Closed: 2026-07-08
Description: Task 1 landed 2026-07-02 (regression.py harness + tapematch/verdict.py single-source-of-
  truth clustering; observations.db recovered from Trash; baseline reproduced via `freeze` +
  `score --cached`, exit 0). No-audio scaffolding for Tasks 2-4 also landed: config keys
  (fingerprint.cluster_threshold_staircase/_curator, secondary_match.hiss_merge_median_lofi/
  hiss_lofi_ceiling_hz), verdict.py conditional thresholds + lo-fi hiss relaxation, and the pairs
  schema gained windowed_frac/hiss_frac/hiss_median/fp_score/nyquist_capped_a/_b (populated by
  insert_pairs going forward). Scope was capped at Tasks 1-4 (pause before the expensive 5-7 audio
  work) per user decision 2026-07-02.
  REMAINING (all need AUDIO re-runs — the budget-gated part):
  - Task 2: run `tools/tapematch/rerun_cat3.py` (Cat-3 focused re-run). NOTE: the documented FN
    query matches 137 pairs, not the spec's stale "6"; bound with --limit/--dates. Records
    before/after verdict; unchanged pairs reassign to Cat 1/2/4.
  - Tasks 3/4 gates: `score --cached` for the staircase/curator/lo-fi threshold changes only becomes
    valid after re-running the affected dates so the new secondary-metric columns are populated
    (historical rows have them NULL). Also: curator-lineage (Task 4.1) and hf_ceiling/nyquist_capped
    (Task 4.2) are NOT yet wired into the LIVE cli.py clustering metrics builder (lb numbers +
    per-source HF evidence aren't threaded to the cluster call) — they work in the harness/verdict
    path but not in a live session. Wire those before running the Task 3/4 audio gates.
  - Task 3.1: already implemented in cli.py (either-side staircase, line ~497) — spec premise was
    stale. Remaining work is the diagnostic (instrument why one-sided-staircase Cat-2 pairs still
    read windowed_frac~0), which needs a live run on a known Cat-2 date.
  - Tasks 5-7 (estimate_ratio_v2 + duration prior + confidence gating; residual_ppm_from_lag_curve;
    pitch_ratio_pyin; ratio-invariant triplet fingerprint) — DEFERRED, out of the current scope cap.
  Pre-existing (not caused by this work): the test_batch_queue-family tapematch tests hang when run
  against the real mounted /mnt collection (run_batch/find_lb_folders scan the live collection). The
  208 tests exercising the changed code all pass. Consider isolating those tests behind a fixture.
  Relates to: [[TODO-184]] (tapematch same-source FN rescue), [[TODO-170]] (TapeMatch GUI).
Confirmed complete: CHANGELOG.md 2026-07-02 entries after the Task-1 snapshot show Tasks 2-7 all landed same-day — Task 2 rerun_cat3.py executed (0/6 Cat-3 flipped), Tasks 3.2/4.1/4.2 staircase+curator-lineage+hf_ceiling wired into live cli.py and validated, Tasks 5-7 (estimate_ratio_v2/residual_ppm_from_lag_curve/pyin/triplet) implemented and calibrated (triplet rejected/disabled after live calibration showed false merges). Final: recall 41.6%/precision 98.6%/fp=9 vs 38.3%/98.2% baseline. Full writeup: tools/tapematch/RECALL_RECOVERY_REPORT.md. Further gains scoped to CC_TAPEMATCH_ADDON.md (TODO-199).

TODO-202: TapeMatch densification probe (12×60s excerpts) for Rule D recovery
Priority: Low
Status: Done
Added: 2026-07-04
Closed: 2026-07-05
Description: Tier B attributed the nmfp TP low tail to a sparse-excerpt artifact (5×60s
excerpts of differently-trimmed transfers sample different songs); re-embedding at 12×60s
could lift the zero-FP recovery above the shipped +25 flips. OUTCOME: full-population 12×
embed (~8.5h, 1942 extracted + 523 pilot-cached, 2 sources absent) + v1/v2 sweeps ran; the
pre-registered gate (flips > 25 at abs fp ≤9 v1 AND ≤6 v2) is met only at the both_tol
0.725 plateau edge — 26 flips, net +1 TP with churn (−3 shipped recoveries, +4 gains, one
gain 0.015 above bar), one step from the 0.700 FP cliff the 5× calibration explicitly
refused (config.yaml "one-step margin" comment). At margin-respecting thresholds ≥0.750,
12× = exactly 25 flips = no improvement; sparse-excerpt hypothesis falsified as a broad
effect. DECISION: 12× REJECTED, kept 5×/t_emb 0.75. Artifacts retained for TODO-204
(embed_cache_12x/, fullset_pairs_12x_scores.json). Side product: BUG-237 found+fixed
(emb_fullset_eval.py acceptance check stale post-Rule-D ship). Full analysis:
tools/tapematch/TIER_B_FULLSET_REPORT.md "Densification probe" section.

TODO-200: TapeMatch live-session embedding integration (Rule D production path)
Priority: Medium
Status: Done
Added: 2026-07-04
Closed: 2026-07-04
Description: Live sessions now populate pairs.emb_score/emb_score_global via
tools/tapematch/emb_live.py, hooked after insert_pairs in tapematch_session.py (same
transaction). Cache misses subprocess into .venv-nmfp (nmfp_embed.py --eval-set, temp
worklist under tools/tapematch/tmp/); scoring shared with emb_score_pairs.score_pair; any
failure (missing venv, crash, timeout) leaves NULL → Rule D abstains safely. Gated by
config.yaml rule_d.live_embed. Never overwrites non-NULL with NULL; self-pairs skipped.
Verified: 4 new unit tests + 177 equivalence tests pass; score --cached byte-identical
(tp=684 fn=891 fp=9 tn=1381); live run 20260704_171831 (1998-10-28) wrote real emb scores
on all 10 fresh pairs rows (cache-hit path) with zero frozen-verdict changes — the one
same_family pair scored emb_global 0.967, independently corroborating its low-confidence
0.520-corr merge.

TODO-199: TapeMatch add-on approaches (CC_TAPEMATCH_ADDON) — lineage forensics + learned similarity
Priority: Medium
Status: Done
Added: 2026-07-02
Closed: 2026-07-03
Progress: All three tiers concluded. Tier 0 (Task 1) DONE — re-based recall ceiling to ~80% (36.7%
  curator label noise in the corr<0.05 FN sample). Tier A (Tasks 2-5) DONE — flaw signal
  precision-safe but marginal (+0.1 recall pt), left dormant; stationarity/env rejected. Tier B
  (Task 6) REJECTED 2026-07-03: nmfp (neural-music-fp ckpt-100) embedded all 184 eval sources;
  gap p10(TP)-p90(TN) = -0.034 aligned / +0.007 global, below the >=0.10 bar, despite strong
  central separation (TP median 0.912 vs same-show-TN 0.150). Killer TN tail was LABEL NOISE (3
  frozen negatives waveform-contradicted corr 0.92-0.95, flagged label_suspect=1). Full report
  tools/tapematch/TIER_B_EMBED_REPORT.md. Tier C (Task 7) REJECTED 2026-07-03: from-scratch
  contrastive encoder (ConvEncoder 587,712 params, augment.py's 7-op AugmentChain, same-show hard
  negatives mined from observations.db) trained 30 epochs/7170 steps (69.8 min, final loss
  ~0.029). Gate 7.3.1 (aug-sanity) PASS (mean=0.964, bar >=0.80). Gate 7.3.2 (decisive,
  embed_eval.py on all 184 eval sources): tol=0 gap -0.017, tol=2 gap -0.074 — both below the
  >=0.10 bar and both WORSE than Tier B's pretrained-model baseline (TP/TN medians barely
  separate: 0.520/0.441 vs nmfp's 0.912/0.150). Confirmed with user: REJECT per the pre-agreed
  protocol, no threshold-shopping — no Rule-C wiring, no pairs.emb_score, no verdict/regression.py
  changes. FINAL STATE (unchanged from CC_TAPEMATCH_FIXES): recall 41.6%, precision 98.6%, fp=9.
  Follow-on: built tools/tapematch/dump_calibration_audit.py + build_calibration_audit_html.py +
  calibration_audit.json/.html — an interactive audit table of all 2965 frozen pairs' truth labels
  vs current verdicts vs the LB catalog relation-text, for manually spot-checking label quality
  (motivated by the label-noise findings above). Full narrative in
  tools/tapematch/CALIBRATION_PROGRESS.md.
Description: Spec written (instructions/CC_TAPEMATCH_ADDON.md) for breaking past the ~42% recall
  ceiling documented in tools/tapematch/RECALL_RECOVERY_REPORT.md (93% of FN are non-correlating;
  hand-engineered waveform/speed levers exhausted at 41.6% R / 98.6% P, fp=9). Three tiers:
  Tier 0 (Task 1) FN forensic audit + curator label-noise quantification → re-based recall ceiling;
  Tier A (Tasks 2-5) content-blind lineage-forensic signals — shared-flaw (dropout/click/cut) event
  fingerprint, spectral-ratio stationarity, band-limited envelope corr (conjunctive-only), verdict
  addon_links rules + coverage instrumentation; Tier B (Task 6) pretrained neural-fingerprint
  embedding eval (inference only, gap-gated); Tier C (Task 7) contrastive embedding trained with
  same-show different-source hard negatives (the triplet failure mode weaponized), curator labels
  eval-only. Every signal gated by the generalized calibration protocol: same-date different-source
  TN population mandatory, TP/TN gap >= 0.10 or structural reject, absolute fp <= 9 on the frozen set.

TODO-197: Re-run the WTRF skipped-review entries to assess BUG-231/232 checksum-search gains
Priority: Medium
Status: Done
Added: 2026-07-01
Closed: 2026-07-01
Description: The checksum body-search + cross-recording guard (BUG-231/232, backend/wtrf_scraper.py)
  landed after the batch-85 pass that produced wtrf_skipped_review.md (85 LB>16000 entries with no
  confident match). Re-ran all 85 with `tools/wtrf_fetch_missing.py --lbs <list> --delay 2.0
  --add-to-qbt --paused` (2h44m — much slower than the ~30 min estimate; many entries had 20–37
  candidate posts, each needing a checksum-body fetch). Result: 30/85 (35%) now resolve
  automatically (28 definitive, 1 high, 1 medium; 14 qbt_added, 16 downloaded-only), 13
  needs_review, 11 ambiguous, 31 not_found (mostly genuinely absent — disqualified as tagged for a
  different LB or outside the 6-month window). Full breakdown in wtrf_skipped_review_rerun.md.
  Found two follow-up issues: BUG-233 (junk "UTF-8.torrent" filename) silently overwrites every
  downloaded torrent in a batch run except the last one and any added to qBittorrent immediately —
  14 of this run's 30 matches have no retrievable file on disk. Filed BUG-234: LB-16404/16405/16406
  (three different dates/venues) all matched the same WTRF topic 55005 — a confirmed false match
  from the checksum search, needs investigation.

TODO-198: Add "Quality" page to library detail panel — LB Rating + AI Quality Index
Priority: Medium
Status: Done
Added: 2026-07-01
Closed: 2026-07-01
Description: New `GET /api/quality/<lb>` route (`backend/app.py`) reads the latest Concert
  Ranker scan row (`quality_recording_scores.abs_grade`/`abs_score`/`final_score`/`verdict_text`).
  `RecordingDetailPanel` in `gui_next/.../DetailPanel.tsx` gains a fourth tab, "Quality" (owned
  rows only, alongside Overview/Assets/Seed & Share), rendering the catalog LB Rating and the AI
  Quality Index (Concert Ranker's letter grade + score/100) as bold side-by-side `Fact` cards,
  plus the verdict text below. New i18n keys `library.panel.tabQuality` / `library.quality.*` in
  all 6 locales (DeepL). No schema changes — reuses the existing Concert Ranker tables.

TODO-196: Add custom app icon (packaged + window/taskbar), replace generic Electron gear icon
Priority: Low
Status: Done
Added: 2026-07-01
Closed: 2026-07-01
Description: Implemented custom LB icon in gui_next/resources/icon.png (512x512 PNG) for both
  packaged app/installer (electron-builder) and running/dev window + Linux taskbar (BrowserWindow
  icon option in gui_next/src/main/index.ts). Icon is picked up by buildResources convention for
  macOS/Windows installers, and explicit icon path for window decoration + taskbar on all platforms.

TODO-191: Concert ranker — validate and integrate speech_band_snr_db + new waveform detectors
Priority: Medium
Status: Done
Added: 2026-06-25
Closed: 2026-06-26
Description: Validated three new metrics (speech_band_snr_db, brickwall_score,
  single_ch_transient_count) on scan 17 (320 rated AUD recordings, decade-stratified).
  Forward selection + commentary Δ/σ audit results:
    - speech_band_snr_db: rho=+0.409, Δ/σ=+0.75 (good commentary signal) but NOT selected
      by forward selection — subsumed by existing predictors (hf_ceiling_hz, crowd_snr_db,
      hiss_floor_db). Kept in POLARITY (+1) for family scoring.
    - brickwall_score: rho=-0.179, Δ/σ=-0.18 (no signal). Kept in POLARITY (-1).
    - single_ch_transient_count: rho=+0.239, BACKWARDS vs commentary (bad recordings have
      MORE transients — confounded by performance energy, not just mic stability). Not selected.
      Kept in POLARITY (-1).
  QUALITY_MODEL not updated — scan 8 (2798 samples) model remains authoritative; scan 17
  fit has higher Spearman (0.716 vs 0.664) but worse within-1-tier (51.7% vs 75.9%)
  due to smaller, stratified sample. tools/fit_aud_quality_model.py updated to include
  all three in candidate pool for future full-corpus rescans.

TODO-190: Concert ranker — TV band detection in HF native probe
Priority: Low
Status: Done
Added: 2026-06-25
Closed: 2026-06-25
Description: Detect CRT monitor scan-frequency artifact (~15.6 kHz) captured during analog
  transfers. Implementation: _tv_band_flag(p) added to features.py — checks for a narrow
  elevated band (>6 dB above 13-14k and 16.5-18k neighbors) in the 14.5-16.5 kHz range with
  high variance across NativeProbe windows (the band pulses in/out; steady tone = 0). tv_band_flag
  (0/1) added to extract_hf_native() return dict and POLARITY (0 = informational, not a quality
  penalty). NativeProbe.window_psds_db field added to audio/cache.py so per-window energy variance
  can be measured without a second decode. 2 tests pass.

TODO-189: Concert ranker — discriminate mini-disc / 32k DAT / cassette in HF detection
Priority: Medium
Status: Done
Added: 2026-06-25
Closed: 2026-06-25
Description: Distinguish three acoustically distinct HF source signatures from the existing
  generic lossy_brickwall flag. Implementation from averaged NativeProbe PSD:
  _minidisc_parapet_score(p): looks for partial-energy shoulder in 15-17k range (ATRAC alternating
  cutoff leaves "stepped" shape averaging to a sub-reference shoulder) with nothing above 17k,
  including an alternation check (|e_15_16 - e_16_17| > 6 dB). Returns 0-1 score.
  _32k_dat_flag(p): clean Nyquist wall at 16k — >30 dB drop from 12-16k to 16-20k with above
  region at noise floor. Most reliable detection of the three.
  _cassette_rolloff_flag(p): gradual slope above 17k (5-25 dB from 15-17k to 17-18k, some signal
  in 18-20k as tape hiss). All three added to extract_hf_native() return dict and POLARITY (-1).
  NativeProbe.window_psds_db populated in build_native_probe(). 4 tests pass.
  Note: minidisc detection is approximate from averaged PSD (the alternating staircase averages
  to a shoulder shape, not the per-frame step visible in the spectrogram); a per-frame STFT pass
  would be more precise but requires a separate decode.

TODO-188: Concert ranker — flaw vocabulary text feature extraction from DB description field
Priority: Medium
Status: Done
Added: 2026-06-25
Closed: 2026-06-25
Description: Parse 18 artifact/flaw vocabulary keys from entries.description using regex patterns
  matching the LB site's controlled vocabulary. Implementation: concert_ranker/text_features.py
  (new file) — extract_text_features(description) → dict with keys txt_clipping, txt_brickwall,
  txt_limiting, txt_digipop, txt_dropout, txt_gap, txt_mic_hit, txt_hf_streak, txt_compression,
  txt_minidisc, txt_floating_parapet, txt_32k_dat, txt_talking, txt_singing, txt_remaster,
  txt_tv_band, txt_cassette, txt_eac_match (all 0.0/1.0). extract_text() wrapper added to
  features.py. Injected into calibration metrics in calibration.py:build_samples() (DB-side,
  no rescan needed) and at rerank time via _inject_text() in cli.py (mirrors _inject_dff()).
  All 18 keys added to config.POLARITY. 9 tests pass.
  Next step: calibration run to fit weights; expect txt_clipping/txt_digipop/txt_eac_match
  to carry strong negative weight; txt_talking/txt_singing moderate negative.

TODO-287: tapematch — low-band/time-warp fallback for speed-offset misses
Formerly: TODO-140 (duplicate, opened 2026-06-13)
Priority: Low
Status: Cancelled
Added: 2026-06-13
Closed: 2026-06-25
Description: Falsify-first pilot (calibrate_lowband.py) tested 250–2000 Hz energy-envelope
cross-correlation on 1989-06-04 and 1990-01-12 "missed" pairs. Positive control
(LB-07214/LB-10916) correctly scored +0.938. Confirmed-distinct same-show pair
(LB-02470/LB-02478, no curator claim) scored +0.357 — above every "missed" claimed-same
pair (max +0.201). Several missed pairs scored negative (−0.114 to −0.128), suggesting
genuine source differences or polarity inversion rather than recoverable low-band signal.
No threshold can separate missed pairs from confirmed-distinct pairs. Root cause: the
250–2000 Hz band captures shared musical dynamics (same songs, same concert) equally for
same-source and different-source recordings — the same fundamental problem that eliminated
200–4kHz fingerprinting for TODO-185. match.lowband_envelope_corr() retained in codebase
with unit tests (tests/test_lowband_corr.py, 4 passing) for future use; not wired into
cli.py. Full data table in BASELINE.md Task 10.

TODO-144: tapematch — piecewise alignment for staircase/staircase pairs
Priority: Low
Status: Cancelled
Added: 2026-06-13
Closed: 2026-06-25
Description: Falsify-first pilot on 2001-10-30 (calibrate_piecewise.py). Detected
  splice points via new align.locate_splice_points() (reuses the steps array that
  interpret_curve computed but discarded). Same-source pair (LB-07888/LB-08413) found
  11 splice points on each side (union = 22 boundaries, 23 micro-segments); different-
  source pair (LB-08413/LB-13258) found 1+1. Per-segment windowed_median p50: same-
  source 0.004, different-source 0.005 — different-source scored higher again, same
  conclusion as Task 5. No gap at any granularity. Additional finding: staircase
  detection over-triggers at step_flag_sec=0.5s (10 of 11 detected steps are lag-
  estimation noise; only the 23.4s max_step is a real splice). The union-of-splice-
  points approach creates misaligned segment boundaries that hurt rather than help.
  BASELINE.md Task 9 documents the full data. align.locate_splice_points() and
  tests/test_splice_points.py (5 passing) are retained for potential future use.

TODO-185: tapematch — segment-level overlap rescue (clapping-wav / partial-source matching)
Priority: Medium
Status: Cancelled
Added: 2026-06-24
Closed: 2026-06-25
Description: Three falsify-first pilots run against 1991-11-05 (the motivating example) and
  cross-validated on 2001-10-30 + 1989-06-04. All three approaches failed:
  (1) best contiguous run on 60s residual_corr windows — all pairs (positives and negative
  control) settled to windowed_median 0.002–0.013, longest run above any threshold = 0 windows,
  at both ±10s and ±120s lag search.
  (2) 6–8 kHz HF-band windowed fingerprinting — max-statistic floor ~0.07 for all pairs;
  full-band produces identical results (HF peaks dominate the local-max filter even without
  band restriction).
  (3) 200–4000 Hz crowd/clap-band windowed fingerprinting — found apparent signal on 1991-11-05
  (0.19–0.24 for 3 claimed pairs vs 0.103 negative control), but cross-validation on 2001-10-30
  and 1989-06-04 showed confirmed-distinct same-show pairs scoring 0.235–0.301, entirely
  overlapping the claimed-positive range. The 1991-11-05 negative control (0.103) was an
  anomalously low same-show score. The 200–4kHz band is dominated by shared musical content
  (same songs, same concert) and cannot separate a localized clapping-wav match from
  same-show-different-source background.
  Root cause: the target (a few seconds of shared crowd noise) cannot be separated from
  same-show musical content at 20s window granularity without onset-aligned sub-second event
  matching or a fundamentally different signal. BASELINE.md Task 8 documents all three findings.
  New code added (not wired into cli.py): windowed_fingerprints(), best_window_fingerprint_match(),
  _fingerprint_hashes() in match.py; tests in test_fingerprint_windows.py (4 passing).
  Calibration scripts: calibrate_contig_run.py, calibrate_fingerprint_localize.py,
  calibrate_fingerprint_baseline.py.

TODO-289: Unified Library — visual refinement (typography roles + tabbed detail panels)
Formerly: TODO-151 (duplicate, opened 2026-06-22)
Priority: Medium
Status: Done
Added: 2026-06-22
Closed: 2026-06-22
Description: Implement the Unified Library Pixel Spec (instructions/library/Unified Library Pixel
  Spec (standalone).html; reference build "Unified Library (refined)"). Normalize the Library
  screen's 14 sizes / 6 weights down to nine --t-* type roles + four --w-* weights + --track-eyebrow
  (tokens.ts), replacing every raw fontSize/fontWeight literal in ScreenLibrary.tsx and
  DetailPanel.tsx. Convert both detail panels (by-performance and by-recording) from a flat scroll
  to a pinned identity block + tab strip + swappable pane, making Seed & Share a peer tab. Rework the
  performance-table column model (drop dead 32px spacer, fixed widths sized to content, trailing flex
  spacer) and widen the recording ★ column to 48px. Fixed BUG-217 (summary wrap) and BUG-218 (★ clip)
  in passing. Build + typecheck green; visuals verified by user.
  Scope notes: table.tsx left unchanged (shared header; spec marks the change optional); recording-lens
  scope-dependent columns and the existing AssetStripZone/ShareSeedZone reused-in-place rather than
  rewritten into the spec's asset-row layout (per §12 "repositioned, not rewritten").

TODO-150: Unified Library — TapeMatch backend integration + Library screen
Priority: High
Status: Done
Added: 2026-06-18
Closed: 2026-06-20
Description: Build the unified Library screen per instructions/design_handoff_unified_library/
(see README.md for doc index). Decisions locked in: TapeMatch family backend integration
happens FIRST (doc 07 — recording_families + tapematch_family_meta tables, schema v7,
import_master_db() backward-compat guard, backend/tapematch_sync.py, POST /api/tapematch/sync,
GET /api/tapematch/families), so the performance lens reads real family data from day one
instead of shipping the no-families flat fallback. src source-type gets a new curator-edited
DB column (not heuristic-parsed) — populated manually per-entry via the step (8) detail-panel
editor only; no one-time classifier off source_chain/description to pre-seed values, even
though source_chain already has equipment-chain text for ~52% of entries (8613/16630) that
would hint at SBD vs AUD — confirmed-by-curator beats inferred-and-maybe-wrong.
Performance/show grouping gets its own dedicated backend
aggregate endpoint (not client-side, not bolted onto /api/search); family data stays a
separate fetch merged client-side by lb_number (doc 07 §4/§5), not JOINed into that endpoint.
"system" theme mode resolves explicitly via getSystemMode() before indexing the new palette
table. Batched relocate/remove handlers ship as part of bulk-action parity, not deferred.
Search/Collection screens stay live, untouched, not retired this pass.
  Build order: (1) TapeMatch backend integration [doc 07] (2) theme additions [doc 01]
  (3) src column migration (4) recording lens / no-families fallback (5) performance-grouping
  backend endpoint (6) performance lens (7) shared action registry + batched relocate/remove
  (8) detail-panel zones (9) screen/route/nav (10) i18n.
  Build order step (1), TapeMatch backend integration [doc 07], is DONE (2026-06-18):
  schema tables (recording_families/tapematch_family_meta, schema v7), import_master_db()
  backward-compat skip guard, backend/tapematch_sync.py, POST /api/tapematch/sync +
  GET /api/tapematch/families, end-to-end verified against the live DB (859 dates / 552
  families / 1320 recordings linked; idempotency + label_override survival + 1996-07-21
  ambiguous-rerun spot-check + backward-compat import all confirmed).
  Build order step (2), theme additions [doc 01], is DONE (2026-06-18): tokens.ts gained
  `palette` (frame theme: slate/blue/purple/green/graphite, PALETTES table ported verbatim
  from the handoff) and `cardStyle` ('framed'|'flat', default 'flat') on ThemeOptions;
  applyTheme() now resolves 'system' mode via getSystemMode() before indexing
  MODES/PALETTES/ACCENT_PALETTES/STATUS (closes the silent fallback-to-light bug); index.css
  got the --sep-* framed-card token block (adapted from the handoff's #frame to :root, since
  this app has no #frame element); ScreenThemes.tsx got new "Frame theme" and "Card style"
  cards plus a fix so handleImportTheme() round-trips the new fields. tsc --noEmit and
  `npm run build` both pass. i18n for the two new keys deferred to de/fr/es/it/nl per user
  request — revisit once the Library screen itself is further along; en.json has them, other
  locales fall back to English meanwhile.
  Build order step (3), src column migration [doc 03], is DONE (2026-06-18): `entries`
  gained a curator-edited `source_type` TEXT column (schema v8, MASTER_SCHEMA_VERSION
  7→8) for the `Soundboard|Audience|FM/Pre-FM|Master|Mixed` enum (SBD/AUD/FM/MST/MTX
  badge). Unlike `taper_name`/`source_chain`/`lb_category` this is never heuristically
  parsed — stays NULL until a curator sets it (editor UI is step 8, detail-panel zones).
  Wired into search_entries()/get_entries_by_lb_list()/get_collection() read paths.
  py_compile + full pytest suite pass (one pre-existing unrelated failure in
  TestFolderLink::test_replace_existing, from in-flight multi-LB folder-link work,
  not touched here).
  Build order step (4), recording lens / no-families fallback [doc 03], is DONE (2026-06-18):
  new `ScreenLibrary.tsx` — flat LB#-keyed table, client-side adapter merging `/api/search`
  (full catalog, incl. `source_type`) with `/api/collection/prefetch` (collection, fingerprints,
  wishlist, duplicates, xref_lb_numbers); no backend changes. Facet rail (scope/decade/status/
  rating/source/health), summary strip with live owned %, virtualized year-grouped table —
  this row shape is the no-families fallback the performance lens (step 6) will reuse.
  Deliberately bare per user decision: no context menu/detail panel/bulk bar this step (those
  are steps 7/8, to avoid throwaway rework); owned-row file-card fields (size/files/format/cds)
  and the "New" status value omitted (no backing data exists yet, not shipping placeholders).
  Reachable via a temporary nav-hidden `/library-dev` route in `App.tsx` (same pattern as the
  existing `/quicklookup`) pending real nav/route wiring in step 9. `tsc --noEmit` and
  `npm run build` both pass.
  Build order step (5), performance-grouping backend endpoint, is DONE (2026-06-18):
  `backend/db.py` gained `get_performances()`, exposed via new `GET /api/library/performances`
  in `backend/app.py`. Groups `entries` by raw `(date_str, location)` into shows, joining
  `bobdylan_shows` (venue/setlist-key/track-count), `setlistfm_shows` (tour), `bootleg_titles`
  (title) — a dedicated backend endpoint per the locked decision, not a client-side groupBy and
  not bolted onto `/api/search`. TapeMatch family data intentionally excluded (separate
  `/api/tapematch/families` fetch, merged client-side later in step 6). Optional fields (`dow`,
  `tour`, `setlist`, `tracks`, `title`) omitted rather than null-faked when no source data exists.
  Verified against a migrated copy of the live dev DB: 16,630 entries → 10,718 shows, ~150ms.
  py_compile passes on both touched files.
  Build order step (6), performance lens, is DONE (2026-06-18): `ScreenLibrary.tsx` gained a
  "By performance | By recording" lens toggle (defaults to performance — the new, richer view
  per `00-overview.md`). New `PerformanceLensView` fetches `/api/library/performances` +
  `/api/tapematch/families`, merges families by `lb_number` into the SAME `RecordingRow` objects
  already built for the recording lens (no separate owned/wish/dup/fp merge logic — reused
  by reference) so both lenses always agree on a recording's state. Ported `families()`/
  `rollup()` from the handoff's `perf-data.js` reference into TS (`familiesOf`/`rollupOf`):
  groups recordings by `fam` (or by `lb` when ungrouped), derives coverage
  (Covered/Upgrade/Gap/Undocumented). When no recording has a `fam`, every family collapses to
  one member — the no-families fallback falls out of this for free, no separate flat-rendering
  branch needed. Year-grouped virtualized table, show → family → member expand/collapse, its
  own facet rail (decade/coverage/source/best-rating) separate from the recording lens's.
  Deliberately bare per the established step-4 pattern: no detail panel, no bulk bar, no
  context menu, no family `note` (not exposed by `/api/tapematch/families` — out of scope to
  extend that endpoint here) — those remain steps 7/8. `tsc --noEmit` and `npm run build` pass.
  Build order step (7), shared action registry + batched relocate/remove [doc 02], is DONE
  (2026-06-18): new `components/library/actions.tsx` — one `LibAction` vocabulary
  (open/listen/acquire/share/assets/maintain groups), `buildRecordingActions()` and
  `buildPerformanceActions()`, a fixed-position grouped `ActionMenu` + `useActionMenu()` hook
  (same right-click convention as ScreenCollection.tsx's local ContextMenu), and
  `BulkActionBar`. Wired into both `ScreenLibrary.tsx` lenses: recording lens gained a
  checkbox column + multi-select bulk bar (Create torrent / Add to qBittorrent / Update
  location / Remove, batched); right-click on recording rows (both lenses' member rows) and
  performance-lens show rows opens the full grouped menu. All handlers call the SAME backend
  endpoints ScreenCollection.tsx already uses for these ids (qbt/add, torrent/create,
  preview_forum+post_forum, collection PATCH/DELETE, wishlist, fingerprint/build,
  spectrogram/generate, open/vlc, openPath) — no backend changes. Action ids with no existing
  backend/UI integration (`sources`, `notify`, performance-row `m3u`) are omitted rather than
  shipped inert, per 04-seed-data-and-punchlist.md's "wire it or hide it" rule — `m3u` would
  need a new `?lb_numbers=` filter on `/api/collection/export/m3u`, deferred as its own ticket
  rather than scope-creeping into this step. Added shared `Toast`/`ConfirmDialog` to
  `components/primitives.tsx` (ported from ScreenCollection.tsx's local copies) since Library
  needed action feedback and had neither. `tsc --noEmit` and `npm run build` both pass.
  Remaining build-order steps (8)-(10) — detail-panel zones, screen/route/nav, i18n — not
  started.
  Build order step (8), detail-panel zones [doc 02], is DONE (2026-06-18): new
  `components/library/DetailPanel.tsx` — `RecordingDetailPanel` and `PerformanceDetailPanel`,
  each zoned per the handoff: header (title/LB#/rating/source/status badges) -> `ActionBar`
  (1 primary action + Reveal inline, everything else in a `⋯ More` button that opens the
  SAME grouped `ActionMenu`/`openMenu` step 7 already wired for right-click) -> `ShareSeed`
  (status line + Add to qBittorrent / Regenerate / Post… + a single date-sorted, filterable
  torrents+forum activity log) -> `AssetStrip` (Attachments/Spectrograms/Map as state-bearing
  chips, not buttons) -> an optional Setlist line (performance panel only, when `tracks` is
  present). The unified activity log needed by ShareSeed is built **client-side** from
  `prefetch.torrents`/`prefetch.forum_posts` (already bundled by `/api/collection/prefetch`,
  grouped by `lb_number`) — no new backend endpoint, since the raw data already existed and
  ScreenCollection.tsx's own torrent/forum tabs were never actually merged either. Spectrogram
  readiness is the one bit of real per-row state that didn't already exist anywhere: checked
  lazily via the existing `/api/spectrogram/list` while the panel is open, not bulk-fetched.
  Attachment counts come from a new bulk `/api/attachments/cached` query (existing endpoint,
  not previously consumed outside ScreenAttachments.tsx) shared across both lenses. Wired into
  `ScreenLibrary.tsx`: recording lens renders the panel as a third flex column when a row is
  selected (`selectedLb`, already-existing dead state from step 4 — now live); performance
  lens adds `selectedMemberLb` alongside the existing `selectedId` (mutually exclusive —
  clicking a show row opens the performance panel, clicking a member row opens that single
  recording's panel instead). `tsc --noEmit` and `npm run build` both pass.
  Build order step (9), screen/route/nav, is DONE (2026-06-18): `App.tsx`'s temporary
  `/library-dev` route is now the real `/library` route; `AppShell.tsx`'s `NAV_GROUPS` Library
  group gained a featured "Library" nav item (id `library`, icon `library`) above "My
  Collection", per doc 05's nav placement spec — the existing featured "NEW" badge logic
  picks it up for free. No i18n changes needed: `appShell.nav.library` already existed in all
  6 locales (previously only the Library group header used it; same word, no real collision).
  `tsc --noEmit` and `npm run build` both pass. Remaining: step (10), i18n for in-screen
  Library strings (facet labels, lens toggle, etc. are currently hardcoded English).
  Loose ends tied up (2026-06-18): the step-7 `m3u` performance-row action (deferred at
  the time — "would need a new `?lb_numbers=` filter on `/api/collection/export/m3u`") is
  now wired: `/api/collection/export/m3u` accepts an optional `lb_numbers` query param
  (filename becomes `show.m3u` when filtered), `buildPerformanceActions()` gained the
  `m3u` action (exports the show's owned recordings), `ScreenLibrary.tsx` gained an
  `onM3u` handler using the same `blobDownload()` pattern as ScreenCollection.tsx/
  ScreenTrading.tsx. Verified against the live backend (full export still produces
  `collection.m3u`; `?lb_numbers=1` produces a 2-track `show.m3u`; non-matching/junk LB
  numbers degrade gracefully to an empty-but-valid `#EXTM3U` file). `sources`/`notify`
  stay omitted — there is no "find sources" search or notification system anywhere in
  the app to wire them to; building one would be a new feature, not a loose end of this
  ticket. The TapeMatch family `note` field also stays unexposed — `tapematch_family_meta.note`
  is always NULL today (no sync path or curator UI ever writes it), so exposing it via
  `/api/tapematch/families` would just be a permanently-empty field, which the project's
  "don't ship placeholder data" rule argues against. i18n (step 10) is DONE (2026-06-20): all in-screen Library strings extracted to a new
  `library` namespace (~214 keys, plural-aware) and the three files (ScreenLibrary.tsx,
  DetailPanel.tsx, actions.tsx) converted to `t()`; the shared action registry + coverageLabel()
  take a TFunction param since they are plain functions. de/fr/es/it/nl filled via DeepL (a few
  values flagged for a human pass in CHANGELOG). All build-order steps (1)-(10) complete; tsc-clean,
  `npm run build` passes. See TODO-151 (now in TODO_DONE.md)
  for the lb_category audit this step also prompted.
  Decision (2026-06-18): performance lens (step 6/`get_performances()`) now filters to
  `lb_category = 'concert'` only — radio/tv/interview/studio/rehearsal/soundcheck/
  compilation/other/unknown recordings have no real venue/setlist/tour and would render
  as bare, misleading show rows. They remain visible via the recording lens. TODO-151
  (now closed, see TODO_DONE.md) audited `lb_category` accuracy and decided/implemented
  the fix: `get_performances()` now also includes date+location-complete 'unknown' rows
  as degraded `confirmed: false` shows, recovering 198 real performances bobdylan_shows
  didn't track (mostly guest spots at other artists' shows).

TODO-155: Pipeline stage icons — implement design_handoff_pipeline_icons in gui_next
Priority: Medium
Status: Done
Added: 2026-06-20
Closed: 2026-06-20
Description: Ported the locked "Pipeline Stage Icons" handoff (Option D tactile tile · Pulse
  animation · Vivid palette) into the gui_next React + global-CSS stack. New reusable component
  components/pipeline/PipelineIcon.tsx exposes <PipelineIcon stage status size /> plus
  PipelineGlyph, PIPELINE_STAGES, and the PipelineStage/PipelineStatus types. The five glyphs
  (verify/lookup/rename/lbdir/collect) are original 24×24 line paths copied verbatim from the
  handoff. All tile geometry, the radial-gradient fill, the bevel/lift box-shadows, and the
  Pulse keyframes (double expanding ring + diagonal sheen, wrapped in prefers-reduced-motion:
  no-preference) live in index.css under .pipe-tile*; derived shades use color-mix(in oklab,…)
  off a single --pipe-mid per status so the palette stays consistent. Wired into the live pipeline:
  StageNode (PipelineParts.tsx) now renders a PipelineIcon tile instead of the old 22px circle, so
  both the per-row StageTracker in the queue table and the full-width StageStepper in the detail
  view show the tiles; STAGE_TO_TILE / STATE_TO_TILE maps bridge the tracker's 'file'/'mute'
  vocabulary to 'collect'/'pending', running stages now Pulse instead of spin, and the
  current-stage accent ring is preserved.

TODO-154: Unified Library — default views should exclude Private/Missing LB entries
Priority: Medium
Status: Done
Added: 2026-06-19
Closed: 2026-06-19
Description: Both lenses showed Private and Missing-status entries by default, mixed in with
  Public ones, with no visual distinction beyond the Status badge color. User wants both
  hidden from the default view. Recording lens: filteredRows now hides Private/Missing when
  no Status filter chip is active; explicitly selecting the Public/Private/Missing chips still
  works exactly as before (additive toggle), so Private/Missing remain reachable, just not the
  default. Performance lens: has no per-recording Status filter, so Private/Missing recordings
  are now dropped unconditionally from each show's recordings array before family grouping and
  coverage rollup (rollupOf/familiesOf), not just hidden by a default — there's no chip there
  to opt back in with. Side effect: a show whose only recordings were Private/Missing now
  rolls up as coverage='Undocumented' rather than showing hidden entries; family/coverage
  counts shrink accordingly when a private member existed.

TODO-153: Unified Library — SourceBadge always blank (entries.source_type is NULL for all rows)
Priority: Medium
Status: Done
Added: 2026-06-19
Closed: 2026-06-19
Description: Data audit during PerformanceDetailPanel rewrite found entries.source_type
  (curator-edited) is NULL for all 16,630 entries, so SourceBadge in the Unified Library
  detail panel always rendered the dashed empty placeholder. Added classify_source_type()/
  _classify_source_text() in backend/db.py: a conservative keyword classifier over
  entries.source_chain (preferred — already label-extracted by extract_taper_and_source)
  falling back to raw description, recognizing Soundboard/FM-Pre-FM/Mixed/Audience.
  Deliberately excludes "Master" — in trader lineage text it almost always means "first-gen
  copy off a master tape" (a generation marker), not an actual studio/soundboard master
  source; guessing wrong there would mislabel large numbers of audience tapes. Also guards
  against vinyl "Matrix: BDGD"-style runout/catalog codes being misread as a SBD+AUD matrix
  mixdown. search_entries() and get_performances() apply this as a display-only fallback when
  the column is empty. Classifies ~3,805 of 16,630 entries (Audience 3160, Soundboard 579,
  Mixed 34, FM/Pre-FM 32); the rest still show "—" rather than risk a wrong label.
  Follow-up same day, at user's explicit request: bulk-persisted those 3,805 guesses into the
  actual entries.source_type column (backed up DB first via backup_database()), reversing the
  original "never heuristically backfilled" design intent for this field. The live classifier
  fallback in search_entries()/get_performances() is now redundant for those specific rows but
  left in place — harmless, and still useful for any new entries added later.
  Second follow-up same day, at user's explicit request: per tape-trading convention (audience
  is the unstated default for live recordings — soundboard/FM/mixed get called out explicitly
  because they're notable), defaulted source_type='Audience' for the remaining NULL rows where
  lb_category IN ('concert','unknown') AND description is non-empty (10,972 rows; backed up
  DB first). Deliberately skipped the 408 non-concert rows (studio/tv/interview/compilation/
  rehearsal/radio/soundcheck) and the 1,445 rows with a completely empty description — neither
  fits the "default to Audience" rule. entries.source_type is now populated for 14,777/16,630
  rows (88.8%); 1,853 remain NULL.
  Third follow-up same day: user identified a 6th real source category the original taxonomy
  was missing — ALD (Assisted Listening Device, a venue's wireless feed for hard-of-hearing
  patrons, tapped with a receiver; neither true Audience nor true Soundboard). Added _SRC_ALD_RE
  to backend/db.py (checked first, ahead of Soundboard, since "Soundboard...(ALD is the source)"
  is a clarification, not two competing guesses) and ALD entries to the SRC_ABBR/SOURCE_FULL/
  SRC_HUE maps in ScreenLibrary.tsx and DetailPanel.tsx. Re-tagged the 37 entries whose
  description names ALD explicitly with source_type='ALD' (backed up DB first), overriding
  whatever the two earlier bulk passes had swept them into (21 Audience, 13 Soundboard, 3
  Mixed).

TODO-151: Audit lb_category classification accuracy
Priority: Medium
Status: Done
Added: 2026-06-18
Closed: 2026-06-18
Description: classify_entry_categories() (backend/db.py:2138) assigns lb_category via a
  3-tier heuristic. Audited the live DB (16,630 entries): concert=14092, unknown=2043
  (~12.3%), tv=97, studio=96, interview=96, compilation=84, rehearsal=81, radio=30,
  soundcheck=11. Spot-checked the 252 'unknown' rows with a fully-specified date + location
  and found most are real performances bobdylan_shows doesn't track — largely guest
  appearances at OTHER artists' shows (Dire Straits, U2, Tom Petty, Grateful Dead, Bruce
  Springsteen, Eric Clapton).
  Root cause found: `dylan_performances` (5127 rows, imported from a fan-maintained
  performance database) already has these dates tagged with category `GUEST` (66 rows) and
  `NET` (3433 rows — "Never Ending Tour" era, NOT "internet" as the code first suggested;
  ~97% already overlap bobdylan_shows via tier 1, but ~106 long-tail NET dates didn't) —
  neither code was in `_PERF_CATEGORY_MAP`, so tier 2 silently skipped them and they fell
  through to tier 3/unknown. Also found `SIDEMAN` (38 rows, backing-musician studio
  sessions for other artists, e.g. the Harry Belafonte session) unmapped. Fix: added
  GUEST -> concert, NET -> concert, SIDEMAN -> studio to `_PERF_CATEGORY_MAP`; bumped the
  one-time classification backfill from `lb_category_backfill_v1` to `_v2` so existing
  installs reclassify automatically on next launch. Verified end-to-end via a real backend
  restart (not a raw DB script): concert 14092->14329 (+237), unknown 2043->1811 (-232),
  studio 96->101 (+5); confirmed via `/api/library/performances` that 1986-02-19 Melbourne,
  1987-02-19 Palomino Club, 1987-04-20 LA Sports Arena, 1988-05-29 Lone Star Cafe, and
  1992-03-28 Brisbane all now resolve as normal (non-degraded) shows.
  Also added a `get_performances()` venue fallback: when `bobdylan_shows` has no row for a
  show's date (true for nearly all GUEST dates, since they're not Dylan's own shows), venue
  now falls back to `dylan_performances.venue` instead of staying null — e.g. the Melbourne
  show now shows "Melbourne Sports And Entertainment Centre" instead of just the raw
  location text.
  Kept the earlier degraded-row fallback for whatever `dylan_performances` still doesn't
  cover: 'unknown' entries with a non-'xx' date + non-blank location are grouped as a show
  flagged `confirmed: False` (rendered as an "Unconfirmed" pill in ScreenLibrary.tsx /
  PerformanceDetailPanel). After the GUEST/NET/SIDEMAN fix this fallback only fires for ~19
  shows — mostly category `FILM` (e.g. the 1986 Bristol Colston Hall "Hearts of Fire" concert
  scene filming) and a few TV-awards/White-House/studio-session dates with no clean mapping;
  deliberately left FILM unmapped since some FILM rows are non-performance B-roll (hotel
  rooms, a gas station), not shows — a blanket mapping would risk false positives.
  py_compile + full pytest suite pass (same one pre-existing unrelated failure as before,
  TestFolderLink::test_replace_existing). tsc --noEmit + npm run build pass.

TODO-147: Setup — HelpersStrip install hints for missing tools (ffmpeg, sox)
Priority: Low
Status: Done
Added: 2026-06-15
Closed: 2026-06-16
Description: When ffmpeg or sox show yellow in HelpersStrip (ScreenSetup), user had
no idea how to fix it. Added get_install_hints() to sox_utils.py with per-OS hints
(winget/brew/apt) for ffmpeg, sox, flac, shntool. /api/spectrogram/check now includes
*_install_hint fields per tool. HelpersStrip renders a monospace hint row below the
dot strip for each missing tool that has a hint.

TODO-139: tapematch reliability fixes (CC_TAPEMATCH_FIXES sequence)
Priority: Medium
Status: Done
Added: 2026-06-12
Closed: 2026-06-13
Description: Implement instructions/CC_TAPEMATCH_FIXES.md Tasks 2-7 (supersedes
instructions/TAPEMATCH_PLAN.md). Task order: 2) observations.db run versioning +
latest_pairs view, 3) OOM dtype/rate audit (1994-02-20 case study), 4) speed-offset
secondary via predicted lag (1989-06-04, 1990-01-12), 5) staircase short-window
recalibration (2001-10-30, 2001-10-07, 1996-07-21), 6) re-run queue generator,
7) error/no-verdict triage (6 error dates, 7 no-verdict dates). Validate every fix
against tools/tapematch/BASELINE.md (not TAPEMATCH_PLAN.md).
Note (2026-06-12): Task 1 (gen_analysis.py parser fix + re-baseline) done — see
BUG-164 in BUGS_DONE.md. BASELINE.md also flags that 1996-07-21 and 2001-10-07
need a fresh re-run before being used as Task 4/5 control/validation dates, since
their existing observations.db rows reflect a stale experimental run (see
BASELINE.md "Live example of the Task 2 problem").
Note (2026-06-12): Task 2 (run versioning + latest_pairs view) done. run_id +
run_at already covered the run-versioning requirement (no new columns); migration
normalized 1719 lb_a>lb_b rows and added idx_pairs_latest + latest_pairs view
(tools/tapematch/migrate_observations.py, idempotent). tapematch_session.py now
normalizes lb_a<lb_b on insert and creates the index/view in OBS_SCHEMA. Spot-check
on 1996-07-21 confirms latest_pairs surfaces the stale-experimental-run rows flagged
in BASELINE.md as-is (expected — that date still needs the fresh re-run before
Task 4/5 use). Logged BUG-165 (separate _lb_num_from_folder regex issue found during
the audit, left open for triage). Next: Task 3 (OOM dtype/rate audit, 1994-02-20).
Note (2026-06-12): Task 3 (OOM dtype/rate audit) done. Audit found the float64/96kHz-
stereo OOM hypothesis was already resolved by the 2026-06-05/06 sessions (BUG-144 +
Pass-4 OOM fix): ffmpeg-pipe decode keeps native-rate arrays out of Python, ingest
writes float32 mono memmaps and frees streams immediately, soxr resample_ratio stays
float32, and scipy.signal.correlate/numpy mean/std preserve float32 at every
correlation site (confirmed empirically). Removed the one remaining retained-reference
pattern: dead `match.pairwise_matrix()` (unused, held all sources in RAM). Added a
pre-run "est. peak RAM" log line to cli.py. Validation: 1994-02-20 (8 sources, the
case study with no prior run dir) now completes — 5 families, peak RSS 2.6 GB
(data/tapematch/runs/20260612_140009_1994-02-20). Re-ran 1993-04-16 (3-source
control) — family assignments/corr matrix/speed-ppm bit-identical to the 2026-06-07
run (data/tapematch/runs/20260612_143159_1993-04-16). Next: Task 4 (speed-offset
secondary via predicted lag, 1989-06-04 / 1990-01-12).
Note (2026-06-13): Task 4 (predicted-lag mode) done. Added `align.local_lag_centered`,
`secondary_match.high_ppm_threshold` (config.yaml), and threaded per-pair
`pair_ratios`/`lag_0`/`anchor0` from cli.py into `match.secondary_corr_pair`. Unit
tests pass (tests/test_predicted_lag.py, 3/3). Activates correctly on both target
dates (11/14 and 54/65 cross-pairs with plausible lag_0/ppm) and is regression-free
on 3 control dates including a high-ppm control. However miss counts unchanged
(1989-06-04: 8->8 vs target <=2; 1990-01-12: 9->9 vs target <=3) — for every missed
pair, windowed/hiss correlation is ~100x below threshold at every lag, not just the
zero-centered one, so search-range was never the limiting factor for these specific
pairs. Full writeup in tools/tapematch/BASELINE.md "Task 4 results". Code kept (correct,
tested, regression-free, useful for any future pair where drift-range *is* the issue).
Follow-up tracked as TODO-287 (low-band/time-warp fallback, Task 4 spec step 5). Next:
Task 5 (staircase short-window recalibration, 2001-10-30 / 2001-10-07 / 1996-07-21).
Note (2026-06-13): Task 5 (staircase short-window recalibration) done. Added
`align.union_staircase_sources` (union of both lag-curve passes' staircase
classifications — fixes a reference-ambiguity bug where the current ref source
could never be flagged staircase) and wired it into the existing 15s OR-fallback
in cli.py. Unit-tested (tests/test_staircase_union.py, 3/3). Calibration (step 3)
of a new 5s/2s short-window pass on 2001-10-30 found NO usable residual_corr gap —
same-source median 0.0118 vs different-source-same-show median 0.0153 (higher!),
distributions fully overlap. Per spec, the new 5s pass was therefore NOT wired in;
`config.yaml` carries the documented-but-disabled
staircase_window_sec/hop_sec/window_corr_threshold/coverage_threshold knobs
(thresholds null). The union-flag fix itself is regression-free on 3 control
dates (byte-identical CLUSTERS/LINEAGE/DIAGNOSTICS) and on 2001-10-30
(byte-identical output, same 6/6 lb_says_same misses, identical corr values —
the fix newly flags one pair (LB-10594/LB-08413) for the 15s fallback but that
fallback still has no usable signal there either). Target (<=3 misses) not met —
same root cause as Task 4 (signal content, not search mechanism). Full writeup in
tools/tapematch/BASELINE.md "Task 5 results". Piecewise alignment (spec step 4)
deferred — tracked as TODO-144. Next: Task 6 (re-run queue generator).
Note (2026-06-13): Task 6 (re-run queue generator) done. Added
tools/tapematch/build_rerun_queue.py — queries the Task 2 `latest_pairs` view
for dates with >=1 `lb_says_same=1 AND tapematch_verdict='different_family'`
pair, ordered by miss count desc, writes tools/tapematch/rerun_queue.txt
(232 dates currently; `--since TIMESTAMP|REF` will exclude already-revalidated
dates once the Task 4/5 fixes are committed; 0-miss dates never queued per
spec step 5). Added `run_batch()`/`--batch FILE` to tapematch_session.py —
resumable sequential re-run consuming the queue, appending `# done <ts>` to
completed lines, skipping blank/comment/done lines, exits 130 on
KeyboardInterrupt without marking the in-progress line. Unit-tested
(tests/test_build_rerun_queue.py + test_batch_queue.py, 8/8 pass; full
tapematch suite 27/27 pass). rerun_queue.txt gitignored (generated/mutable,
like observations.db). Next: Task 7 (error/no-verdict triage — 6 error dates,
7 no-verdict dates).
Note (2026-06-13): Task 7 (error/no-verdict triage) done — sequence complete.
Fixed two root-cause code bugs found across the 6 error dates: BUG-180
(ingest.list_tracks matched a directory named like a .flac file as a track —
1987-10-05) and BUG-181 (find_lb_folders included no-audio collection folders,
crashing ingest.concat_source for the whole date — 1989-08-26/09-01/09-03).
Also fixed BUG-182 (resolve_from_collection crashed with OSError when
/mnt/DYLAN2 was unreachable), found during validation. Added an explicit
insufficient_sources report path to run_date + matching gen_analysis.py
support, so <2-source dates (1989-09-01) get a clean report instead of
crashing/being skipped. Re-ran all 4 affected dates for real: 1987-10-05 (5
sources, 2 families), 1989-08-26 (2 sources, 2 families), 1989-09-01
(insufficient_sources, 1 source), 1989-09-03 (8 sources, 8 families) — all
complete cleanly. The remaining 2 error dates (1993-04-23, 2001-07-07) are
genuinely corrupted source FLAC files (truncated/0-byte) — reported to user,
not modified per spec. All 7 no-verdict dates resolved: 6 already had valid
verdicts post-Task-1 (no fix needed), 2026-06-05 confirmed as a test/
calibration artifact and marked with SKIP_REASON files (not deleted). 3 new
test files added (6 tests; full suite 33/33 pass). Full writeup in
tools/tapematch/BASELINE.md "Task 7 results".
Overall: TODO-139 (CC_TAPEMATCH_FIXES Tasks 2-7) is complete. Tasks 4/5's
numeric accuracy targets were not met (root cause is recording signal
content, not the alignment mechanism — documented in BASELINE.md); follow-ups
tracked separately as TODO-287 (low-band/time-warp fallback) and TODO-144
(piecewise alignment for staircase pairs).

TODO-145: Pipeline table — fix dead space before LB#/Apply/File columns
Priority: Low
Status: Done
Added: 2026-06-13
Closed: 2026-06-13
Description: On wide windows, the Pipeline folder queue table
(gui_next/src/renderer/src/screens/ScreenPipeline.tsx, colgroup around line
2179) left a large empty gap between the status column and the LB#/Apply/File
columns. The status column was the only `<col />` without a fixed width, so
it absorbed all leftover table width while its content (a short status badge
+ one-line reason) stayed left-aligned, stranding the LB# and action buttons
far to the right.
Fix: Capped the Status column at 240px and removed the fixed 380px width from
the folder-name column, making it the flexible column that absorbs leftover
table width instead.

TODO-143: gui_next — restore "Check for Updates" GitHub path for master snapshots
Priority: Medium
Status: Done
Added: 2026-06-13
Closed: 2026-06-13
Description: TODO-088 added a GitHub-based "Check for Updates" button to the
  PyQt GUI (_GitHubMasterThread: fetch latest release, download .db + manifest,
  verify SHA256, apply via /api/master/import), keeping "Install from File…" as
  an offline fallback. Only the file-picker fallback was ported to gui_next, so
  "Install master update" prompted for a local file with no GitHub path. Added
  GET /api/master/github_check (compares local vs. latest GitHub release
  master_version) and POST /api/master/github_install (text/event-stream:
  downloads latest master .db + manifest into data/imports/, verifies SHA256,
  applies via database.import_master_db(), mirrors /api/master/github_release's
  event shape) to backend/app.py. ScreenSetup.tsx's CuratorToggle gains a
  "Check for updates" button (handleCheckGithubMaster + runGithubInstall);
  existing button relabeled "Install from file…". i18n keys added to all 6
  locales.

TODO-141: Make Pipeline status group headers actually collapsible
Priority: Low
Status: Done
Added: 2026-06-12
Closed: 2026-06-12
Description: On the Pipeline screen, the status group header rows (NEEDS YOU,
READY, RUNNING, ON SHELF, DONE, etc.) already rendered a chevron icon and had
cursor:pointer styling via GroupRow (gui_next/src/renderer/src/components/table.tsx),
but ScreenPipeline.tsx never passed an `onToggle` handler or `expanded` state when
constructing these GroupRow items, so clicking the header did nothing.
Implementation: gui_next/src/renderer/src/screens/ScreenPipeline.tsx: added
  collapsedBuckets state (Set<Bucket>) and toggleBucket callback. flatList
  construction now skips pushing row VItems for a bucket whose header is
  collapsed (group header itself is still pushed). GroupRow now receives
  expanded={!collapsedBuckets.has(item.bucket)} and onToggle={() =>
  toggleBucket(item.bucket)}.

TODO-142: Pipeline batch filing — skip per-folder confirmation, auto-apply mount paths
Priority: Medium
Status: Done
Added: 2026-06-12
Closed: 2026-06-12
Description: When filing multiple "ready to file" folders (step 5), applyFile popped
  up a "File into Collection" confirmation dialog for every folder during a batch run.
Implementation: gui_next/src/renderer/src/screens/ScreenPipeline.tsx: applyFile gained
  a skipConfirm parameter that bypasses the confirm() dialog and applies the
  recommended mount path (overrideDest ?? row.steps.file.dest) directly. applyAllFileable
  and applySelectedFileable now call applyFile(row, undefined, undefined, undefined, true).
  The single-row "File" button (line 2287) is unchanged and still confirms.

TODO-140: Mounts screen — add drive stats to mount cards (TODO-282 follow-up)
Priority: Low
Status: Done
Added: 2026-06-12
Closed: 2026-06-12
Description: TODO-282 added free/total/used_pct mount stats only to the pipeline
Collect step's mount picker. Extend the same disk-usage display to the Mounts
settings screen's mount cards.
Implementation: backend/filer.py disk-usage calc extracted into
get_disk_usage_stats(root_path, online), reused by get_mounts_with_stats() and the
/api/collection/mounts endpoint (now returns free/total/used_pct per mount).
ScreenMounts.tsx CollectionMount gains free/total/used_pct; MountCard shows "free of
total" with the same colour-coded usage bar (warn ≥75%, bad ≥90%). New locale keys
mounts.freeOfTotal/mounts.usageTooltip added to all 6 locales.

TODO-284: Collection integrity monitor — hash-based change detection for collection folders
Formerly: TODO-111 (duplicate, opened 2026-06-09)
Priority: Medium
Status: Done
Added: 2026-06-09
Closed: 2026-06-12
Description: Build a hashing system that watches collection mount folders for file changes.
On initial scan, compute a fast hash for every file and store results in the DB. On
subsequent scans, detect: deleted/missing files, new files, and changed files. Surface
findings in the GUI. Should be runnable on-demand and optionally on a schedule.
Implementation: Reused the existing lbdir batch-verify machinery
(checksum_utils.verify_folder_lbdir) instead of a new fingerprint DB — per-file
ffp_status/md5_status/overall already distinguish bitrot/corruption (ffp fail) from
tag-only edits (md5 fail, ffp pass/na) from missing/moved files (overall missing).
Files with overall == 'extra' are ignored — this tracks integrity of known key files,
not folder tidiness. New backend/integrity_monitor.py orchestrates a per-folder scan
(background thread, progress polling, cancel), new collection_integrity_status/
collection_integrity_scans tables persist results and history, integrity_events gains
mount_id and new transition types (content_changed/tags_changed/files_missing/restored).
Optional hourly-checked scheduler (integrity_scan_interval_hours meta key). GUI:
ScreenMounts.tsx MountCard severity badges + per-mount scan button, plus a new
"4 · Integrity Monitor" section (scan controls/progress, findings table, change log
with acknowledge).

TODO-282: Pipeline — add free space and drive stats to mount cards
Formerly: TODO-110 (duplicate, opened 2026-06-09)
Priority: Medium
Status: Done
Added: 2026-06-09
Closed: 2026-06-12
Description: Display disk usage information on each mount card in the Pipeline screen. Show
free space remaining, total capacity, and used percentage for the drive backing each mount
point. Update reactively so the card reflects current state when the pipeline is running.
Implementation: backend/filer.py get_mounts_with_stats() now returns total (capacity) and
used_pct alongside free/span/online via shutil.disk_usage(). gui_next CollectDetail.tsx
MountPicker cards show "free of total" plus a colour-coded usage bar (warn >=75%, bad >=90%);
reactively re-resolved by the existing pipeline polling.

TODO-285: Backend uptime clock for debugging
Formerly: TODO-112 (duplicate, opened 2026-06-10)
Priority: Low
Status: Done
Added: 2026-06-10
Closed: 2026-06-12
Description: Added a small running clock showing how long the Flask backend process has
been up, for debugging purposes (e.g. confirming whether a restart actually happened
after a backend code change). Backend exposes process start time via a new
GET /api/system/uptime endpoint (uptime_seconds); /api/admin/status now shares the
same start-time reference. GUI displays it on the About screen's About tab, next to
version/build info, as a live HH:MM:SS clock.

TODO-286: Make app version numbering consistent
Formerly: TODO-113 (duplicate, opened 2026-06-10)
Priority: Low
Status: Done
Added: 2026-06-10
Closed: 2026-06-12
Description: The app version number appeared in multiple places (gui_next/package.json,
splash screen, About dialog, sidebar tagline, forum post footer, CLI banner, backend
VERSION file) and these didn't all match (1.0.3 - 1.4.0 across locations). Fix:
gui_next/package.json (1.4.0) is now the source of truth for the GUI; the root
VERSION file (used by backend.version.VERSION) is kept in sync and is the source
of truth for the Python backend/CLI/forum poster. Renderer build now defines
__APP_VERSION__ from package.json for SplashOverlay, AboutDialog, and the
AppShell sidebar tagline (locale "appShell.version" now interpolates {{version}}).
Removed duplicate hardcoded constants: backend/paths.py APP_VERSION (1.2.0),
cli.py _VERSION (1.0.3).

TODO-138: Pipeline — "Auto-rename" toggle for confident single-match renames
Priority: Medium
Status: Done
Added: 2026-06-12
Closed: 2026-06-12
Description: Added an "Auto-rename" toggle to the pipeline screen header, next
to "Auto-run on drop" (off by default). When a folder has verify, lookup, and
lbdir all passing ("ok") and the rename step has resolved a single confident
LB match with a proposed name (bucket "ready"), turning the toggle on applies
that rename automatically via the existing applyRename() path — marking step 4
(rename) green/"Renamed" and advancing the row toward the collect stage (step 5)
without requiring the user to click "Apply rename". When the toggle is off,
behavior is unchanged from before: proposed renames sit in the "ready" bucket
for manual review/Apply. Implemented as a new effect (autoRenamedRef tracks
which rows have already been auto-renamed to avoid re-triggering) in
ScreenPipeline.tsx. Added pipeline.autoRename / pipeline.autoRenameHint locale
strings to en.json; other locales not refreshed (DeepL key currently disabled).

TODO-137: Pipeline — swap step order so LBDIR runs before Rename
Priority: Medium
Status: Done
Added: 2026-06-11
Closed: 2026-06-12
Description: In the pipeline workflow (ScreenPipeline.tsx / backend/app.py
_pipeline_process_folder), step 3 (Rename proposal) used to run before step 4
(LBDIR retrieve + verify). Swapped the order so LBDIR reconcile/verify runs first and
Rename runs after — running Rename before LBDIR has reconciled the folder's contents
could lead to proposing/applying the wrong folder rename. Updated step numbering/labels
in both the backend (_pipeline_process_folder, pipeline_run steps default list) and
the GUI (PipelineRow.steps ordering, step-key iteration order, status derivation) to
match the new order: verify -> lookup -> lbdir -> rename -> collect. Also added an
optional lb_number_hint body param to /api/lbdir/check and /api/lbdir/reconcile (and
wired it from the pipeline's Lookup result) since LBDIR now runs before the folder is
renamed/filed and won't yet have "LB-NNNNN" in its name or my_collection row.

TODO-134: GUI dev launch — kill stale backend, start fresh on every `npm run dev`
Priority: High
Status: Done
Added: 2026-06-09
Closed: 2026-06-09
Description: Added killPortProcess() in gui_next/src/main/index.ts. After the existing killStalePid() call, it uses lsof (Linux/Mac) or netstat+taskkill (Windows) to find and SIGTERM any process on port 5174, then waits 400ms before spawning a fresh backend. Guarantees a clean slate even when the previous backend was started outside Electron or the PID file was missing.

TODO-283: Pipeline — handling for duplicate and linked LBs
Formerly: TODO-110 (duplicate, opened 2026-06-03)
Priority: Medium
Status: Done
Added: 2026-06-03
Closed: 2026-06-04
Description: Integrated lb_alias table into all affected workflows:
- Collection missing section: alias partners of owned LBs are suppressed via NOT EXISTS subqueries in get_missing_from_collection()
- Collection owned section: linked_lbs field added to each row; ↔ badge shown in detail panel
- Pipeline lookup step: aliases resolved before single/conflict check; alias_resolved_from stored for display
- Lookup tab: is_alias_lb/canonical_lb annotated on detail rows; ≡ LB-XXXXX badge shown in summary
- lbdir_retrieve: fallback cascade to canonical when alias has no lbdir attachment

TODO-089: Add acknowledgements section to About dialog
Priority: Low
Status: Done
Added: 2026-05-24
Closed: 2026-06-02
Description: Add an Acknowledgements section to the About dialog crediting key contributors
  and resources, including at minimum:
    • Losslessbob (the original archive/project that inspired this tool)
    • Robert Cook (contributor)
    • Rumrunners (community/resource)
  Include a scrollable or expandable area if the list grows long. Keep styling consistent
  with the existing About dialog layout.

---

TODO-105: Checksum lookup — flag matches against user's own collection
Priority: High
Status: Done
Added: 2026-05-27
Closed: 2026-06-02
Description: lookup_checksums() now cross-references resolved LB numbers against
  my_collection and annotates each summary/detail item with owned+lbdir_verified.
  GUI shows a banner (verified=green / unverified=amber) and replaces the +WL button
  with an ownership pill on owned rows. CLI prints [IN COLLECTION · LBDIR VERIFIED]
  or [IN COLLECTION] on the LB header line. No "upgrade" logic — lbdir verification
  is the completeness signal.

---

TODO-093: Archive.org uploader
Priority: Low
Status: Done
Added: 2026-05-24
Closed: 2026-05-30
Description: archive.org S3-like upload via backend/archive_org.py; SERVICE_IA keyring
  slot; 7 Flask routes (/api/archive_org/credentials, /test, /upload, /status, /stop, /uploads);
  archive_org_uploads DB table; ArchiveOrgSection in ScreenSharing — credentials form,
  upload form with progress bar + bytes counter, history table.

TODO-101: Add SQL query box to DB Editor for manual query execution
Priority: Medium
Status: Done
Added: 2026-05-25
Closed: 2026-05-29
Description: POST /api/dbedit/query; SqlQueryPanel in ScreenDbEditor (textarea, Run/Clear,
  results table, row count, error display, Ctrl+Enter shortcut); blocks DROP/TRUNCATE etc.

TODO-106: Audio fingerprint matching — identify user recordings by performance date
Priority: High
Status: Done
Added: 2026-05-27
Closed: 2026-05-29
Description: ScreenFingerprint (gui_next Assets group): date picker → collection_by_date
  → build LB fingerprints via existing /api/fingerprint/build → identify mystery folder
  via new /api/fingerprint/identify_folder → ranked results table → cleanup purge.
  New backend: GET /api/fingerprint/collection_by_date, POST /api/fingerprint/identify_folder,
  GET /api/fingerprint/identify_folder/status, POST /api/fingerprint/identify_folder/stop.
  All strings wrapped with t() for i18n.

---

TODO-079: i18n — wrap table column headers with tr() across all tabs
Priority: Medium
Status: Cancelled
Added: 2026-05-21
Closed: 2026-05-29
Description: Table column headers set via QTableWidget.setHorizontalHeaderLabels(),
  QHeaderView, or QTreeWidget column titles are not wrapped in self.tr() calls,
  so they are excluded from translation and remain in English in all locales.
  Audit every tab (Collection, DB Editor, Map, Scraper, Setup, Rename, Attachments,
  Fingerprint) and wrap all header strings with tr(), then regenerate .ts/.qm files.

---

TODO-070: i18n integration testing — all 5 languages end-to-end
Priority: Medium
Status: Cancelled
Added: 2026-05-19
Closed: 2026-05-29
Description: For each of the 5 languages: set ui_language in meta, restart app,
  verify tab titles, button labels, column headers, placeholder text, and QMessageBox
  dialogs are translated. Verify LB numbers and checksums are not garbled. Verify
  English still works as default. Run py_compile on all gui files.
  Prerequisite: TODO-069. See instructions/CC_I18N.md TODO-070 section for checklist.

---

TODO-133: gui_next — react-i18next full UI translation (all screens)
Priority: High
Status: Done
Added: 2026-05-29
Closed: 2026-05-29
Description: Add react-i18next to gui_next. Install i18next + react-i18next, create
  i18n.ts initialiser, create en/de/fr/es/it/nl locale JSON files ported from Qt .ts
  sources, add language field to store, wire changeLanguage in App.tsx, add language
  selector to ScreenSetup Preferences card, wrap all hardcoded UI strings with t()
  in AppShell + all 10 translatable screen files, add TypeScript key-safety declaration.

TODO-116: gui_next — identify and wire ScreenPipeline remaining 5% stub
Priority: Low
Status: Done
Added: 2026-05-28
Closed: 2026-05-29
Description: The unidentified stub was the "Bulk actions" button in the ScreenPipeline header
  (line ~431). Implemented an inline popover menu with: Select all visible, Clear selection
  (conditional on selection), and Clear queue (destructive). Follows the same outside-click
  dismiss pattern as ScreenBootlegs and ScreenSearch.

---

TODO-104: Data package restore — import user data and scraped assets from zip
Priority: Medium
Status: Done
Added: 2026-05-27
Closed: 2026-05-29
Description: Restore flow accepting a zip archive produced by the export routes (TODO-279/103).
  Implemented:
    • POST /api/package/restore (backend/app.py) — detects type from manifest.json or file names;
      dry_run mode returns conflicts without writing; user_data restores db/settings/gui_state;
      scrape_data restores data/site/; validates zip and rejects bad archives.
    • PyQt6 (gui/setup_tab.py) — _PackageRestoreThread, "Restore from Zip…" button in Data Packages
      group; dry-run pass then confirm dialog listing overwrites; final restore with status label.
    • Electron (gui_next ScreenSetup.tsx) — handleRestorePackage; dry-run → ConfirmDialog showing
      conflicts; "Restore from zip…" card added to Data Packages SetupCard.

TODO-103: Data package — scraped attachments and pages
Priority: Medium
Status: Done
Added: 2026-05-27
Closed: 2026-05-29
Description: Bundle all scraped data (data/site/ HTML pages and attachment files) into a
  distributable zip archive with a JSON manifest (file count, total bytes, timestamp).
  Implemented via POST /api/package/scrape_data, GUI button in Setup tab "Data Packages"
  group, and CLI: package scrape-data [--out PATH].

---

TODO-279: Data package — user data export
Formerly: TODO-102 (duplicate, opened 2026-05-27)
Priority: Medium
Status: Done
Added: 2026-05-27
Closed: 2026-05-29
Description: Bundle user-generated data (losslessbob.db, settings.ini, gui_state.json)
  into a portable dated zip with a JSON manifest (per-file size + SHA-256).
  Implemented via POST /api/package/user_data, GUI button in Setup tab "Data Packages"
  group, and CLI: package user-data [--out PATH].

---

TODO-132: Guarantee ≥2 TCP trackers on every torrent
Priority: High
Status: Done
Added: 2026-05-29
Closed: 2026-05-29
Description: Regardless of which tracker list is selected, always ensure at least
  2 http/https (TCP) trackers are present before writing the torrent. If the
  fetched list has fewer than 2, inject from _FALLBACK_TCP_TRACKERS.

---

TODO-130: ScreenCollection — multi-select torrent creation / qBittorrent queue
Priority: Medium
Status: Done
Added: 2026-05-28
Closed: 2026-05-29
Description: Multi-select via checkedIds already existed. Added N/M live progress bar for
  batch torrent creation (handleBatchCreateTorrent) and qBt add (handleBatchAddToQbt).
  Operations run sequentially on the frontend; progress bar shows "Creating torrents: N/M…"
  or "Sending to qBittorrent: N/M…". qBt config already present in ScreenSetup.

TODO-129: Audio format + bitrate detection — surface FLAC/WAV/SHN and 16/44.1 vs 24/96
Priority: Medium
Status: Done
Added: 2026-05-28
Closed: 2026-05-29
Description: Added GET /api/collection/<lb>/audioinfo backend route — probes up to 5 audio
  files with soundfile (FLAC/WAV), falls back to ffprobe subprocess for SHN/APE/others;
  caches by disk_path + mtime fingerprint. DetailPanel fetches on row open and shows a real
  "FLAC · 16/44.1" pill (or mixed/offline/absent). Removed the hardcoded placeholder pill.

TODO-128: gui_next ScreenCollection — cross-tab nav + replace coming-soon stubs
Priority: Low
Status: Done
Added: 2026-05-28
Closed: 2026-05-29
Description: Wired the three stub buttons in the DetailPanel: Attachments → navigate('/attachments'),
  Spectrograms → handleCtxSpectrograms (calls /api/spectrogram/generate then navigates to /spectrograms),
  On map → navigate('/map'). Added onSpectrograms and onNavigate props to DetailPanelProps.

TODO-127: gui_next ScreenCollection — real Size/codec data or drop placeholder pills
Priority: Low
Status: Done
Added: 2026-05-28
Closed: 2026-05-29
Description: Removed the hardcoded "FLAC · 16/44" pill from the detail panel pill row.
  Real audio format pill is now populated by TODO-129. Size row still shows '—' (no size data).

TODO-126: gui_next ScreenCollection — column header sorting
Priority: Low
Status: Done
Added: 2026-05-28
Closed: 2026-05-29
Description: Added sortCol/sortDir state and handleSort callback. All main-table headers
  (LB#, Status, Date, Location, Folder, Disk path, Confirmed, FP) are now clickable with ▲▼⇅
  indicators. sortedFilteredRows drives the virtualizer. Wishlist table headers also sortable.
  TH component updated to accept onClick + sorted props.

TODO-125: gui_next ScreenCollection — bulk Update Location + standard-name/NFT cross-check
Priority: Medium
Status: Done
Added: 2026-05-28
Closed: 2026-05-29
Description: handleUpdateLocation now supports both single and multi-row. Single: picks dir,
  validates folder name against /api/folder_naming/standard/<lb>, toasts mismatch (non-blocking),
  then PATCHes. Multi: picks parent dir, calls /api/pipeline/scan-dir to find matching LB-XXXXX
  subfolders, validates each, PATCHes all matches; shows N updated / N not-found toast.
  Reuses torrentProgress bar for progress feedback.

TODO-122: gui_next ScreenCollection — Wishlist columns/edit + Duplicates grouped tree
Priority: Medium
Status: Done
Added: 2026-05-28
Closed: 2026-05-29
Description: Wishlist filter now shows dedicated table with LB#, Date, Location, Description,
  Rating, Added, Notes, Priority columns. Notes and Priority support click-to-edit inline (input
  + select, saved via PATCH /api/wishlist/<lb>). CollectionRow extended with wishlistPriority,
  wishlistNotes, wishlistAddedAt. Added update_wishlist() to db.py and PATCH /api/wishlist/<lb>
  to app.py. Duplicates filter now shows a grouped tree (GroupRow) organised by date·location,
  with per-variant owned rows showing rating, description, "Open on LosslessBob" (→ /lookup),
  "Open folder", and "Remove from collection" (with confirm dialog).

TODO-124: gui_next ScreenCollection — non-recursive Scan Directory + owned-aware preview
Priority: Medium
Status: Done
Added: 2026-05-28
Closed: 2026-05-29
Description: Added /api/pipeline/scan-dir backend route (depth-1 and recursive variants) that
  matches LB-named folders. Added ScanPreviewModal component to gui_next with LB# / Folder /
  Path / Already Owned columns, per-row Add buttons, and "Add all (N)" bulk action. Scan
  directory and Scan tree… buttons now call distinct handlers (non-recursive vs recursive)
  and both open ScanPreviewModal instead of the old AddFolderModal.

TODO-123: gui_next ScreenCollection — Notes column + notes field in Add dialog
Priority: Medium
Status: Done
Added: 2026-05-28
Closed: 2026-05-29
Description: Added Notes column to owned-collection table (reads c.notes via GET /api/collection).
  AddFolderModal now shows editable Folder Name (pre-filled from path) and Notes inputs per entry;
  both are included in POST /api/collection body.

TODO-121: gui_next ScreenCollection — global Forum & Torrent History views
Priority: High
Status: Done
Added: 2026-05-28
Closed: 2026-05-29
Description: Old tab had standalone "Forum History" and "Torrent History" sub-tabs; new screen
  was read-only pills.
  Implemented:
    • GlobalForumPanel component (filter='forum_global' chip): lists all GET /api/forum_posts
      records with Open in Browser, Remove Record (DELETE + confirm), Go to LB actions.
    • GlobalTorrentPanel component (filter='torrent_global' chip): lists all GET /api/torrents
      records with Add qBt and Go to LB actions.
    • DetailPanel forum tab now fetches GET /api/entry/<lb>/forum_posts on open and shows
      per-post Open in Browser + Remove Record buttons (confirm dialog), replacing read-only pills.

TODO-120: gui_next ScreenCollection — per-torrent-record management in detail panel
Priority: High
Status: Done
Added: 2026-05-28
Closed: 2026-05-28
Description: DetailPanel now fetches GET /api/torrent/<lb> on open; each torrent record
  shows source-folder-exists/torrent-file-exists status dots and per-record action buttons:
  Add/Remove qBt, Regen, Relocate Source, Delete .torrent file (with confirm dialog).
  Forum tab remains display-only.

---

TODO-119: gui_next ScreenCollection — Personal Info (rating, tags, listen count)
Priority: High
Status: Done
Added: 2026-05-28
Closed: 2026-05-28
Description: DetailPanel now fetches personal meta on open and shows "My Rating" (personal_rating)
  and "Listens" (listen_count + last_listened) in the meta grid. "Log Listen" button POSTs to
  /api/collection/<lb>/listen and refreshes the panel. "Edit Personal Info" button opens
  PersonalInfoModal from the detail panel. Saving via the modal bumps personalSaveVer to
  re-fetch meta without a full collection reload.

TODO-117: gui_next ScreenCollection — restore Missing (un-owned LB) view + CSV export
Priority: High
Status: Done
Added: 2026-05-28
Closed: 2026-05-28
Description: Added "Not in collection" chip backed by GET /api/collection/missing. Renders a
  separate table (LB# / LB Status / Date / Location / Rating / Description), Export CSV button,
  and double-click → Lookup navigation. Also added onDoubleClick prop to TR component.

---

TODO-118: gui_next ScreenCollection — row context menu actions
Priority: High
Status: Done
Added: 2026-05-28
Closed: 2026-05-28
Description: Added right-click ContextMenu on every collection row with 7 actions:
  Open Folder, View LB Entry (→ Lookup), Scrape Entry, Fingerprint Folder, Play in VLC,
  Generate Spectrograms, Edit Personal Info (inline modal with rating 1-5 + tags).
  Also added PersonalInfoModal component (rating 1-5 + tags, GET/POST /api/collection/<lb>/meta).
  Added backend POST /api/open/vlc endpoint (wraps gui.platform_utils.open_in_vlc).
  Added onContextMenu prop to TR table component.

---

TODO-115: gui_next — wire ScreenCollection remaining 10%
Priority: Low
Status: Done
Added: 2026-05-28
Closed: 2026-05-28
Description: All three items complete:
  • Wishlist add/remove actions — wired to POST /api/wishlist / DELETE /api/wishlist/<lb>.
  • Batch-remove progress bar — inline progress bar renders during sequential DELETEs.
  • "My Collection" nav count badge — AppShell fetches GET /api/home/stats on mount and
    shows collection_count beside the "My Collection" nav item.

---

TODO-094: Rework UI per Claude design prototype
Priority: Medium
Status: Done
Added: 2026-05-24
Closed: 2026-05-28
Description: All 6 sprints of PLAN_GUI_WIRING.md complete. ScreenSetup, ScreenCollection,
  ScreenSearch, ScreenHome, ScreenBootlegs, and ScreenThemes fully wired to backend.
  New layout, colour scheme, and component structure implemented in gui_next (Electron/React).

---

TODO-114: gui_next — port ScreenLBDIR from source JSX
Priority: Medium
Status: Done
Added: 2026-05-28
Closed: 2026-05-28
Description: Port instructions/gui_redesign/_source/screen-lbdir.jsx to gui_next/src/renderer/src/screens/ScreenLBDIR.tsx. Four sub-tabs: Check (per-file MD5/shntool table), Retrieve (copy lbdir from attachments cache), Reconcile (propose renames for moved files), Extras (list + delete files not in lbdir). Highest complexity of the 7 stub screens — do last.

---

TODO-113: gui_next — port ScreenLookup from source JSX
Priority: High
Status: Done
Added: 2026-05-28
Closed: 2026-05-28
Description: Port instructions/gui_redesign/_source/screen-lookup.jsx to gui_next/src/renderer/src/screens/ScreenLookup.tsx. Sources rail (clipboard/listbox/files/folders), 5-state status counters (matched/incomplete/not-found/duplicate/xref), per-LB summary table, per-checksum detail table, footer link to Rename. Core feature of the app.

TODO-112: gui_next — port ScreenRename from source JSX
Priority: Medium
Status: Done
Added: 2026-05-28
Closed: 2026-05-28
Description: Port instructions/gui_redesign/_source/screen-rename.jsx to gui_next/src/renderer/src/screens/ScreenRename.tsx. Five row states (has_lb, needs_rename, wrong_lb, multiple_ids, no_match) with filter chips, bulk action bar with checkboxes, expandable disambiguation rows for multi-LB conflicts. Depends on Lookup results being populated first.

---

TODO-111: gui_next — port ScreenSpectrograms from source JSX
Priority: Medium
Status: Done
Added: 2026-05-28
Closed: 2026-05-28
Description: Port instructions/gui_redesign/_source/screen-spectrograms.jsx to gui_next/src/renderer/src/screens/ScreenSpectrograms.tsx. Folder rail with batch progress, track rail with PNG inventory, spectrogram viewer using existing .lbb-spec-canvas CSS class, thumbnail strip, render options (width/height/dB floor/window). SoX/ffmpeg batch generate.

---

TODO-110: gui_next — port ScreenVerify from source JSX
Priority: Medium
Status: Done
Added: 2026-05-28
Closed: 2026-05-28
Description: Port instructions/gui_redesign/_source/screen-verify.jsx to gui_next/src/renderer/src/screens/ScreenVerify.tsx. Folder queue rail, 7-stat summary cards (total/pass/mismatch/missing/extra/FFP/MD5), full MD5+FFP+ST5 detail table, shntool-missing error state, per-file inspector panel. Verifies user-generated checksums (distinct from LBDIR which verifies the official archive sidecar).

---

TODO-109: gui_next — port ScreenAttachments from source JSX
Priority: Medium
Status: Done
Added: 2026-05-28
Closed: 2026-05-28
Description: Ported screen-attachments.jsx to ScreenAttachments.tsx. Three-column layout: LB rail with current/stale/missing status dots and search/filter chips; file list for selected LB; viewer pane that dispatches on kind (text → pre, html → rendered table, image → canvas placeholder, binary → no-preview + open-externally). Wired into App.tsx replacing PlaceholderScreen.

---

TODO-107: Master publish — real upload progress via GitHub REST API
Priority: Low
Status: Done
Added: 2026-05-27
Closed: 2026-05-28
Description: Replaced gh CLI subprocess in /api/master/github_release with direct GitHub REST API calls. Token obtained via `gh auth token` subprocess. Route now streams SSE events: progress (label + pct), done, error. .db and manifest uploaded in 1 MB generator chunks so pct is byte-accurate. GUI _GithubReleaseThread consumes the SSE stream and emits progress(str, int) signal; progress bar switches from indeterminate to determinate during upload.

TODO-108: gui_next — port ScreenMap from source JSX
Priority: Low
Status: Done
Added: 2026-05-28
Closed: 2026-05-28
Description: Port instructions/gui_redesign/_source/screen-map.jsx to gui_next/src/renderer/src/screens/ScreenMap.tsx. Filter rail (year range with decade chips, ownership toggle, LB status radio), static map preview using existing .lbb-map-canvas CSS class with absolute-positioned pin buttons, selected-venue side panel. Live interactive map opens in browser at localhost:5174/map — this screen is the filter/launcher.

---

TODO-091: Bundle Windows shntool binary from tools/ into the project distribution
Priority: Medium
Status: Done
Added: 2026-05-24
Closed: 2026-05-26
Description: tools/shntool.exe was already tracked in git. Added to losslessbob.spec
  datas so PyInstaller bundles it at _internal/tools/shntool.exe. Updated
  _find_shntool() in checksum_utils.py to check the frozen (_MEIPASS) path first,
  then the dev-tree tools/ path, before falling back to WSL/PATH.

---

TODO-097: Add purge option for geocoding data
Priority: Medium
Status: Done
Added: 2026-05-24
Closed: 2026-05-26
Description: Provide a way to purge cached geocoding data from the database.
Fix: Added POST /api/geocode/purge (curator-only) with scope="failed" (removes
  source='failed'/lat IS NULL rows) and scope="all" (clears entire table). Map tab
  Geocoding panel (curator-only) now has "Purge Failed/Null" and "Purge All…" buttons
  with confirmation dialogs. Status label shows deleted count and prompts re-run.

TODO-082: Restructure — move Verify and lbdir into a "Checksums" compound tab
Priority: Medium
Status: Cancelled
Added: 2026-05-21
Closed: 2026-05-26
Description: Cancelled — tab restructure not desired.

---

TODO-088: Master update — pull lb_master from GitHub repo instead of local file
Priority: High
Status: Done
Added: 2026-05-23
Closed: 2026-05-26
Description: Added _GitHubMasterThread that fetches the latest release from
  https://api.github.com/repos/kuddukan42/losslessbob/releases/latest, streams
  the .db asset with progress, verifies SHA256, saves manifest sidecar to
  data/imports/, and applies via /api/master/import. New "Check for Updates"
  button in Setup → Master Data. "Install from File…" kept as offline fallback.

---

TODO-099: Add lb_number column to location_overrides table
Priority: Low
Status: Done
Added: 2026-05-24
Closed: 2026-05-26
Description: Added lb_number TEXT column to location_geocoded (the "location_overrides"
  table). Migration added to init_db(). place_manual() now accepts lb_number param.
  GET /api/geocode/locations JOINs entries to return lb_numbers (all LBs using each
  location string). GUI Location Overrides table now shows LB# column.

---

TODO-095: Detect webpage exists but no checksum in DB
Priority: Medium
Status: Done
Added: 2026-05-24
Closed: 2026-05-26
Description: Added "Public / no checksums" filter to the Search tab status combo.
  Filters to lb_status='public' AND public_no_checksums=1 — entries with a known
  webpage but zero checksum records. All search_entries() and get_entries_by_lb_list()
  queries now return public_no_checksums in every result row.

TODO-090: Create lb_problems master data table for flagging problematic LB entries
Priority: Medium
Status: Done
Added: 2026-05-24
Closed: 2026-05-26
Description: New MASTER table lb_problems (id, lb_number FK→lb_master, notes, added).
  CREATE TABLE IF NOT EXISTS with index; added to MASTER_TABLES. 4 DB functions:
  get_lb_problems, add_lb_problem, update_lb_problem, delete_lb_problem, get_lb_problem_count.
  CRUD API: GET/POST /api/lb_problems + PUT/DELETE /api/lb_problems/<id> (curator-only writes).
  Management via DB Editor (automatic). GUI indicator deferred.

TODO-278: Add Dylan performance table to lb_master data
Formerly: TODO-086 (duplicate, opened 2026-05-23)
Priority: Medium
Status: Done
Added: 2026-05-23
Closed: 2026-05-26
Description: dylan_performances table already existed (ODS import). Promoted from unclassified
  to MASTER_TABLES so it ships with master data exports. MASTER_SCHEMA_VERSION bumped 2→3.
  Added GET /api/performances with ?lb= (auto-resolves entry date_str → ISO via
  geocoder._entry_date_to_iso), ?date=, ?category= filters and pagination.

TODO-100: Fix "scrape missing" to only pull missing-status entries, not private LB pages
Priority: Medium
Status: Done
Added: 2026-05-25
Closed: 2026-05-26
Description: The "scrape missing entries" button was queuing private LBs in addition to
  missing-status entries. Fixed by adding a LEFT JOIN to lb_master in the /api/scrape/start
  route and excluding rows where lb_status = 'private'. Private LBs are now handled solely
  by /api/scrape/private_rescrape ("Re-scrape Private LBs" button).

TODO-102: Add lb_missing table for permanently confirmed non-existent LB entries
Priority: Medium
Status: Done
Added: 2026-05-25
Closed: 2026-05-26
Description: lb_missing table (INTEGER PK, confirmed_date, notes) added to schema as a
  MASTER_TABLE. Seeded with 36 confirmed-not-existing LB numbers on init_db(). scrape_entry()
  returns {skipped, reason='nonexistent'} for any entry in lb_missing. reconcile_lb_status and
  batch_reconcile_lb_status set lb_status='nonexistent' (new 4th valid status). CRUD via
  is_lb_missing / add_lb_missing / remove_lb_missing / get_lb_missing_list. API:
  GET/POST /api/lb_missing, DELETE /api/lb_missing/<lb>. DB editor exposes the table.
  8 regression tests added to TestLbMissing.

TODO-098: Add public-but-no-checksums status marker column to lb_master
Priority: Medium
Status: Done
Added: 2026-05-24
Closed: 2026-05-26
Description: public_no_checksums INTEGER NOT NULL DEFAULT 0 added to lb_master via table
  recreation migration (also adds 'nonexistent' to CHECK constraint). Partial index
  idx_lb_master_public_no_chk. Flag is set to 1 when lb_status='public' AND has_checksums=0
  in all reconcile paths (reconcile_lb_status, batch_reconcile_lb_status, migrate_lb_master).
  get_lb_master_stats returns public_no_checksums count. GUI visual marker deferred.
  6 regression tests added to TestPublicNoChecksums_Flag.

TODO-087: Rework geocoding to use Dylan performances table for lb_master locations
Priority: Medium
Status: Done
Added: 2026-05-23
Closed: 2026-05-24
Description: Augmented geocoding to check dylan_performances first (via date match) and
  build a structured "venue, city, state, country" query for Nominatim. Falls back to the
  raw entries.location text when no performance record exists. Results stored with
  source='performances' for provenance. Date conversion (M/D/YY → YYYY-MM-DD) handled
  by _entry_date_to_iso(). Public accessor get_performance_by_date() added to db.py.

---

TODO-092: Fingerprinting queue with progress visibility
Priority: Medium
Status: Done
Added: 2026-05-24
Closed: 2026-05-24
Description: Implement a fingerprinting queue so users can see what is currently being
  fingerprinted and how many files remain. Step A completed (Step B — persistent
  fp_task_queue table — deferred as a separate follow-up TODO if needed).
  Implemented: queue_preview in build_fingerprint_db() state, GET /api/fingerprint/build/queue
  endpoint, bold "X of Y" count label, and "Up next" QListWidget in the Fingerprint DB tab.

---

TODO-096: Play selected My Collection entry in VLC
Priority: Low
Status: Done
Added: 2026-05-24
Closed: 2026-05-24
Description: Add a "Play in VLC" right-click option on My Collection rows so the user can
  immediately listen to a recording without opening a file manager.
  - VLC is detected via PATH (Linux/macOS/Windows) and common Windows/macOS install paths.
  - Multiple selected rows pass all their folder paths to one VLC instance.
  - Shows a warning dialog if VLC is not installed rather than failing silently.

---

TODO-086: Rework external tool dependency hints for Windows
Priority: High
Status: Done
Added: 2026-05-22
Closed: 2026-05-23
Description: The Database tab currently shows Linux apt-get install commands when SoX,
  ffmpeg, or shntool are not found. Rework the dependency-check UI to detect the OS and
  show platform-appropriate install guidance.
Resolution: Added _sox_tool_hint() helper in setup_tab.py; winget commands for Windows,
  brew for macOS, apt for Linux. shntool on Windows directs to WSL/choco.
  Status labels now use RichText + setOpenExternalLinks for clickable download links.
  sox_utils.py error messages updated to use platform dict lookups.

TODO-066: Web GUI — docs update after web UI ships
Priority: Low
Status: Cancelled
Added: 2026-05-19
Closed: 2026-05-22
Description: Web GUI feature deferred indefinitely.

TODO-063: Web GUI — status bar data in nav
Priority: Low
Status: Cancelled
Added: 2026-05-19
Closed: 2026-05-22
Description: Web GUI feature deferred indefinitely.

TODO-062: Web GUI — frontend/index.html landing redirect
Priority: Low
Status: Cancelled
Added: 2026-05-19
Closed: 2026-05-22
Description: Web GUI feature deferred indefinitely.

TODO-061: Web GUI — add nav links to admin.html and map.html
Priority: Low
Status: Cancelled
Added: 2026-05-19
Closed: 2026-05-22
Description: Web GUI feature deferred indefinitely.

TODO-060: Web GUI — frontend/bootlegs.html Bootleg catalog browser
Priority: Low
Status: Cancelled
Added: 2026-05-19
Closed: 2026-05-22
Description: Web GUI feature deferred indefinitely.

TODO-059: Web GUI — frontend/lb_master.html LB Master viewer
Priority: Medium
Status: Cancelled
Added: 2026-05-19
Closed: 2026-05-22
Description: Web GUI feature deferred indefinitely.

TODO-058: Web GUI — frontend/entry.html Entry detail page
Priority: High
Status: Cancelled
Added: 2026-05-19
Closed: 2026-05-22
Description: Web GUI feature deferred indefinitely.

TODO-057: Web GUI — Collection tab write operations
Priority: Medium
Status: Cancelled
Added: 2026-05-19
Closed: 2026-05-22
Description: Web GUI feature deferred indefinitely.

TODO-056: Web GUI — frontend/collection.html Collection tab (read)
Priority: High
Status: Cancelled
Added: 2026-05-19
Closed: 2026-05-22
Description: Web GUI feature deferred indefinitely.

TODO-055: Web GUI — frontend/lookup.html Lookup tab
Priority: High
Status: Cancelled
Added: 2026-05-19
Closed: 2026-05-22
Description: Web GUI feature deferred indefinitely.

TODO-054: Web GUI — Search tab owned column async load
Priority: Medium
Status: Cancelled
Added: 2026-05-19
Closed: 2026-05-22
Description: Web GUI feature deferred indefinitely.

TODO-053: Web GUI — frontend/search.html Search tab
Priority: High
Status: Cancelled
Added: 2026-05-19
Closed: 2026-05-22
Description: Web GUI feature deferred indefinitely.

TODO-052: Web GUI — frontend/utils.js shared JS utilities
Priority: High
Status: Cancelled
Added: 2026-05-19
Closed: 2026-05-22
Description: Web GUI feature deferred indefinitely.

TODO-051: Web GUI — frontend/base.css shared dark theme
Priority: High
Status: Cancelled
Added: 2026-05-19
Closed: 2026-05-22
Description: Web GUI feature deferred indefinitely.

TODO-050: Web GUI — Flask routes for frontend static files
Priority: High
Status: Cancelled
Added: 2026-05-19
Closed: 2026-05-22
Description: Web GUI feature deferred indefinitely.

---

TODO-078: CLI daemon — Windows support for start_new_session
Priority: Low
Status: Done
Added: 2026-05-21
Closed: 2026-05-22
Description: _daemon_start() uses start_new_session=True which is a POSIX concept.
  On Windows the equivalent is DETACHED_PROCESS + CREATE_NEW_PROCESS_GROUP via
  subprocess creationflags. Add a platform check so daemon start works correctly
  on Windows.

TODO-084: Export HTML — decade/year filter dropdowns do not populate
Priority: Medium
Status: Done
Added: 2026-05-21
Closed: 2026-05-22
Description: Decade/year dropdowns in exported collection HTML were always empty because
  year was derived solely from entries.date_str, which is NULL for any collection row
  whose lb_number has no matching entries row.
Fix: In collection_export_html() (app.py), after failing to parse a 4-digit year from
  date_str, fall back to a regex search on folder_name for a 19xx/20xx year. This ensures
  rows where the LEFT JOIN misses still contribute a year to the JS DATA array so that
  filter(Boolean) retains them and both dropdowns populate.

---

TODO-081: Cross-tab folder sync — preload all first-4 tabs from Lookup folder selection
Priority: Medium
Status: Done
Added: 2026-05-21
Closed: 2026-05-22
Description: lbdir tab had no connection to Lookup folder list.
Fix: Added add_folders_from_lookup() to lbdir_tab.py (guard: only when list is empty).
  Wired in main_window.py _on_tab_changed alongside the existing Verify guard.

TODO-080: Rename tab — embed all LB alias numbers in folder name when aliases are present
Priority: Medium
Status: Done
Added: 2026-05-21
Closed: 2026-05-22
Description: After alias collapse resolves a multi-candidate folder to a canonical LB,
  fetch all known aliases for that canonical and include them in the proposed folder name.
Fix: Added get_aliases_for_canonical() to backend/db.py. In rename_tab.py
  populate_from_lookup and _on_save_alias, after alias collapse fetches aliases via
  GET /api/lb_alias?canonical_lb=<lb> and builds combined suffix LB-canonical-LB-alias1...
  Display column shows "LB-12345 + LB-67890". Named convention documented in PROJECT.md.

TODO-077: Interactive REPL shell for CLI
Priority: Medium
Status: Done
Added: 2026-05-21
Closed: 2026-05-21
Description: Refactor cli.py so running it with no arguments opens a persistent
  interactive shell (lb> prompt) with Flask started once in the background.
  Commands, tab-completion, readline history (~/.losslessbob_history), and
  per-command help (help <command>) all work inside the shell.
  One-shot mode unchanged for backward compatibility.

---

TODO-076: DB write function test battery
Priority: Medium
Status: Done
Added: 2026-05-21
Closed: 2026-05-21
Description: Write a comprehensive pytest battery for all database write functions in
  backend/db.py. Cover happy-path, idempotency, constraint violations (UNIQUE, CHECK,
  NOT NULL, PK, FK), rollback on error, and thread-safety. 115 tests in 17 classes
  across tests/test_db_writes.py.

---

TODO-075: FEAT-07 — Portable Export Formats (HTML + M3U)
Priority: Low
Status: Done
Added: 2026-05-20
Closed: 2026-05-20
Description: Export My Collection as a self-contained HTML table (collection.html) or as an
  M3U playlist (collection.m3u). Backend: GET /api/collection/export/html and
  GET /api/collection/export/m3u in backend/app.py. GUI: "Export HTML…" and "Export M3U…"
  buttons in My Collection panel of gui/collection_tab.py.

---

TODO-074: Map tab rework — browser-only, consolidate geocoding
Priority: Medium
Status: Done
Added: 2026-05-20
Closed: 2026-05-20
Description: Removed QWebEngineView from Map tab; map now opens in system browser.
  Moved geocoding controls (Run Geocoder, location overrides table) from Setup tab
  and DB Editor tab to Map tab. Map Filters group lets user pre-filter the browser URL.
  Freed space on Setup and DB Editor tabs.

---

TODO-073: FEAT-01 — CLI / Headless Mode
Priority: Low
Status: Done
Added: 2026-05-20
Closed: 2026-05-20
Description: Create cli.py in project root providing headless CLI for LosslessBob.
  Commands: lookup, search, stats, import, serve. Cross-platform: port-poll instead of
  time.sleep(), Waitress on Windows, forward-slash M3U paths. On Linux/macOS optionally
  chmod +x; on Windows invoke as python cli.py.

---

TODO-072: Audio filename reconcile on Lookup and Rename tabs
Priority: Medium
Status: Done
Added: 2026-05-20
Closed: 2026-05-20
Description: After a lookup, offer "Reconcile Audio Files" button that renames audio files
  on disk to match canonical filenames in the checksum DB. Available on Lookup tab (auto-enabled
  when mismatches are found) and Rename tab (scans checksum files in checked folders).
  Backend: POST /api/checksums/reconcile_audio + apply_reconcile_audio. GUI: AudioReconcileDialog
  in gui/widgets/reconcile_dialog.py. db_filename field added to lookup detail dicts.

---

TODO-071: FEAT-02 — Fuzzy Filename Matching Fallback
Priority: Low
Status: Cancelled
Added: 2026-05-20
Closed: 2026-05-20
Description: Fuzzy filename matching for NOT FOUND checksums using rapidfuzz.
  Cancelled — not useful. Lookup matches on checksum only; if the checksum doesn't
  match, a similar filename doesn't confirm anything about the recording content.

---

TODO-069: Generate, translate, and compile .ts/.qm files for 5 languages
Priority: Medium
Status: Done
Closed: 2026-05-20
Added: 2026-05-19
Description: Run pylupdate6 against all gui/*.py to extract tr() strings into
  gui/locales/losslessbob_{de,fr,es,it,nl}.ts. Fill all translations (AI-assisted
  batch is fine; review domain-specific terms against the glossary in CC_I18N.md).
  Compile each .ts to .qm with lrelease — target 0 untranslated warnings.
  Commit both .ts and .qm files. Prerequisite: TODO-068.
  See instructions/CC_I18N.md TODO-069 section for full spec and glossary.

---

TODO-068: Wrap all user-facing GUI strings in self.tr()
Priority: Medium
Status: Done
Closed: 2026-05-20
Added: 2026-05-19
Description: Go through all 14 gui/*.py files and gui/widgets/*.py and wrap every
  user-facing string literal in self.tr("..."). Convert f-strings with variables to
  self.tr("template {}").format(var). Do NOT wrap log messages, SQL, API URLs, or
  archive data (LB numbers, checksums, filenames). Run py_compile after each file.
  ~1,209 call sites total. Prerequisite: TODO-067 (i18n.py must exist first).
  See instructions/CC_I18N.md TODO-068 section for rules and file-by-file checklist.

---

TODO-067: i18n infrastructure — language loader, meta key, Setup tab selector
Priority: Medium
Status: Done
Added: 2026-05-19
Closed: 2026-05-19
Description: Create gui/i18n.py with load_language() and supported_languages() helpers.
  Wire language loading at QApplication startup (read ui_language from meta table).
  Add POST /api/meta route to backend if not present (whitelist key=ui_language).
  Add language selector QComboBox to Setup tab Preferences section with restart notice.
  Supported languages: de, fr, es, it, nl (all LTR — no layout mirroring needed).
  See instructions/CC_I18N.md TODO-067 section for full spec.

---

TODO-065: Web GUI — web password setting in Setup tab
Priority: High
Status: Done
Added: 2026-05-19
Closed: 2026-05-20
Description: Add "Web GUI Password" QLineEdit (password mode) in Setup tab Network section.
  POSTs to /api/db/settings with {web_password: "..."}. Empty = auth disabled. Add
  web_password to the GET keys list in db_settings() (return "set"/"" not actual value).
  See CC_WEB_GUI_PLAN.md TODO-065.

---

TODO-064: Web GUI — optional basic-auth middleware for web routes
Priority: High
Status: Done
Added: 2026-05-19
Closed: 2026-05-20
Description: Add before_request hook in backend/app.py that enforces HTTP Basic Auth on
  /web/* and /frontend/* routes when meta key web_password is set. API routes (/api/*)
  remain unauthenticated (desktop app calls them directly). Flask already binds to
  0.0.0.0 so this is needed before any web UI page ships.
  See CC_WEB_GUI_PLAN.md TODO-064.

---

TODO-049: Windows — HiDPI-aware splash screen pixmap
Priority: Low
Status: Done
Added: 2026-05-19
Closed: 2026-05-19
Description: The splash screen in main.py creates QPixmap(400, 120) without considering the
  display's device pixel ratio. On Windows with 125%/150%/200% scaling the splash appears
  blurry. Should query QScreen.devicePixelRatio() before QApplication is shown, create the
  pixmap at (400*dpr) × (120*dpr), and call pixmap.setDevicePixelRatio(dpr) so Qt renders
  it at native resolution.

---

TODO-048: Windows — consolidated /api/status endpoint to halve loopback overhead
Priority: Low
Status: Done
Added: 2026-05-19
Closed: 2026-05-19
Description: _refresh_status() in main_window.py makes two sequential HTTP GETs every 10 s:
  /api/db/stats then /api/bootlegs/stats. On Windows, loopback TCP has more overhead than
  Linux. Add GET /api/status returning both payloads merged; update _refresh_status() to use
  the single call. Reduces per-tick network cost and simplifies the error path.

---

TODO-047: Windows — replace per-tick daemon thread in _refresh_status with persistent worker
Priority: Medium
Status: Done
Added: 2026-05-19
Closed: 2026-05-19
Description: _refresh_status() in main_window.py (main_window.py:216) spawns a new
  threading.Thread every 10 s. On Windows, thread creation costs ~0.5–2 ms (kernel TLS init
  + scheduler registration) vs ~100 µs on Linux. Over a long session this is measurable churn.
  Replace with a single persistent QThread (or threading.Thread with a threading.Event sleep
  loop) that polls at the same 10 s interval without re-creating OS threads.

---

TODO-046: Windows — QGraphicsDropShadowEffect on 11 panels causes repaint lag
Priority: Medium
Status: Done
Added: 2026-05-19
Closed: 2026-05-19
Description: _apply_shadows() in main_window.py applies a blurRadius=12 QGraphicsDropShadow-
  Effect to 11 widgets (Lookup, Rename, Search, Collection ×2, Verify ×2, lbdir ×2, Bootlegs).
  On Windows, Qt renders the Fusion style entirely in software; the shadow forces each affected
  widget to blit into an offscreen buffer, apply a Gaussian blur, and composite back on every
  repaint. With large tables this causes visible lag during resize/scroll. Options:
    (a) Skip shadows on Windows:  `if sys.platform != "win32": apply_panel_shadow(…)`
    (b) Reduce blurRadius from 12 to 4 and offset from (0,2) to (0,1) to lower cost on all platforms.
  Option (a) is the safest short-term fix. Option (b) benefits all platforms.

---

TODO-045: Windows — rglob("*") on main thread in Verify and lbdir "Add Root Folder"
Priority: High
Status: Done
Added: 2026-05-19
Closed: 2026-05-19
Description: verify_tab._on_add_root_folder (verify_tab.py:304) and
  lbdir_tab._on_add_root_folder (lbdir_tab.py:608) both call sorted(root_path.rglob("*"))
  synchronously on the Qt main thread after the file dialog closes. On Windows with NTFS and
  large collections, this freezes the GUI ("Python not responding"). This is the same pattern
  fixed for collection_tab in BUG-034; see _ScanWorker there for the reference fix.
  Fix: add a _AddRootWorker(QThread) to each tab that runs the rglob traversal off-thread,
  emits the discovered folder list, and lets the main thread update the listbox.
  See also: BUG-080.

---

TODO-044: Windows — --disable-gpu Chromium flag applied on Windows, killing GPU acceleration
Priority: High
Status: Done
Added: 2026-05-19
Closed: 2026-05-19
Description: main.py:157–165 unconditionally appends --disable-gpu and --disable-logging to
  QTWEBENGINE_CHROMIUM_FLAGS. These flags were added to work around Linux/XWayland issues
  (EGL_BAD_NATIVE_WINDOW, GPU-process blackout — see BUG-053, BUG-060). On Windows,
  Chromium uses DirectX/ANGLE for GPU compositing, which works well and produces smooth
  scrolling in the Map tab and Attachments tab. Forcing --disable-gpu switches Chromium to
  Swiftshader software rendering, making both tabs noticeably laggy.
  Fix: wrap the flag injection in `if sys.platform != "win32":` so Windows retains GPU
  acceleration while Linux still gets the XWayland workarounds.

---

TODO-043: Admin panel — site-crawler control and live status dialog
Priority: Low
Status: Done
Added: 2026-05-19
Closed: 2026-05-19
Description: Extend the /admin panel to control the master website site_crawler.
  Site Crawler card: Incremental / Full / Stop buttons, progress bar, live status line.
  Live View modal: polls /api/crawler/status every 1.5 s; shows stage, fetched/304/skipped/
  failed counts, current URL. /api/admin/status now includes "crawler" snapshot.

TODO-042: Mobile-friendly admin control panel
Priority: Low
Status: Done
Added: 2026-05-19
Closed: 2026-05-19
Description: Web admin page at /admin for managing the backend from mobile or browser.
  Features: DB stats/backup/reset, flat-file update pipeline, scraper start/stop,
  LB master reconcile, server restart (os.execv). Routes: GET /admin,
  GET /api/admin/status, POST /api/admin/restart.

TODO-041: Backend geocoding API endpoints
Priority: Medium
Status: Done
Added: 2026-05-18
Closed: 2026-05-19
Description: The curator geocoding GUI added in setup_tab.py and dbedit_tab.py requires four backend routes that do not yet exist:
  POST /api/geocode/run        — start geocoder; body {retry_failed: bool}; returns 409 if already running
  GET  /api/geocode/status     — poll running state; returns {running, done, total, current, errors}
  GET  /api/geocode/locations  — list geocoded location rows; query param filter=all|failed|low_confidence|manual
  POST /api/geocode/location   — save a manual lat/lon; body {location, lat, lon, note}
Nominatim (geopy or direct HTTP) should be used with a polite 1-request-per-second rate limit and User-Agent header. DB schema: location_geocodes(location_text PK, source, confidence, lat, lon, is_manual, note, geocoded_at). Add to MASTER_TABLES.

---

TODO-040: [TODO-031 Step 9] Docs — update PROJECT.md and CHANGELOG.md after scraper work
Priority: High
Status: Done
Added: 2026-05-18
Closed: 2026-05-18
Description: After TODO-032 through TODO-039 are complete: update PROJECT.md file structure tree (new backend/site_crawler.py, gui/scraper_tab.py), DB schema section (scrape_sessions + page_cache_state), API routes section (/api/crawler/*), and Tech Stack table if any new deps were added. Prepend CHANGELOG.md entry summarising the full TODO-031 scraper tab implementation. This TODO should be the last closed item in the TODO-031 work sequence.

---

TODO-039: [TODO-031 Step 8] gui/main_window.py — register Scraper tab, update order
Priority: High
Status: Done
Added: 2026-05-18
Closed: 2026-05-18
Description: Import ScraperTab from gui/scraper_tab.py. Add it to the tab widget after Setup (or wherever fits the intended tab order). Update tab count assertions or comments if present. Verify no initialization-order issues with other tabs that may reference scraper state.

---

TODO-038: [TODO-031 Step 7] gui/setup_tab.py — strip all scraper controls
Priority: High
Status: Done
Added: 2026-05-18
Closed: 2026-05-18
Description: Remove from gui/setup_tab.py: all entry-scraper controls (Scrape All Missing, Scrape Range, Single Entry, Force re-scrape, Use local pages, Download attachments, Re-scrape Private LBs, Download Missing Pages, delay spinner, progress bar, stop button), the Bootleg Catalog scrape section, and the scraper log widget. Keep: DB management, master data import/export, SoX path, and forum credentials. Update any signals/slots that referenced removed widgets.

---

TODO-037: [TODO-031 Step 6] gui/scraper_tab.py — 6 sub-panels
Priority: High
Status: Done
Added: 2026-05-18
Closed: 2026-05-18
Description: Create gui/scraper_tab.py with 6 collapsible QGroupBox panels: (1) Control & Status — scope selector, Start/Stop/Pause, live ticker, progress bar, counts; (2) Entry Pages — existing scraper controls moved from Setup tab; (3) Bootleg Catalog — existing LBBCD scrape controls moved from Setup tab; (4) Session History — scrape_sessions table, click-to-filter Change Log; (5) Change Log — queryable entry_changes joined to scrape_sessions; (6) Settings — delay, jitter, daily cap, toggles. Move scraper log widget here from Setup tab.

---

TODO-036: [TODO-031 Step 5] API routes /api/crawler/* in app.py
Priority: High
Status: Done
Added: 2026-05-18
Closed: 2026-05-18
Description: Add Flask routes to backend/app.py: POST /api/crawler/start (body: {scope, start_url, force}), GET /api/crawler/status, POST /api/crawler/stop, GET /api/crawler/history (paginated scrape_sessions rows), GET /api/crawler/page_cache (paginated page_cache_state). Follow existing scraper route patterns. Add migration comment if any existing route signature changes.

---

TODO-035: [TODO-031 Step 4] backend/site_crawler.py — spider engine
Priority: High
Status: Done
Added: 2026-05-18
Closed: 2026-05-18
Description: Create backend/site_crawler.py with: crawl(start_url, session_id, force, scope), _discover_links(html, base_url), _fetch_page(url, stored_last_modified) → (status, body, last_modified), _cache_path(url) mapping URLs to data/pages/ sub-dirs, get_crawler_status(), stop_crawler(). Rate limiting: 1500ms default delay ±20% jitter, 750ms for 304-check-only requests, Retry-After on 429, exponential backoff on connection error. Daily request cap. robots.txt read once per session. Separate _crawler_state dict and _crawler_lock (does not share state with scraper.py).

---

TODO-034: [TODO-031 Step 3] Update path refs in scraper.py, app.py, forum_poster.py, attachments_tab.py
Priority: High
Status: Done
Added: 2026-05-18
Closed: 2026-05-18
Description: Audit all imports of PAGES_DIR and ATTACHMENTS_DIR across scraper.py, app.py, forum_poster.py, and gui/attachments_tab.py. Confirm they still point to the correct locations after the SITE_DIR addition in TODO-032. Add SITE_DIR import where site-crawled content will be read. No functional behaviour change — path wiring only.

---

TODO-033: [TODO-031 Step 2] db.py — scrape_sessions + page_cache_state tables + helpers
Priority: High
Status: Done
Added: 2026-05-18
Closed: 2026-05-18
Description: Add scrape_sessions(id PK, started_at, finished_at, scope, start_url, pages_fetched, pages_304, pages_skipped, pages_failed, files_fetched, status, notes) and page_cache_state(url TEXT PK, last_fetched_at, last_modified, body_sha256, content_type, size_bytes, status_code, session_id FK) to db.py init_db(). Add helpers: create_scrape_session(), update_scrape_session(), upsert_page_cache(), get_page_cache(url), get_scrape_sessions(). Use idempotent ALTER TABLE / CREATE TABLE IF NOT EXISTS for safety on existing DBs.

---

TODO-032: [TODO-031 Step 1] paths.py — replace PAGES_DIR/ATTACHMENTS_DIR with SITE_DIR hierarchy
Priority: High
Status: Done
Added: 2026-05-18
Closed: 2026-05-18
Description: In backend/paths.py, add SITE_DIR = DATA_DIR / "pages" / "site" and ensure PAGES_DIR and ATTACHMENTS_DIR constants remain unchanged (detail pages and attachments dirs are not moving). Create the data/pages/lbbcd/ and data/pages/site/ sub-directories as needed. No consumer code changes in this step — those follow in TODO-034.

---

TODO-031: Dedicated Scraper tab + full-site crawler (replaces scraping section in Setup)
Priority: High
Status: Done
Added: 2026-05-18
Closed: 2026-05-18
Description: Move all scraping controls out of Setup tab into a dedicated Scraper tab. Add a full domain-aware site crawler that produces a complete offline mirror of losslessbob.wonderingwhattochoose.com using If-Modified-Since for efficient incremental updates. Sub-tasks: TODO-032 through TODO-040.

---

TODO-030: Bootleg-CD Catalog (LBBCD) — scraper, tables, Bootlegs tab, and cross-tab integration
Priority: Medium
Status: Done
Added: 2026-05-18
Closed: 2026-05-18
Description: Scrape and store the LosslessBob bootleg titles catalog from LB-bootleg-by-title.html.
  Schema: bootleg_titles + bootleg_scrapes tables (added to MASTER_TABLES). New backend/bootleg_scraper.py.
  New gui/bootlegs_tab.py. 5 new /api/bootlegs/* routes. Cross-tab integrations: Search (badge),
  Lookup (titles in summary), Collection (Bootleg column), DB Editor (bootleg count).

---

TODO-029: Save / restore column-width defaults across all GUI tabs
Priority: Medium
Status: Done
Added: 2026-05-18
Closed: 2026-05-19
Description: Allow the user to snapshot their current column layout as reusable defaults and restore to them (or to factory defaults) on demand. GuiStateStore: save_user_defaults(), restore_user_defaults(), restore_factory_defaults(). UI: "Column Widths" group in Setup/Theme tab with Save/Restore/Factory buttons.

---

TODO-028: Click-to-sort on Rename tab main table
Priority: Low
Status: Done
Added: 2026-05-18
Closed: 2026-05-20
Description: Rename tab uses RenameModel (QAbstractTableModel) + QTableView. Added QSortFilterProxyModel wrapper. lessThan() sorts by: Current Folder Name, LB Found (numeric), Proposed Name, State (custom rank). Wire header sectionClicked; default sort by Current Folder Name ASC. Proxy maps indices back to source before mutating.

---

TODO-027: Click-to-sort on Lookup tab summary and detail tables
Priority: Low
Status: Done
Added: 2026-05-18
Closed: 2026-05-19
Description: Lookup tab uses QAbstractTableModel + QTableView. Added QSortFilterProxyModel wrapper to both tables. Custom lessThan() uses typed sort keys consistent with sort_key_for(). Wire header sectionClicked to toggle direction. Default: summary sorted by LB Number ASC, detail by Filename ASC.

---

TODO-026: Flat-file update check rework (CC_LB_INTEGRITY item 9)
Priority: Medium
Status: Done
Added: 2026-05-18
Closed: 2026-05-18
Description: New backend/flat_file.py pipeline: discover→download→diff→apply with audit trail in flat_file_releases + flat_file_changelog tables. 7 new API endpoints under /api/flat_file/*. Setup tab UI rework with _DiscoverThread, _UpdateAvailableDialog, Flat File History panel. Removed broken check_for_update() from scraper.py.

---

TODO-025: Click-to-sort across all tables
Priority: Medium
Status: Done
Added: 2026-05-18
Closed: 2026-05-18
Description: SortableTableItem and sort_key_for() in gui/widgets/sort_keys.py. Client-side sort for lbdir and verify QTableWidget tables. In-memory sort for Search, Collection, Missing QTableView tables. Server-side sort for DB Editor. GuiStateStore.get_sort()/set_sort() added.

---

TODO-024: Override export/import JSON
Priority: Low
Status: Done
Added: 2026-05-18
Closed: 2026-05-18
Description: GET /api/lb_master/overrides/export and POST /api/lb_master/overrides/import. DB Editor buttons for Export and Import Overrides in the Integrity panel.

---

TODO-023: Reliable column width persistence (CC_LB_INTEGRITY item 11)
Priority: Medium
Status: Done
Added: 2026-05-17
Closed: 2026-05-17
Description: GuiStateStore in gui/widgets/state_store.py storing state in data/gui_state.json (atomic writes, 500ms debounce, _restoring guard). Migrated all tabs off QSettings / hardcoded setColumnWidth. One-time QSettings migration on first run. Covers Search, Collection (7 tables), DbEdit, lbdir summary, Rename. ThemeTab QSettings and main_window geometry also migrated to GuiStateStore.

---

TODO-022: GitHub release upload from "Publish Master Update" button
Priority: Low
Status: Done
Added: 2026-05-17
Closed: 2026-05-19
Description: After the export endpoint produces data/exports/<file>.db + .manifest.json, automate the upload to the kuddukan42/losslessbob GitHub releases via the gh CLI. Tag scheme: master-YYYY-MM-DD with auto-bump (.2, .3) on same-day re-release. Auto-generate release notes from lb_status_history rows since the last published master_version.

---

TODO-021: Status filter combobox on remaining tabs (Lookup, Attachments, Rename, Verify, lbdir)
Priority: Low
Status: Done
Added: 2026-05-16
Closed: 2026-05-17
Description: lb_status background coloring and optional filter combobox. Done: Lookup tab (filter combobox + Private/Missing row tinting), Attachments tree (page-level batch tinting), Rename tab (LB Found col tint), Lbdir summary (LB# col tint). Verify tab skipped — lb_number not available in verify results without backend change.

---

TODO-020: Master data publish/subscribe system (curator workflow)
Priority: Low
Status: Done (partial — GitHub release publishing deferred)
Added: 2026-05-16
Closed: 2026-05-17
Description: POST /api/master/export and POST /api/master/import. MASTER_TABLES / USER_TABLES / MASTER_META_KEYS constants. Curator-mode flag + checkbox. 13 tests in tests/test_master_data.py. GitHub-release-via-gh-CLI upload deferred (see TODO-022).

---

TODO-019: lb_alias and folder_lb_link disambiguation tables
Priority: Low
Status: Done
Added: 2026-05-16
Closed: 2026-05-18
Description: lb_alias (master) and folder_lb_link (user) tables. Rename tab resolution order: folder_lb_link first, lb_alias collapse second, fall back to multiple_ids. Curator creates aliases in DB Editor Aliases panel. 7 API endpoints. Right-click "Link…"/"Unlink…"/"Save as master alias…" actions in Rename tab.

---

TODO-018: NFT folder-name suffix for Private LBs
Priority: Medium
Status: Done
Added: 2026-05-16
Closed: 2026-05-17
Description: _apply_status_suffix() helper in backend/folder_naming.py. Rename tab and Collection tab append -NFT to proposed folder names for Private LBs. GET /api/lb_master/<lb>/nft integration.

---

TODO-017: Periodic re-scrape of Private LBs to detect newly-published pages
Priority: Medium
Status: Done
Added: 2026-05-16
Closed: 2026-05-17
Description: "Re-scrape Private LBs" button in Setup tab. Iterates every lb_status='private' row, attempts a fresh scrape, calls reconcile_lb_status() to flip status if a page is now found. Shows completion summary.

---

TODO-016: Make forum post footer attribution (username/version) configurable
Priority: Low
Status: Done
Added: 2026-05-15
Closed: 2026-05-18
Description: Read username from forum credentials and version from a project constant. Footer no longer hardcoded in forum_poster.py.

---

TODO-015: db_reset should drop torrents and rename_history tables
Priority: Low
Status: Done
Added: 2026-05-14
Closed: 2026-05-14
Description: Added DROP TABLE IF EXISTS rename_history and torrents to the executescript drop sequence in backend/app.py:db_reset.

---

TODO-014: Confirm _mychecksums filename convention and finalize TORRENT_EXCLUDE
Priority: Low
Status: Done
Added: 2026-05-14
Closed: 2026-05-14
Description: generate_checksums() renamed from _lbgen_* to _mychecksums_* convention; TORRENT_EXCLUDE_PATTERNS already matched this pattern and requires no change.

---

TODO-013: Path relocation flow for stale torrent records
Priority: Medium
Status: Done
Added: 2026-05-14
Closed: 2026-05-14
Description: When a torrent's source_folder is no longer valid (red indicator in the history panel), allow the user to browse for the new folder location, cross-check files against checksums, and optionally rename the folder to the standard format.

---

TODO-012: Torrent history panel in My Collection tab
Priority: Medium
Status: Done
Added: 2026-05-14
Closed: 2026-05-14
Description: Torrent history sub-panel in My Collection tab. Green/red indicator for source_folder_exists; Regenerate button when torrent_path is missing; Add to qBittorrent and added_to_qbt_at per record.

---

TODO-011: xref filter on Search and Collection tabs
Priority: Low
Status: Done
Added: 2026-05-13
Closed: 2026-05-14
Description: "Xref only" checkbox on Search tab and My Collection tab. Backed by GET /api/checksums/xref_lb_numbers (db.get_xref_lb_numbers).

---

TODO-010: xref support in lookup, rename, search, collection
Priority: Medium
Status: Done
Added: 2026-05-13
Closed: 2026-05-14
Description: xref support across all tabs. Naming: LB-XXXXX-xrefXXXX (zero-padded to 4 digits). Lookup duplicate resolution, Rename xref suffix, Search/Collection xref filters, complete xref match wins over partial primary LB match.

---

TODO-009: Rename tab — Multiple IDs right-click resolution
Priority: Medium
Status: Done
Added: 2026-05-13
Closed: 2026-05-14
Description: Right-click context menu for "Multiple IDs" rename reason. Select which LB to apply; block rename until ambiguity resolved. Unique color for Multiple IDs.

---

TODO-008: FEAT-14 — Database Editor Tab
Priority: High
Status: Done
Added: 2026-05-13
Closed: 2026-05-13
Description: DB Editor tab (gui/dbedit_tab.py) with table browser, paginated row viewer, inline cell editing, row deletion, CSV export. Backend routes: GET /api/dbedit/tables, schema, rows, PATCH row, DELETE rows, GET export.

---

TODO-007: FEAT-13 — Granular Collection Data Management
Priority: High
Status: Done
Added: 2026-05-13
Closed: 2026-05-13
Description: Fine-grained purge control for user data (collection, wishlist, personal meta, integrity events, entry changes). Bulk delete from collection tab. Select All/None buttons in My Collection.

---

TODO-006: Close stale temp-DB connection in importer._import_flat_file
Priority: Low
Status: Done
Added: 2026-05-12
Closed: 2026-05-18
Description: Delete the cached entry from _local.connections for the temp path after unlink to avoid stale handle on next import in the same thread.

---

TODO-005: GUI viewer for entry change history (DB-08 follow-up)
Priority: Low
Status: Done
Added: 2026-05-12
Closed: 2026-05-19
Description: "History" button on the detail panel calls GET /api/entry/<lb>/changes and displays a table of field diffs with timestamps.

---

TODO-004: Add type hints and docstrings to app.py route handlers
Priority: Low
Status: Done
Added: 2026-05-07
Closed: 2026-05-19
Description: Flask route functions now have type hints and Google-style docstrings per project code standards.

---

TODO-003: Add type hints and Google-style docstrings to scraper.py public functions
Priority: Medium
Status: Done
Added: 2026-05-07
Closed: 2026-05-19
Description: `scrape_entry`, `scrape_range`, `get_scrape_status`, `stop_scrape`, and `check_for_update` have type hints and docstrings.

---

TODO-002: Bulk-download pages HTML to pages/ folder without scraping metadata
Priority: Low
Status: Done
Added: 2026-05-07
Closed: 2026-05-18
Description: "Download Pages Only" button fetches and caches all missing LB-XXXXX.html files to data/pages/ without parsing metadata or writing to the DB.

---

TODO-001: Show local pages coverage count in Setup tab
Priority: Low
Status: Done
Added: 2026-05-07
Closed: 2026-05-18
Description: Display a count of HTML files present in `data/pages/` next to the "Use local pages" checkbox (e.g. "13,124 pages cached").

---

TODO-277: Map tab — interactive map of concert locations
Formerly: TODO-024 (duplicate, opened 2026-05-18)
Priority: Low
Status: Done
Added: 2026-05-18
Closed: 2026-05-19
Description: gui/map_tab.py using QWebEngineView + Leaflet.js to render concert locations from location_geocoded table as clickable markers. Phase 1: basic map. Phase 2 (CC_MAP_FEATURE.md fully implemented): local Leaflet assets, QWebChannel bridge (_MapBridge), Viewport Filter toggle, "List in Search", curator geocoding panel in DB Editor.
