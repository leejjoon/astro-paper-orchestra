# Design #1: give the writer the papers, not only their abstracts

Status: draft for review, 2026-12-06. No code yet. The decisions are at the end.

## The problem

`write` makes the whole draft in one model call. For each paper in the library, the
call gets the title, authors, year and the abstract from `citation_map.json` (85 papers,
about 100k characters). The prompt says: "Read the `abstract` ... to write accurate,
specific sentences about those works." An abstract can't tell the writer which code
version a paper documents, what it did not do, or which numbers it does not give.

The first full citecheck of the raw draft (paper repo `e91fb88`, against the `3ba092c`
draft) found 136 citations: 52 supported, 46 names only, 10 partly supported, 3 not
supported, 1 quote not found, 18 without full text and 6 checked by the author.

## What went wrong in the bad citations

I read each row's explanation and evidence. What the table says about each paper
comes from citecheck's quoted evidence at `e91fb88`.

Row 75 (Baker 2020, "from 1.94% to 1.55%") is not one of the errors. Its sentence
contains no 0.35%, but it carries row 76's explanation. This is a citecheck
misjudgment; the citation only names the IAG atlas. That leaves 12 bad rows.

| Row | Paper | What the draft did | Kind |
|---|---|---|---|
| 62 | Hinkle 1995 | put 598 page-epochs and 0.91–5.36 µm in the citation; the paper says 0.9–5.3 µm | own number |
| 76 | Baker 2020 | "whose quoted internal error is 0.35%": the paper gives no such number | own number |
| 78 | Reiners 2016 | MOPD 204.5 cm; the paper gives 228 cm | own number |
| 129 | Gordon 2011 | lab B/A ratio 0.969 attributed to the paper | own number |
| 117 | Yuk 2010 | R ≈ 45,000; this design paper says 40,000 | own number |
| 53 | Alvarado 2013 | cited for AER 3.9; the paper documents AER v3.1 | own version |
| 112 | Mlawer 2023 | cited for MT_CKD 4.3; the paper covers up to v4.1.1 | own version |
| 59 | Clough 2005 | cited for LBLRTM 12.17's execution details; the paper documents v8.1 | own version |
| 51 | Clough 2005 | cited for plane-parallel layering; the paper never mentions it | overreach |
| 11 | Langeveld 2021 | cited for "retrievals" and emission; the paper does neither | overreach |
| 104 | Hersbach 2020 | ERA5 cited for trace-gas mixing ratios; it gives T, p, H2O, O3 | overreach |
| 116 | Ting 2026 | Payne Zero cited for full reverse-mode gradients; the paper says the atmosphere-to-spectrum path is not one graph yet | overreach |

"Own number" and "own version" mean the authors' own value (or another paper's) placed
inside a citation. Commits `f378ab6` and `b4436ca` fixed several of these by stating the
value as the authors' own.

**Eight of the 12 rows are the writer putting a number or version from the materials
into a citation.** For two of them (0.35% and 0.969) no passage can show the problem,
because the paper simply does not say it. The same holds for one overreach row:
Clough 2005 never mentions plane-parallel layering. Passages help only if the writer is also told: a number or version you attach
to a citation must be in a passage you were given for that paper.

## How well can passages be found before writing?

All of these tests were run offline, with no model calls, against the paper's current
corpus (`refs_corpus/data/kb.sqlite`: 59 papers, all with full text). The scripts are in
the session scratchpad.

- **Query:** only what existed before `write`, namely the bullets of the outline
  (`outline_v1.json` at `3ba092c`).
- **Search:** FTS5 with bm25, one OR query per bullet.
- **Score:** whether the qualifying passage (the one that shows the error) is in the
  pool. For good rows, the score is whether any evidence passage is in it.
- **Baseline:** a random pool of the same size.

**Realistic case: the writer does not know where a paper will be cited.** All bullets
run against each paper, and the top N passages per paper are kept.

| N per paper | qualifying passage found (9 bad rows that have one) | random | supported rows with any evidence passage (52) | random |
|---|---|---|---|---|
| 8 | 2 | 1.1 | 23 | 11.9 |
| 12 | 2 | 1.6 | 26 | – |
| 20 | 4 | 2.5 | 35 | 23.9 |

The two found at N=8 are Hinkle (24 passages in the paper) and Clough (43), where
almost any pool hits.

**Section-aware case.** This is what the writer would have if the outline said where
each paper goes. It takes the bullets of the subsection where the draft actually cited
the paper, keeping the top 3 per bullet (about 9 passages): 3 of the 9 qualifying
passages are found (Langeveld, Clough, Hinkle). Five are missed: Alvarado v3.1,
Reiners 228 cm, Hersbach, Mlawer v4.1.1 and Yuk. Ting's case can't be tested,
because no outline subsection matches the draft section it was cited in.

**Summaries look perfect but aren't evidence.** For every bad row, the saved
summaries' `not_done`/`limitations`/`status`/`data_and_codes` points cite at least one
of citecheck's evidence passages. This is any evidence passage, not specifically the
qualifying one. But each summary was written in the same call that checked these very claims
(`_full_prompt(..., want_summary=True)` in `e91fb88`). The older summaries
(`e91fb88^`) were also written while checking claims, and their fingerprints no
longer match the rebuilt corpus. **No claim-free summary exists, so this approach is
untested.** Testing it is step 1 of the trial below.

**Conclusion.** Keyword retrieval from the outline is only modestly better than chance
at finding the passages that matter. What fails is not retrieval but the writer adding
the authors' own numbers to citations.

## A cheaper check that does work: cited numbers

This check needs no model. For each citation, it lists the numbers in the sentence
that do not occur anywhere in the cited paper's text (years and single digits are
ignored).

Looking at the whole sentence:
- Bad rows: the offending number is flagged in all 8 own-number rows. The four
  overreach rows have no offending number; Ting is flagged, but for an unrelated `3.9`.
- Good rows: 6 of 52 supported rows and 30 of 46 names-only rows are flagged,
  because the sentence also carries the authors' own results.

Looking only at the clause around the citation (what was built, `citecheck.cited_clause`):
- Bad rows: 7 of 8 offending numbers are flagged: 598, 0.35, 0.969, 45000, 3.9, 4.3
  and 12.17. The miss is Reiners 204.5 cm, which sits outside the clause. The clause
  rule was tuned on these eight rows, so 7 of 8 is in-sample.
- Good rows: 5 of 52 supported and 22 of 46 names-only rows are flagged, 36 rows in
  all. Some may be real: "FWHM 6.7 km/s" is attributed to three IGRINS papers.

As a review aid ("these numbers sit next to a citation of a paper that never
mentions them"), it would have pointed straight at most of the fixes made by hand on
Nov 26. Restricting it to the citation's own bracket note and clause would cut the
noise.

## Coverage and size

- **Coverage at write time.** `write` ran at 12:55 on Nov 26. The corpus then held
  36 papers: the old introduction's citations (`b3c7d46`). The draft cited 64 keys;
  4 more were fetched right after, and 24 were listed as missing (`071875e`).
  - Today the corpus holds 59 papers, and 58 of the 85 library papers have full
    text. This counts a key as covered when the bibcode in its `references.bib`
    entry matches a corpus document; the bib writes `A&A`, so it is normalised to
    the corpus's `A+A` first.
  - The other corpus papers (Furenlid 1988, Domysławska 2016, and the ACM TOMS version of Zaghloul & Ali 2011) were added
    by hand fixes.
  - Passages for the writer therefore require building the corpus after
    `literature` and before `write`. Today that happens after `write`.
- **Prompt size.** `write` is one call (`section_writing_agent.py:223`), and the
  library section is about 100k characters today. Leaf passages average 420
  characters.
  - 8 verbatim passages per paper: about 3.4k characters per paper, so about 290k
    for 85 papers.
  - The summary's guard fields (not_done, limitations, status, data_and_codes):
    - as paraphrase, a median of 5.1k characters per paper (maximum 9.7k), about
      430k for 85 papers;
    - as verbatim passages, about 29 per paper, so about 12k per paper and about 1M
      in total. That is too large for one call.
  - Stage B item 5 below (abstracts, plus guard points as paraphrase, plus 8
    passages per paper) comes to about 100k + 430k + 290k ≈ 820k characters in one
    call, roughly 200k tokens. Its cap needs a decision, or `write` would need to
    work section by section.

## Proposed design, in two stages

**Stage A: no new model calls. It targets the 8 own-number rows (untested).**

1. **Fix `citation_candidates`.** The outline gives the writer almost no candidates
   (2 keys over 26 subsections).
   - Cause, confirmed in the code: a paper keeps only the section of its first
     registration. Must-cite papers are registered before any search, as
     "must_cite", which matches no subsection. A section's search that finds a
     paper already registered adds nothing.
   - Built: a paper keeps every section whose search found it, intro must-cites
     are Introduction candidates, and a warning lists must-cites placed nowhere.
     13 of the 32 `citation_hints` name a must-cite directly, so the outline
     should list at least 13 more.
2. **Add a writer rule.** "A number, version or capability you attach to a citation
   must appear in what you were given for that paper. Otherwise present it as this
   work's own result, or cite the paper only for what it is." The rule targets the
   "own number" and "own version" rows.
3. **Make the cited-number check part of `citecheck`.** It is deterministic and
   runs when the report is written. It appears in the report as "Numbers not in the
   cited paper" and is recorded as a warning, not a gate. Built.

**Stage B: needs model calls. It targets the overreach rows.**

4. **Claim-free summary per library paper.** This is `_full_prompt` with no
   citations, one full read per paper, run once after `literature` once the full
   texts are in the corpus.
   - It would also become citecheck's summary, which removes the circularity above.
   - Cost: one full-text call per paper. For the 58 library papers with full text
     today, that is about 58 calls on the citecheck model; for the whole library,
     about 85.
5. **Writer input per paper.**
   - Keep the abstract.
   - Add the summary's `not_done`, `limitations`, `status` and `data_and_codes`
     points, labelled as paraphrase, each with its node ids.
   - Add the verbatim text of the nodes those points cite, up to a cap of about 8
     passages per paper.
   - Papers without full text keep the abstract only, marked as such.
6. **A fresh full citecheck still gates.** Nothing here replaces it.

## Trial

1. Claim-free summaries for the 11 papers behind the 12 bad rows. Check whether
   each qualifying passage appears in the new guard fields. This is the real test of
   stage B. It costs about 11 model calls.
2. Rerun `write` only (not `literature`), from the `3ba092c` inputs, in a scratch
   copy of the workdir. Never touch `work/paper1`. Run citecheck with
   `--no-publish` and its own `--cache`.
   - `literature` would rewrite the hand-fixed introduction and change the library,
     so it would confound the comparison.
   - Test the candidates fix by putting the fixed candidates into the frozen
     `outline_v1.json`.
   - Run at least two drafts with the rule and two without, and score body
     citations only.
   - First run `flag_numbers` on each draft (no model calls), then the full
     citechecks (one full read per cited paper per draft).
   - Then, for stage B, run with A+B. Run a
   fresh full citecheck on each and compare with `e91fb88`'s 12 bad of 136.
   - `write` ran at temperature 0.7, so a single run is noise. Run each variant at
     least twice, or lower the temperature for the trial.
   - The corpus is biased: it holds what the old draft cited. A new draft may cite
     papers that aren't in it, and those will show up as "no full text", not as
     errors.

## Decisions for you

1. **Full texts before `write`.** Should we fetch full texts for the whole library
   (85 papers; 27 lack one today) before `write`? Or give passages only where full
   text exists?
   - Fetching follows the usual rules: publisher versions only, and nothing
     committed.
2. **Papers without full text.** May the writer cite them only as names (the tool,
   dataset or atlas itself, no claims about their content)?
3. **Order.** Should stage A (cheap; a bug fix, a rule and a check) come first, with
   a write rerun to measure it, before spending on stage B?
4. **Stage B budget.** About 58–85 one-time full-read calls for the summaries, which
   citecheck would then reuse. Is that acceptable, and on which model? The citecheck
   model is the default.

## Decisions (2026-12-06)

1. Fetch full texts for the whole library before `write` (publisher versions only, nothing committed).
2. Papers without full text: "maybe not" — the writer should not cite them by name only by default.
   Decided: keep them in the writer's library, marked "no full text, don't cite for content".
3. Stage A first, with a `write` rerun to measure it, then stage B.
4. Stage B budget accepted (about 58–85 full-read calls on the citecheck model).

## Stage A trial results (2026-12-07)

Setup (in `~/work/tellurix_paper1_trial/`, outside both repos; `work/paper1` untouched):
- Four `write` runs from the `3ba092c` workdir (`git archive`), Gemini 4 Neon at temperature 0.7.
  - Control (`ctrl1`, `ctrl2`): frozen outline, writer prompt without the new rule (a fork worktree
    with `methods/prompts/section_writing_agent.py` from `0f7894d`; the only difference is the rule).
  - Stage A (`a1`, `a2`): the rule, plus 32 more `citation_candidates`. The real fix can't be replayed
    (the searches' paper lists were not saved), so these were rebuilt offline: each `citation_hint` of the
    `3ba092c` outline matched by its text to a key of the frozen library, plus the intro must-cites
    (`fixed_candidates.json`). A lower bound on the fix.
- Full citecheck of each draft: Gemini 4 Neon, `--mode full`, `--no-publish`, its own cache, and a copy of
  the corpus (77 of 85 papers with full text), so no summary was written to the live corpus.
  About 54 full reads per draft.
- Scored: citations outside the Introduction (the Introduction is template text, the same in all drafts).

`flag_numbers` (no model calls) did not separate the arms: 24 of 60 and 25 of 82 body citations flagged
in the controls, 23 of 61 and 29 of 71 with Stage A. It flags this work's own results next to a citation
just as often as misattributed ones.

Full citecheck, body citations, bad = not supported, partly supported or quote not found. Each row was
read and classed. The Baker "1.94% to 1.55%" row recurs in every draft with the 0.35% explanation
(the row-75 misjudgment) and is left out.

| Draft | Body | Bad | Own number / version | Overreach | Unclear |
|---|---|---|---|---|---|
| ctrl1 | 60 | 9 | 6 (Clough AER 3.9, Clough LBLRTM 12.17, Mlawer 2023 MT_CKD 4.3, Baker 0.35%, Yuk R≈45,000, Gordon 2011 0.969) | 3 (Clough plane-parallel, Hersbach trace gases, Ting 2026 gradients) | 0 |
| ctrl2 | 82 | 10 | 5 (Hinkle 0.91–5.36 µm and 598 page-epochs, Clough AER 3.9, Baker 0.35%, Yuk FWHM 6.7 km/s, Wallace 1996 1983-06-26 files) | 5 (Clough Beer–Lambert, Clough 25 cm⁻¹ cutoff, Ting 2026, Gordon 2011 "laboratory", Kurucz 2006 "publicly available") | 0 |
| a1 | 61 | 6 | 2 (Baker 0.35%, Reiners MOPD 204.5 cm) | 3 (Clough Beer–Lambert, Hersbach, Ting 2026) | 1 (Baker, quote not found) |
| a2 | 71 | 5 | 2 (Baker 0.35%, Sawczynec FWHM 6.7 km/s) | 2 (Clough plane-parallel, Hersbach) | 1 (Kawahara 2022 kernel timing, quote not found) |

Reading:
- **Own number / version: 6 and 5 in the controls, 2 and 2 with Stage A.** The version rows (AER 3.9,
  LBLRTM 12.17, MT_CKD 4.3 cited to papers that document older versions) are gone in both Stage A drafts:
  the drafts still name the versions, but no longer attach them to the citation. Two drafts per arm, so this
  is a direction, not a measurement.
- **Overreach: 3 and 5 against 3 and 2.** No clear change. Expected: stage A does not target it; the same
  papers recur (Clough 2005 for plane-parallel / Beer–Lambert physics, Hersbach for trace gases,
  Ting 2026 for full gradients). This is stage B's target.
- **Baker 0.35% survives the rule in all four drafts because the materials state it.** At `3ba092c`,
  `experimental_log.md` and `facts_5.4_5.5.md` say "Baker et al. quote their own error as 0.35%". The
  current `experimental_log.md` says it is the median of Baker's published per-pixel uncertainty, but
  `materials/paper1/facts_5.4_5.5.md` line 39 still has the old wording. No writer rule can catch an
  error in the materials.
- Yuk R≈45,000 (ctrl1) and the IGRINS FWHM rows: the number is right for IGRINS but is placed on a
  citation (Yuk 2010, a design paper) that gives another value. Stage A drafts did this once (a2,
  moved to Sawczynec, whose paper gives R but not the FWHM).

## Stage B trial results (2026-12-07)

Setup: two more drafts (`ab1`, `ab2`) from the Stage A workdir (rule plus fixed candidates), written with
`--paper-notes` against the trial corpus. Claim-free summaries (`run_steps.py summaries`, Gemini 4 Neon) were
made for the 74 library papers with full text; they live only in the trial corpus. The writer got notes
for 24 body papers, "Full text: NOT AVAILABLE" for 9 and the abstract alone for 50. The library part of the
prompt grew from 117k to 446k characters; a noted entry runs 12k to 26k characters. Citecheck and scoring
as for Stage A.

| Draft | Body | Bad | Own number / version | Overreach | Unclear |
|---|---|---|---|---|---|
| ab1 | 52 | 6 | 1 (Gordon 2011 "lab 0.969", as in ctrl1) | 3 (Clough plane-parallel\*, Hersbach composition, Baker "no solar model") | 2 (Mlawer 2023 "Voigt" / "hundreds of cm⁻¹"; Reiners MOPD 204.5 cm, see below) |
| ab2 | 89 | 7 | 2 (Clough LBLRTM 12.17\*, Wallace 2011 "files 2 and 3") | 3 (Clough Beer–Lambert\*, Hersbach mixing ratios, Wallace 2011 "co-added") | 2 (Gordon 2022 as the source of the line-shape formalism; Park 2014 quote not found, but the reason reads as support) |

\* Clough 2005 got no notes (see below), so these rows don't test Stage B.

ab1 still says Baker "quote 0.35%" (from the materials), but citecheck classed that row `names_only` this
time, so it is not in the table. ab2 does not state it.

Correction to Stage A: Reiners MOPD 204.5 cm equals 0.9 / 0.0044 cm⁻¹, Reiners' stated NIR resolution under
the Bruker convention. It is derived from the paper, not this work's number. It is unclear, not an own
number, in a1 as well (a1's own-number count is then 1).

Where each row comes from (checked against the trial workdir's `raw_materials`):
- **The materials state these:**
  - Wallace 2011 as a co-add: `idea.md` line 28 lists "the flux atlases fitted as co-adds (IAG,
    Kurucz et al. 1984, Wallace et al. 2011)";
  - Baker 0.35%: `facts_5.4_5.5.md`.

  Neither notes nor a repair of the writer's sentence fixes these.
- **The writer turned these around:**
  - Baker: the materials say "without **our** solar model", and the draft says "no solar model";
  - Wallace: the materials give "files 2 and 3" as this work's data, and the draft says Wallace 2011 used them;
  - Gordon 2011: the materials give "lab 0.969" with no citation, and the draft cites Gordon 2011 for it;
  - Hersbach: the draft says ERA5 gives the gas profiles.

Comparison, leaving out Clough (no notes) and Baker 0.35% (materials):

| | a1 | a2 | ab1 | ab2 |
|---|---|---|---|---|
| Own number / version | 0 | 1 (Sawczynec) | 1 (Gordon 2011) | 1 (Wallace files) |
| Overreach | 2 (Hersbach, Ting 2026) | 1 (Hersbach) | 2 (Hersbach, Baker) | 2 (Hersbach, Wallace co-add) |

Reading:
- **No gain seen in 2 drafts per arm.** These counts can't separate the arms. They don't show the notes
  helping.
- **The facts were in the prompt as rendered:**
  - Reiners' 228 cm and 0.0044 cm⁻¹, at about 4.8k and 8.5k characters into its 16k-character entry;
  - Wallace 2011's "1983/06/26#1&2", at 6.5k of 12k;
  - Gordon 2011's "did not model line mixing", at 1.8k of 15k;
  - Hersbach's CMIP5 greenhouse-gas forcing, at 14.7k of 25k.

  The writer still wrote against them. These are attribution errors in the writer's own sentences.
  It takes this work's facts from the materials and hangs them on a nearby citation, and notes that sit
  deep in a 446k-character prompt don't stop that.
- **Hersbach:** the variable list is not in the guard fields (a known gap); the CMIP5 point did not help.
- **Not tested: Clough, the main watch item.** Its summary has LBLRTM v8.1 and the AER codes overview.
  It got no notes because it is an `intro` must-cite and not a candidate outside the Introduction.
  Every draft cites it in the body anyway (plane-parallel / Beer–Lambert, LBLRTM 12.17); so does Kawahara 2025
  in a2/ab2. The body set should cover every paper the draft can cite in the body (all must-cites at least).

Options (undecided):
1. Fix the body set (all must-cites, or every library paper with full text) and rerun ab1/ab2. That takes
   about an hour and is the only way to test Clough.
2. Repair after `write`: citecheck finds the row, and the writer rewrites that sentence with the row's
   reason and the paper's passages. This targets the errors seen here directly.
3. Fix the two materials items (`idea.md` co-add wording, `facts_5.4_5.5.md` Baker 0.35%).

`writer_paper_notes` stays off by default until one of these is decided.

### Repair after `write`: `citecheck --propose-fixes` on ab1/ab2

The repair step already exists. `citecheck --propose-fixes` proposes one edit per flagged row (narrow
the sentence, move the citation, or drop it) and re-checks the edited sentence with a full read. Run
on ab1 and ab2 from their caches (originals kept as `*_citecheck.nofix.*`). Body rows:

| Draft | Flagged | Re-check passes | Right edit | Edit that changes the science |
|---|---|---|---|---|
| ab1 | 6 | 5 (+1, see below) | Clough drop, Mlawer narrow, Gordon 2011 drop, Baker drops "no solar model", Hersbach "moisture and ozone" | Reiners: swaps this work's 204.5 cm MOPD / 0.00295 cm⁻¹ FWHM for the paper's 0.0044 cm⁻¹ resolution |
| ab2 | 7 | 6 (+1) | Clough drop, Clough "described for v8.1 by", Gordon 2022 "parameters", Park drop, Wallace "of which file 2", Wallace drops "co-added" | Hersbach: makes AFGL the default and ERA5 optional, which is wrong |

- Both Clough "drop the only citation" edits were marked "does not pass the re-check": the edited
  sentence holds no citation, so the re-check found nothing, and an empty re-check counted as failure.
  Fixed: such an edit now reads "passes (no citation left in the sentence)" (`tests/test_propose_fixes.py`).
- 11 of 13 edits are right. The 2 bad ones both pass their re-check: the re-check asks whether the
  cited paper supports the new sentence, not whether the sentence is still true of this work. So fixes
  stay review-gated (`citefix --apply <ids>`), as now.
- This fixes the errors Stage B did not (Wallace files, Clough 12.17, Baker "no solar model") at the cost of
  one review pass. The writer prompt stays the same size.

### Stage B rerun with notes for every must-cite (ab3, ab4)

`paper_notes.body_keys` now takes every must_cite.txt line, `intro` ones too. That gives notes for 31
papers, Clough 2005 and Kawahara 2025 among them; the library part of the prompt is 544k characters.
Two new drafts were written from the same workdir, then given the same full citecheck.

| Draft | Body | Bad | Own number / version | Overreach | Unclear |
|---|---|---|---|---|---|
| ab3 | 80 | 6 | 2 (Gordon 2022 "typically ~0.01 cm⁻¹ atm⁻¹", Yuk R = 45,000) | 4 (Clough Beer–Lambert / plane-parallel, Kawahara 2022 "evaluates both branches", Baker "no solar model", Hersbach mixing ratios) | 0 |
| ab4 | 75 | 9 | 2 (Clough LBLRTM 12.17, Baker 0.35%) | 6 (Clough plane-parallel, Kawahara 2022 "executed on all pairs", Hersbach composition, Gordon 2022 "AER lineage", Ting 2026 "building on The Payne", Kurucz 2006 as an NSO archive) | 1 (Park 2014, quote not found, reason reads as support) |

- **Clough with notes: no change.** Both drafts still cite it for plane-parallel / Beer–Lambert
  transmission, and ab4 still for LBLRTM 12.17, although its notes say v8.1 three times.
  The notes don't say that the paper has no transfer equations: a claim-free summary lists what a paper
  does and leaves out, not what it doesn't contain.
- Leaving out Clough and Baker 0.35%:
  - own number / version: ab3 2, ab4 0 (a1 0, a2 1);
  - overreach: ab3 3, ab4 5 (a1 2, a2 1).

  No sign of help; if anything, more overreach on papers that now get notes (Kawahara 2022, Gordon 2022, Ting 2026).
- New in these drafts: this work's own analysis is placed on a tool paper (Kawahara 2022: "Algorithm 916
  is executed on all pairs" is this work's profiling result, not the paper's).

**Conclusion on Stage B:** across four drafts, writer notes don't reduce attribution errors.
The writer has the facts and still puts this work's results on a nearby citation. `--propose-fixes`
followed by a review fixes most of them (11 of 13 above). Keep `writer_paper_notes` off. The
`summaries` command is still useful as an input to a better fix prompt or to a review tool.
