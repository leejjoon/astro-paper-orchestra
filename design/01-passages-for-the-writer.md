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
