# paper-orchestra on tellurix Paper I: retrospective and handoff

Updated 2026-12-06 · Jae-Joon Lee

A new session can pick this up from the files and rules below. The fork is pushed, and the paper draft is current as of 2026-12-06.

This file is the local copy of the Claude Doc https://claude.ai/artifact/DUNwrU3QES4ip1KfsZefKa (exported 2026-12-06); update this file, not the doc. It is built from the retrospective at `/home/jjlee/work/tellurix_paper1/paper-orchestra/paper-orchestra-experience.md`, written on 2026-11-28. That file is the full record; this doc adds the current state and the rules that govern the work.

## Handoff: how to pick this up

### Where things stand (2026-12-06)

| Item | State |
| --- | --- |
| Fork `leejjoon/astro-paper-orchestra`, branch `astro-bizrouter-ads` | Pushed at `0f7894d`. SSH push fails on this machine (no key in the agent); push over HTTPS with `git -c credential.helper= -c credential.helper='!gh auth git-credential' push https://github.com/leejjoon/astro-paper-orchestra.git astro-bizrouter-ads` |
| Paper draft | `work/paper1/refine/round_1/final_refined_paper.tex` + `.pdf`, 30 pages, 16 figures; latest paper-repo commit `15cf53a` |
| Paper repo `tellurix_paper1` | Local only, no remote |
| Code repo `/home/jjlee/work/lblrtm` (GitHub `leejjoon/tellurix`) | Pushed at `a516108` |
| Full-text corpus | `refs_corpus/`; backup at `~/work/tellurix_paper1_refs_backup/` |
| Overleaf | Synced over git: `.overleaf-tools/sync.sh` copies the paper into a clone of the Overleaf project (`overleaf/`, git-ignored), test-builds and commits; it stops if `main.tex` was edited on Overleaf since the last sync (`15cf53a`). The old `tellurix_paper1_overleaf.zip` is untracked and stale |

### What to do next

The retrospective's sections 10–12 are the work queue. Two tracks:

1. **Improve the tool** (Recommendations below): #2, #4, #6 and the refine-round part of #3 are done. #1 (passages instead of abstracts for the writer) is designed in `design/01-passages-for-the-writer.md`; its stage A is built. Full texts: 77 of 85 library papers are in the corpus (2026-12-07; the rest are atlases, old papers or paywalled; blasé is now cited as the ApJ paper `2022ApJ...941..200G`). The stage A write-only trial is done (results in the design doc; drafts in `~/work/tellurix_paper1_trial/`): own-number/version errors 6 and 5 in the control drafts, 2 and 2 with stage A; overreach unchanged. Stage B (claim-free summaries plus per-paper notes for the writer: `run_steps.py summaries` and `write --paper-notes`, off by default) was tried on 4 drafts (`ab1`–`ab4`; ab3 and ab4 also gave notes to every must-cite, Clough 2005 included). No gain: the notes held the right facts, and the writer still put this work's results on nearby citations. `citecheck --propose-fixes` on ab1/ab2 gave the right edit for 11 of 13 flagged body citations; the 2 wrong ones pass their re-check, so fixes stay review-gated. Fixed: dropping a sentence's only citation was reported as failing the re-check. Details are in the design doc. The trial directory and its claim-free summaries were deleted afterwards; rerun `summaries` if they are needed. Fixed in the materials (paper repo): Baker's 0.35% is now our median of their uncertainty array, not a number they quote; `idea.md` no longer calls Wallace 2011 a co-add (its regions 1–2 are single spectra). `experimental_log.md` and `facts_5.4_5.5.md` now put Wallace 2011 with the Kitt Peak atlases (5.3), not under "5.4 Flux atlases fitted as co-adds". Still open: the writer prompt marks papers without full text only with `--paper-notes`.
2. **Package the procedures as agent skills** (Skill candidates below): S3 `step-runner-review-gate` is built (`skills/step-runner-review-gate/`, symlinked into `~/.claude/skills`); use it for every pipeline step.

The web front end (section 12 below) is a later step and builds on both.

### Rules that carry over

- Any claim about a paper must come from reading the paper itself, not from inference.
- Full texts: publisher versions only, EPUB before PDF, arXiv only if the user supplies the file, and no workarounds for captchas or bot protection. Copyrighted PDFs and EPUBs are never committed.
- Commit or push only when the user asks; show paper changes before committing them.
- Never print or share API keys, and never commit `.env`.
- Leave the user's untracked folders alone: `afgl_paper/`, `from_x1/`, `work/paper1/exojax_note.md`, lblrtm `benchmarks/results/`.
- The user removes the empty `refs_corpus/kb.sqlite` themselves; it is still there.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Summary

Most of the paper's correctness came from curated materials, a review gate after every step, and full-text citation checking; the pipeline agents contributed structure and drafting speed (my judgment). Use paper-orchestra to turn a draft into a journal manuscript, not to write a paper from scratch.

**Stock paper-orchestra is an ML-paper generator.** It runs all agents in one go, wipes its output folder on every run, needs native Gemini/Vertex access, ships only CVPR/ICLR templates and finds references through Semantic Scholar. It never reads a cited paper: the writer sees each reference's abstract only, cut to 1,500 characters.

**The fork changes the tool in five ways:**

1. **Run each step separately** (`run_steps.py`), with a review and a commit after each.
2. **Astronomy plumbing:** BizRouter as the LLM gateway, NASA ADS for references, AASTeX 7 and OJAp templates.
3. **Must-cite seeding,** so the citations the authors need are guaranteed.
4. **`factcheck`:** every number in the draft must appear in the materials.
5. **`citecheck`:** every citation is checked against the full text of the cited paper, with verbatim quotes that a script verifies.

| Worked | Didn't work |
| --- | --- |
| ADS-verified references: no hallucinated reference reached the draft | Every LLM step invented something when its input was thin; refine added about ten unsupported claims in one round |
| Step-by-step commits: every LLM change visible and reversible | Full texts: about a third of cited papers needed a manual download; one corpus deletion cost hours and a second paid conversion |
| Writer speed: 15,700 words, 14 figures, 11 tables in 8 minutes | Refine's formatting review failed silently (HTTP 413 five times, then "no critical formatting issues") |
| citecheck caught real errors, including in the authors' own notes; a planted false citation was caught | Routed citecheck mode was slower and more expensive than full reads |
| Sentence-level cache: rechecks in 1–3 minutes, final reruns free | No second agent reviewed step outputs |

## The setting

The paper is tellurix Paper I, a differentiable line-by-line telluric model in JAX, for The Open Journal of Astrophysics (OJAp). It started as a \~12,000-word `.docx` draft with 34 figures, plus code and reports in the sibling `lblrtm` repository.

|  |  |
| --- | --- |
| **Tools** | paper-orchestra fork; papertrail (`leejjoon/papertrail`: PDF/EPUB → section tree → SQLite/FTS index → web reader and MCP server); Datalab (paid PDF conversion); NASA ADS API; BizRouter (OpenAI-compatible gateway) |
| **Models** | Outline: `google/gemini-3.1-pro-preview`. Literature, write, refine: `google/gemini-4-neon`. Literature search: `google/gemini-3.1-pro-preview:search`. citecheck used the writer model |
| **Machine** | KASI-internal, with institutional access to paywalled journals; four GPUs for benchmark reruns |
| **Sources of the record** | Paper-repo git history (46 commits, 2026-11-26 to 11-28), the fork's history, `work/paper1`, and the session transcript (9,055 JSONL lines). `L####` references in the retrospective are transcript line numbers |

### Timeline (2026)

| When | What |
| --- | --- |
| 11-27 → 11-28 | Outside the pipeline: JAX 0.11.2 benchmark rerun changed all speed numbers, edited in by hand; human-spotted fixes (AFGL citation, Curtis–Godson wording, a dropped figure panel) |
| 11-27, 01:22–01:42 | `refine --rounds 1`; every addition reviewed; fresh full citecheck: 68 supported / 50 names-only / 19 author-checked |
| 11-26, 22:50–23:44 | `--propose-fixes` and `citefix`; final raw-draft citecheck: 65 / 53 / 19, nothing flagged |
| 11-26, 13:16–16:45 | Manual full-text hunt; accidental corpus deletion and rebuild; full-draft citecheck (136 citations); citecheck v2 |
| 11-26, 12:47–12:55 | `write` (8 min); 28 newly cited papers, 24 missing full text |
| 11-26, 11:19–12:47 | citecheck control run with a planted false citation, then four fix rounds on the introduction |
| 11-26, 10:24 | The user's reading rule; papertrail chosen as the full-text base |
| 11-26, morning | Fork set up; materials prepared; new facts reviewed in a Claude Doc; `outline` and `literature` with hand fixes |
| 11-25, evening | BizRouter and ADS backends built; plumbing test; the user asks to run the pipeline step by step |

## The workflow as run

Every step followed one gate: run the step, commit its raw output, review it against the materials and code, hand-fix and commit separately, run factcheck (and citecheck where citations changed), and only then go on. "Every agent output is a diff you can review or roll back."

| Step | Output | Hand fixes and lessons |
| --- | --- | --- |
| **Materials** (by the assistant, outside the pipeline) | `experimental_log.md` stripped of planning notes; `idea.md` with scope, claim and a must-not list; new facts in `facts_5.4_5.5.md` with `[src: …]` tags, approved in a Claude Doc; `figures.json` + `setup_workdir.sh`; `must_cite.txt` (\~36 bibcodes) | The step that mattered most, and the pipeline doesn't do it. Anything the writer sees, it may use |
| **`outline`** (61 s) | Section plan | Emptied a plotting plan that would redraw all 14 figures; fixed an invented "18× speedup" and ">99% agreement" |
| **Model choice** | Writer switched to `gemini-4-neon` | The main risk was the writer changing numbers; Neon scored highest on reasoning |
| **`literature`** (430 s) | 83 ADS-verified papers including all 37 must-cites | Replaced a wrong JAX citation (a molecular-dynamics package); ADS proves a reference exists, not that it is the right one |
| **citecheck, introduction** | 39 supported of 51 citations at first | Real findings each round (Cotton 2014 is VSTAR, molecfit doesn't adjust profile shapes, and others); one error was the assistant's own rewrite |
| **`write`** (480 s) | \~15,700 words, 14 figures, 11 tables | Two LaTeX bugs; `idea.md` violations (Fortran line refs); 8 numbers read off figure images, 2 wrong, fixed from the figure scripts' JSON |
| **citecheck, whole draft** | 136 citations, 38 min | Writer overstatements and three errors in the authors' own log, which only a full-text check could find. Final raw draft: 65 / 53 / 19, nothing flagged |
| **`refine --rounds 1`** (20 min) | Reviewer score 8.0 → 8.0; \~900 words added | Formatting review silently failed (413). Kept one layout fix (`deluxetable` → `tabular`) and notation; reverted about ten invented additions. Audit in `refine_review.md` |
| **After the pipeline** | Benchmark rerun changed every speed number | Human-spotted: uncited AFGL atmospheres, "Curtis–Godson" misnomer from code comments, a misleading figure panel, two concatenated DOIs. Build files were not committed until late |

## Checking citations against full texts

The final draft stands at 68 supported, 50 names-only and 19 author-checked citations, each verdict backed by verbatim quotes from the cited paper. This was the biggest change from the stock tool and the most manual work.

### Design

- **Full-text base: papertrail.** Each paper is one document of nodes (paragraph, table, caption, equation) with stable ids. EPUBs convert locally for free; PDFs go through Datalab (paid). `doc_id` is the ADS bibcode, or `doi-<doi>`.
- **Full read:** one model call per cited paper covers every place the draft cites it. Each verdict carries 1–4 verbatim quotes of at least 6 words, with node ids.
- **Deterministic checks after the model:** every citation gets a row; every quote must occur in the node it names, or the verdict becomes `quote_not_found`; papertrail checks that cited nodes exist.
- **Verdicts:** `supported`, `names_only`, `partially_supported`, `not_supported`, `quote_not_found`, `no_fulltext`, `author_checked`.
- **Cache:** per sentence, keyed by prompt version, previous sentence, sentence, key, paper and model; cached verdicts are re-verified against the index each run.
- **Fixes:** `--propose-fixes` drafts minimal edits, each rechecked by a full read; `citefix --apply` applies only the ones a human chose. Every edit is logged in `work/paper1/citation_edits.md`.

### Getting the full texts

- Automated publisher fetches got 25 of 36 introduction papers. A&A showed captchas; MNRAS and Science always blocked; Elsevier and SPIE gave no direct link.
- After `write`, 24 of 28 new papers were missing and came from the user's folders. Three supplied files were not what their names said, so **identify every hand-supplied file** (title, authors, year) before ingesting it.
- Seven items stay author-checked: Rosenkranz 1975, Edlén 1966, Mlawer 2012, JAX, Kurucz 1984, Livingston 1991, Wallace 1993.
- **The corpus deletion:** `refs_corpus/` was deleted by accident mid-run. Recovery took hours and a second paid Datalab conversion of \~600 pages, and changed node ids for 11 papers. A backup now lives at `~/work/tellurix_paper1_refs_backup/`.

### Cost

| Run | Scale | Time |
| --- | --- | --- |
| Full-draft check | 15 full reads, \~1.7 M prompt characters | 38 min |
| Fresh check of the refined draft | 57 full reads, \~5.0 M characters | 48 min |
| Recheck after an edit (cache) | changed sentences only | 1–3 min |
| Final reruns | 0 model calls | 11 s |

### Limits

- The model can still misjudge support; the quotes exist so the authors can decide quickly.
- Run a fresh full check after the last LLM step and before submission.
- It cannot see a claim that lacks a citation; the user found "standard AFGL model atmospheres" that way.
- The AFGL report (Anderson et al. 1986) is cited without having been read, which breaks the reading rule; DTIC refuses scripts, so the user must download it.

## factcheck and figures

factcheck lists every number in the `.tex` that appears in no source; the current draft has two known items (5182 and 1981) plus the Zenodo DOI placeholder.

- **Sources it compares against:** `idea.md`, the experimental log, figure captions, text extracted from figure PDFs, and `verification` notes in `figures.json`. It also flags LLM leftovers ("to be added", "TODO") and repository references.
- **What it caught:** an invented 100/20 split and 98% in the plumbing test; numbers the writer read off figure images, two of them wrong; Fortran line references.
- **What it cannot catch:** wrong combinations of numbers that do appear in the materials, wrong figure references, wrong prose.
- **Figure verification notes:** values readable only from a figure (zoom ranges) live in `figures.json` as `verification`. factcheck reads them; the writer never does. The source of truth is each figure script's JSON output.
- **Figures are never generated by the pipeline.** All come from the authors' scripts in `lblrtm/paper/figures/`. A changed figure was copied into four places (`materials/`, `raw_materials/`, `latex_writeup/`, `refine/round_1/`), with captions in four JSON files; this duplication is error-prone.
- **New numbers go into both copies of the experimental log** (`materials/paper1/` and `work/paper1/raw_materials/`), or factcheck flags them.

## Mistakes and pitfalls

The assistant's own mistakes are listed so a skill can guard against them; each has a rule that follows from it.

| Mistake | Rule |
| --- | --- |
| Rewrote the introduction's opening sentence during a citation fix, and the new wording was wrong | Edits made while fixing citations get the same check as LLM output |
| No backup of the corpus before the accidental deletion | Back up outside the project; never delete without looking |
| Edited headline numbers (11.5×, not the expected \~18×) before the user had seen them | Show changed headline numbers first and wait for a decision |
| Claimed a second `refine` round restarts from `latex_writeup/` | Check claims about the tool against its code. (A new round now takes class files, bibliography and figures from the previous round, `c816f18`; before that they came from `latex_writeup/`.) |
| Added the AFGL citation from LBLRTM source comments, without reading the report | Cite only what was read |
| Took "Curtis–Godson" from code comments into the paper | Wording from code comments needs the same scrutiny as LLM wording |
| Pushed when the user had only said "commit" | Commit or push only when asked |

Other pitfalls:

- **`.env`** lives outside the repo behind a symlink; stock code printed the Semantic Scholar key. A secret scan flagged "disk-integrated" as an `sk-` key (false positive).
- **`.gitignore`:** an unanchored `openjournal.cls` also hid the template copy.
- **LaTeX:** `compile_latex` strips `TEXINPUTS`, so class files must sit in the work directory; `aasjournal.bst` ignores `eid`; stale `.aux` files cause spurious warnings.
- **The OJAp website** needs JavaScript; the user downloaded the author guide by hand.

## Recommendations for the tool

Five of the eleven are done (#2, #4, #6, #9, #11) and #3 is partly done; the rest are open, in rough priority order.

| # | Recommendation | Why | Status |
| --- | --- | --- | --- |
| 1 | **Feed the writer passages, not abstracts:** before `write`, search the corpus for each planned claim and pass the relevant passages | Prevents unsupported claims instead of catching them afterwards | In progress, see `design/01-passages-for-the-writer.md`. Offline tests against the first full citecheck: 8 of the 12 bad citations were the authors' own numbers or versions put in a citation, and outline-based passage search beat chance only modestly. Stage A built: per-section citation candidates fixed (must-cites were never placed), a writer rule on numbers in citations, and citecheck's "Numbers not in the cited paper" (catches 7 of the 8). Decided: fetch full texts for the whole library before `write`; stage B (claim-free summaries) approved. Stage A trial (2026-12-07, 2 drafts per arm): own-number/version errors 6, 5 → 2, 2; overreach unchanged. Stage B trial (writer notes): no further gain |
| 2 | **Fail loudly:** an HTTP error in a sub-step is a failure, not "no issues found"; write progress to a file | Refine's 413s passed silently; logs were buffered | Done (`79cc0b3`): sub-step failures are errors, steps exit 3 and write `logs/<time>_<step>.status.json`; output is line-buffered. The 413 itself is fixed (`a777beb`): BizRouter requests are kept under 8 MB by shrinking images |
| 3 | **One source of truth per artifact:** reference materials, figures, captions and bibliography from one place; at least, copy each new round from the previous round | Every fix had to be made in up to four places | Partly done (`c816f18`): a new refine round builds from the previous round's `.bib`, classes and figures. Figures and captions are still copied into `raw_materials/` and `latex_writeup/` |
| 4 | **Outline knows about user figures** | It planned to redraw all 14 | Done: the outline gets the registered user figures and must place each in `section_plan` without replanning it; a warning lists any planned figure or unplaced user figure. A live run on Paper I's materials planned 0 figures and placed all 14 |
| 5 | **Refine guard:** diff against input, list each added sentence with numbers, citations or claims; auto-run factcheck and citecheck on changes | Refine added \~10 unsupported claims | Not started |
| 6 | **A different model reviews** than the one that wrote | "So the reviewer isn't checking its own work" | Done: refine's peer and formatting reviews use `review_model` (`config.json` or `--review-model`), warning when it equals the reflection model. `work/paper1/config.json` sets `openai/gpt-5.5`; a live peer and formatting review with it worked. `anthropic/claude-opus-5.5` refuses the whole paper (`finish_reason: content_filter`), now a clear, non-retried error |
| 7 | **Missing-citation check:** sentences naming a dataset, model or code (AFGL, ERA5, HITRAN) without a citation | citecheck only sees citations that exist | Not started |
| 8 | **Corpus safety net:** backup outside the project, never delete, record Datalab cost per paper | The deletion cost hours and money | In progress |
| 9 | **Fix the OJAp guidelines** (`tabular`, not `deluxetable`) and clear the page before the bibliography | `deluxetable` draws rules through rows under `openjournal.cls` | Done |
| 10 | **Cap routed excerpts and retest,** or drop routed mode | Routed mode was slower and costlier than full reads | Not started |
| 11 | **Push the local fork commits** `cd71f56`, `d007851` | They held figure verification and quote-matching fixes | Done |

## Skill candidates

Nine procedures were performed more than once and are ready to package as agent skills; S3 is the core loop and the best first one to build. The full specs are in section 11 of the retrospective.

| Skill | Trigger | Steps | Guardrails |
| --- | --- | --- | --- |
| **S1 `paper-materials-from-draft`** | "Turn my draft or notes into paper-orchestra materials" | Convert draft to `experimental_log.md`; strip planning notes and paths; write `idea.md` with a must-not list; new numbers in `facts_*.md` with `[src: file:line]` tags for approval in a doc; merge by script; register figures via `figures.json` with verification values from each script's JSON; write `setup_workdir.sh` | Every number tagged until approved; compare only against current reports; park inconsistencies in `TODO.md` |
| **S2 `must-cite-from-ads`** | "These papers must be cited" | Resolve to ADS bibcodes, mark `intro` or `body`; non-ADS items in `must_cite.bib`; prefer refereed versions over meeting abstracts | ADS exports can be wrong (title typos, concatenated DOIs): check the BibTeX |
| **S3 `step-runner-review-gate`** (built) | Running any paper-orchestra step | Run; commit raw output "(as generated)"; diff against input and materials; list every new number, citation, equation and claim with its source; hand-fix and commit separately; factcheck and citecheck; user approval before the next step | Never the one-shot CLI; keep untouched output beside the checked version; reviewer agent uses a different model and does not rewrite |
| **S4 `fetch-fulltexts-publisher-only`** | citecheck reports papers without full text | Publisher EPUB then PDF by DOI; write `MISSING.md`; ask the user to download; identify each supplied file; ingest (EPUB locally, PDF via Datalab); mark unobtainable name-only citations author-checked | Never automate past bot protection; never commit copyrighted files; back up the corpus |
| **S5 `citecheck-loop`** | New or edited citations, or before submission | Control run with a planted false citation; `--mode full`; triage; `--propose-fixes`, review, `citefix --apply`; log every edit; fresh full run after the last LLM step. Routine runs use `citecheck_model` (Gemini 4 Hydrogen since 2026-12-11); the final run before submission uses `--model google/gemini-4-neon --fresh` | The model proposes, the human disposes; `names_only` passes only when the sentence just names the work |
| **S6 `factcheck-and-figure-numbers`** | After `write`, `refine`, or a hand edit that adds numbers | Run factcheck; source, confirm or remove each flagged number; figure numbers must match the script's JSON | Update every copy and caption when a figure changes |
| **S7 `post-refine-audit`** | `refine` finished | Keep raw output; classify each addition as kept, corrected or reverted with sources; check equations against code; check the formatting review ran; write `refine_review.md`; fresh citecheck | Reviewer scores mean little (8.0 → 8.0 with \~10 unsupported additions) |
| **S8 `numbers-update-from-reruns`** | Benchmarks or analyses rerun after the draft exists | Back up results; rerun; table of old vs new; update the log first, then draft, figures, captions; factcheck, citecheck from cache | Ask before changing headline numbers; show the user the result first |
| **S9 `paper-build-hygiene`** | Committing a draft | Track class, style, `.bst`, `.bib` and figures beside the `.tex`; anchor `.gitignore`; build from a fresh `git archive` export; check undefined references and overfull boxes | — |

## Interactive web front end

All session the user read step output, asked "is this right?", said "go" and supplied files, in a terminal, with results scattered across Markdown, JSON, PDFs and git diffs. A page could turn each review gate into a place to work.

(A layout sketch of the page, three panes plus an agent panel and inbox, is in the Claude Doc linked at the top.)

The review pane is the centre; the rail picks the step, the evidence pane explains a highlighted sentence, and the agent panel posts into the review pane.

**Behaviours taken straight from this session:**

- **Nothing silent:** sub-step errors such as the 413s show as failures on the rail.
- **No apply without approval:** model-proposed fixes are suggestions with a recheck verdict; applying one is a click, logged as tool-applied or manual.
- **A ledger of numbers:** every number links to its source; a rerun marks dependent sentences and figures stale and offers a batch update.
- **Costs before running:** model, expected calls, Datalab pages.
- **A corpus view:** what is ingested and how, node-id fingerprint, backup status, a hard-delete guard.
- **Reproducibility:** "build from a clean checkout" as a button.

**How it could be built:** `run_steps.py` commands become jobs, each writing a JSON status file (input hashes, outputs, model, cost, errors) so the page can show staleness and failures. The agent is Claude Code or the Agent SDK with tools for each command, the papertrail MCP server and git; the reviewer is a second agent with read-only tools and a different model. papertrail's web reader serves the evidence pane. A first version can be read-mostly (rail, diff, evidence), with approvals sent to the agent as messages.

## Open items, commands and paths

### Open items

- [ ] Zenodo DOIs for the code and the results archive (paper placeholder "DOI to be added")
- [ ] Wallace 2011 line widths (×1.04–1.05): keep out, or state how
- [ ] Read the AFGL report (Anderson et al. 1986) under the reading rule; DTIC refuses scripts, so the user downloads it (check whether `afgl_paper/` already holds it)
- [ ] Rerun the GPU gradient-timing benchmark (`TODO.md`)
- [x] Rebuild the Overleaf zip: superseded by the git sync (`.overleaf-tools/sync.sh`, `15cf53a`)
- [ ] Check the current draft against the formatting review run on the 2026-11-27 PDF: "Section 7.0.0.0" and "Section 3.0.0.0" references (`\label` in an unnumbered `\paragraph`), abstract ~280 words (limit 250), orphaned heading 2.3, overlapping tick labels in Figs. 7 and 11, a clipped x label in Fig. 4, table headers without units
- [ ] The user deletes the empty `refs_corpus/kb.sqlite`
- [ ] Full texts for the 27 library papers the corpus lacks. `fulltexts` ran on 2026-12-06: 13 were fetched (7 publisher EPUBs, 2 publisher PDFs, 4 arXiv-only PDFs, all checked) and wait to be converted; 14 need a hand download. Hand downloads go through papertrail's inbox (branch `inbox`): the web page (`papertrail inbox serve --wanted work/paper1/wanted_fulltexts.json`, over `ssh -L 8020:127.0.0.1:8020` when remote) or the terminal (`inbox list`, `inbox add <files>` after `scp`, `inbox convert`). arXiv only for arXiv-only papers; converting more than 30 asks first. Carbonyl (a terminal Chromium, Docker image `fathyb/carbonyl`) was tried for remote downloads and saved no files. Kjærsgaard 2021 (arXiv) may be earlier work of the TAU paper (Kjærsgaard 2023, in the corpus); JAX has no ADS record or DOI
- [ ] Tool recommendations and skills above

### Commands (as used)

```bash
PY=/home/jjlee/miniforge3/envs/paper_orchestra/bin/python
PO=paper-orchestra/run_steps.py
bash materials/paper1/setup_workdir.sh              # init + add-figure for each figure + status
$PY $PO outline    --workdir work/paper1
$PY $PO literature --workdir work/paper1
$PY $PO write      --workdir work/paper1
$PY $PO refine     --workdir work/paper1 --rounds 1 [--from-tex FILE]
$PY $PO factcheck  --workdir work/paper1 [--tex FILE]
$PY $PO citecheck  --workdir work/paper1 --mode full [--fresh] [--keys K1 K2 --label L] [--propose-fixes] [--report-only] [--tex FILE]
$PY $PO citefix    --workdir work/paper1 --apply ID1 ID2          # space-separated
$PY $PO status     --workdir work/paper1
papertrail ingest-epub|ingest-pdf FILE --corpus refs_corpus --doc-id BIBCODE --fulltext-source publisher_epub|publisher_pdf [--mode accurate]
papertrail ingest-json DATALAB_OR_MARKER.json --corpus refs_corpus --doc-id BIBCODE --fulltext-source publisher_pdf   # existing conversion, no Datalab call
papertrail serve --corpus refs_corpus
```

Run from `/home/jjlee/work/tellurix_paper1`.

### Where things are

| Path (under `/home/jjlee/work/tellurix_paper1`) | What |
| --- | --- |
| `paper-orchestra/paper-orchestra-experience.md` | The full retrospective this doc is built from |
| `materials/paper1/` | Human-curated inputs: experimental log, `idea.md`, `figures/` + `figures.json`, `must_cite.*`, template, `setup_workdir.sh`, `merge_facts.py`, `cut_text/` |
| `work/paper1/` | Pipeline work directory: `config.json`, `state.json`, `outline.json`, `literature_agent_output/`, `latex_writeup/`, `refine/round_1/`, `history/` |
| `work/paper1/refine/round_1/final_refined_paper.tex` | The current paper; `*.orig_refine.tex` is refine's untouched output, `refine_review.md` its audit |
| `work/paper1/citation_edits.md` | Every citation edit, tool-applied or manual, with recheck verdicts |
| `work/paper1/citecheck_*.json` | Cache, author-checked list, controls |
| `refs_corpus/` | papertrail corpus: `sources/` (git-ignored full texts), `data/kb.sqlite`, `summaries/`, `MISSING.md` |
| `paper-orchestra/` | The fork (own git repo, branch `astro-bizrouter-ads`) |
| `papertrail/` | The user's papertrail checkout (own venv) |
| `/home/jjlee/work/lblrtm` | Code repo (tellurix); figure scripts in `paper/figures/` |
