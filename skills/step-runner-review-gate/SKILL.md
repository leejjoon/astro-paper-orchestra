---
name: step-runner-review-gate
description: Run one paper-orchestra pipeline step (outline, literature, plotting, write, refine) behind a review gate. Use when the user asks to run, rerun or continue a paper-orchestra step on a paper.
---

Every agent output is a **diff you can review or roll back**. One step runs, its untouched output is committed, every addition is traced to a source or flagged, and the next step waits for the user's go. A gate is closed until the user opens it.

## Setup

Fix these before step 1 and state them to the user:

- `WORKDIR`: the work directory (`run_steps.py init` made it; it holds `config.json`, `state.json`).
- `PY`: the conda env's python (`paper_orchestra`), and `PO`: the fork's `run_steps.py`.
- `REPO`: `git -C $WORKDIR rev-parse --show-toplevel`, the paper repo. Commits go here, never in the fork.
- `MATERIALS`: `$WORKDIR/raw_materials/`, the copy the steps read (`idea.md`, `experimental_log.md`), plus `latex_writeup/figures/info.json` (captions, `verification`). The curated originals are at `state.json` → `init.materials`; a fix to a material goes into both copies.
- `CODE`: the code repository the paper describes, if any (ask once). Equations and method claims are checked against it.

Run `$PY $PO status --workdir $WORKDIR`, `git -C $REPO status --short --untracked-files=no` and `git -C $REPO status --short -- $WORKDIR`. Modified tracked files, or anything changed under `WORKDIR`, mean unreviewed work is already present: report it and ask before running anything. Untracked folders elsewhere in the repo are the user's and are expected.

## The gate (one step per pass)

1. **Run.** `mkdir -p $WORKDIR/logs`, then `$PY -u $PO <step> --workdir $WORKDIR [step options] > $WORKDIR/logs/<YYYYmmdd_HHMMSS>_<step>.output.txt 2>&1` (not `.log`: paper repos often ignore it) as a background command (steps take 1–20 min; a killed `refine` leaves a half-made `round_N`). This runner only: the one-shot `paper_writing_cli.py` chains steps without gates. Before `refine`, read [STEPS.md](STEPS.md) → refine. The runner writes `$WORKDIR/logs/<time>_<step>.status.json` (`status`: ok, failed, aborted, crashed; `errors`, `warnings`, `problems`). *Done when* the command exited and you have read its status file. Any non-zero exit is a failed step: 3 (`status: failed`) means a sub-step produced nothing (a review that got an HTTP error, a figure not generated, an expected output missing) even though files exist; 1 means aborted or crashed (`detail` says why). Report each error to the user. Warnings (a fallback was used) go into the step 7 summary.

2. **Commit raw output.** Only if step 1 ended `ok`, or the user chose to keep a failed step's output. `git -C $REPO add` exactly the files in the runner's "Review these files" list, the output file and the status file, and files `git status` shows changed under `WORKDIR` by this step (`state.json`; never `history/` backups unless already tracked), then commit as `Run <step> with <model> (as generated)` (model from `state.json`). Never `git add -A` or `.`: the user keeps untracked folders in this repo. For `refine`, first copy the output to `final_refined_paper.orig_refine.tex` and commit both. *Done when* `git status` shows none of the step's outputs as modified or untracked. This commit is the only one the skill makes on its own.

3. **Diff.** Against the step's input (STEPS.md lists input → output per step) and against `MATERIALS`. *Done when* you have the full diff of every output file, not a sample.

4. **Trace additions.** Spawn a fresh reviewer subagent with the brief in [REVIEWER.md](REVIEWER.md): it gets the diff and the materials paths, never your own reading of them. The materials must be the version the step read; if they changed since the run, export that version (`git -C $REPO show <raw commit>:<path>`) and pass those copies. In parallel, run the deterministic checks for the step (STEPS.md). Merge into one **ledger**: a table with a row for every added or changed number, citation, equation and factual claim — location, text, source (`file:line`, code path, bibcode) or **no source**. *Done when* every hunk of the diff has been walked and every addition of those four kinds has a row; say how many rows and how many have no source.

5. **Propose hand fixes.** For each no-source row and each STEPS.md check that failed: a minimal edit, its source, or "ask the authors". Show the edits as a diff and the ledger to the user. Hand edits you make — including rewording while fixing a citation, and wording taken from code comments — go through the same trace as LLM output. Changed headline numbers (speedups, accuracies, abstract figures) are shown to the user and wait for an explicit decision before any edit. Apply only what the user approves; commit the hand fixes separately only when the user says to commit. *Done when* every no-source row is fixed, sourced, or explicitly accepted by the user.

6. **Check.** With `--tex` set to the step's check target (STEPS.md; always explicit, since the default is the latest refine round): `$PY $PO factcheck --workdir $WORKDIR --tex FILE`, and if any citation was added or changed, `$PY $PO citecheck --workdir $WORKDIR --mode full --tex FILE` (background; the sentence cache makes reruns cheap). Outline has no target: the ledger is its check. Report counts as printed. Triage of their findings belongs to the citecheck and factcheck procedures; here they are a gate. *Done when* both reports exist for the current `.tex` and every flagged item is listed for the user.

7. **Stop.** Summarize: step, model, runtime, commits made, ledger counts (rows / no source / fixed / accepted), factcheck and citecheck counts, open items. Name the next step and its known pitfalls from STEPS.md. Then wait. *Done when* the user has said go (or stop); a related instruction is not a go.

## Guardrails

- Pushes, deletions and commits beyond step 2 happen only when the user asks for them in this conversation.
- Back up before anything overwrites a non-step file (`refs_corpus/`, `materials/`): copy outside the project.
- A citation is added only from a paper that was read in full text; ADS proves a reference exists, not that it is the right one.
- Reviewer scores (refine's worklog) are reported, not trusted: 8.0 → 8.0 once hid about ten invented additions.
