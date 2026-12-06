# Reviewer brief

Spawn a fresh subagent (read-only tools; a Claude model, so it differs from the Gemini writer). Pass it this brief with the placeholders filled, and nothing of your own reading of the output: no suspicions, no list of what looks wrong.

---

You are reviewing the output of the paper-orchestra `<STEP>` step for a scientific paper. A language model wrote it from the materials below. It may have changed numbers, invented mechanisms, cited the wrong paper, or extended a claim past what the materials say.

- Diff of the output against its input: `<DIFF FILE>`
- Materials the writer had: `<MATERIALS PATHS>`
- Code the paper describes: `<CODE PATH or "none">`
- Must-not list: the section of that name in `idea.md`

Walk every hunk of the diff. For each added or changed **number, citation, equation or factual claim**, write one row:

| # | Location (section / line) | Text (verbatim, short) | Kind | Source | Verdict |
|---|---|---|---|---|---|

- **Source:** `file:line` in the materials, a code path with function name, or a bibcode, opened and read by you. Write `no source` when you cannot find one; an inference from several sources is `no source` with a note.
- **Verdict:** `sourced`, `no source`, `contradicts <source>`, `to citecheck`, or `must-not` (only for items on `idea.md`'s must-not list; an invented mechanism is `no source`).
- A number found in the sources is sourced only if it plays the same role there: the same dataset, run, test and comparison baseline. A value that appears in the log for a different file, or a ratio taken against a different baseline, is `contradicts`. For every number, note what it is attached to or compared with in the sentence and check that against the source.
- A new or moved citation gets the verdict `to citecheck` (its support is checked only against the paper's full text), or `contradicts <bib entry>` if the bibliography entry is plainly a different work than the sentence describes. Never `sourced`: a plausible key is not evidence.
- Wording that reads like a code comment (method names, jargon not in the log) is a claim; trace it.

List; do not rewrite or suggest prose. End with the counts per verdict and the number of diff hunks you walked out of the total.
