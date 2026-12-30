# Per-step notes

Input → output for the diff (gate step 3), the deterministic checks that run beside the reviewer (gate step 4), and the pitfalls seen on earlier papers. Paths are relative to `WORKDIR`.

## outline

- **Input → output:** `raw_materials/` + `latex_writeup/template_skeleton.tex` → `outline.json`. There is no prior output to diff; review the whole file against the materials.
- **Checks:**
  - Register the authors' figures (`add-figure`) before `outline`: the outline is told about them and asked to plan none of them again and to place each one in `section_plan`. The status file warns about any planned figure (`outline: plotting_plan`) and any user figure not placed (`outline: section_plan`); check each, since a planned figure may still be a redraw under another name.
  - `intro_related_work_plan`: subsections that would become a separate Related Work section the paper does not want.
  - Every number in `section_plan` summaries (speedups, agreement percentages, ranges) against the log. Ranges must be the exact ones, not "e.g.".
  - Descriptions of the method's relation to other codes ("builds upon", "ports") against `idea.md`.

## literature

- **Input → output:** `outline.json` → `literature_agent_output/` (`references.bib`, `citation_map.json`, `updated_template.tex`), copied to `latex_writeup/template.tex` and `latex_writeup/references.bib`. Diff `template.tex` against the skeleton.
- **Checks:**
  - Every must-cite (`raw_materials/must_cite.txt`, `must_cite.bib`) is in `references.bib`.
  - Each cited paper is the right paper, not just an existing one: title and venue against what the sentence needs (the JAX citation once resolved to JAX, M.D., a molecular-dynamics package).
  - Off-topic asides and their citations; introduction length against the target.
  - Text cut at the user's request is saved under the materials (`cut_text/`), not discarded.
- **Next:** papers newly cited need full texts in the corpus before citecheck can read them.

## plotting

- **Input → output:** `outline.json` `plotting_plan` → `plotting_output/`, figures registered with `source: "plotting_agent"`.
- **Checks:** every plotted value against the data in the materials; a generated figure never replaces a user figure. Skip the step when the authors supply all figures.

## write

- **Input → output:** `latex_writeup/template.tex` + `outline.json` (or `literature_agent_output/outline_v1.json`) + materials → `latex_writeup/raw_draft_paper.tex` (+ `.pdf`). Diff against `template.tex`; the introduction from `literature` should survive unchanged.
- **Checks:**
  - The PDF compiled; read `raw_draft_paper.log` for errors (brackets inside `\citep[...]`, Markdown backticks).
  - Every item on `idea.md`'s must-not list (source line references, script names, repository paths).
  - Numbers read off figure images: any value that appears only in a figure must match the figure script's JSON output (the `verification` field in `info.json`), not the image.
  - Newly cited keys (in the draft, not in the literature step's map) are listed for full-text fetching.

## refine

- **Before running:**
  - `refine` takes the latest round's `final_refined_paper.tex` (or `--from-tex FILE`) and copies class files, `.bib` and `figures/` from that file's own folder, so fixes made in the latest round carry over. Make fixes there, not in `latex_writeup/`: a newer differing file in `latex_writeup/` is only a warning, and the round does not use it. Figure captions live in the `.tex`.
  - One reflection round (`--rounds 1`) per gate.
  - The reviews should use a different model family from the rewrite: `review_model` in `config.json` or `--review-model`. If they don't, the status file has a `refine: review model` warning.
- **Input → output:** `refine/round_N/input_paper.tex` → `refine/round_N/final_refined_paper.tex` + `content_refinement_worklog.json`. Before anything else, copy the output to `final_refined_paper.orig_refine.tex` (gate step 2).
- **Checks:**
  - The formatting review really ran: the status file has no `refine: formatting review` error. If it failed (for example HTTP 413: the page images are shrunk to fit `PAPER_ORCHESTRA_LLM_MAX_REQUEST_MB`, 8 MB by default for BizRouter, but the real limit is unconfirmed), no formatting check was made and the PDF needs a look by eye.
  - Every equation added or changed against `CODE` (a prior term or a precision change the code does not have).
  - Added mechanisms and explanations ("because of out-of-memory", "the time includes …") need a source in the log; refine invents them.
  - Write the ledger with a verdict per addition (kept / corrected / reverted) to `refine/round_N/refine_review.md`.
- **Next:** a fresh full citecheck on the refined draft, not only the cache.

## Check targets (gate step 6, `--tex`)

| Step | `--tex` |
|---|---|
| outline | none: no `.tex` yet |
| literature | `latex_writeup/template.tex` (its `references.bib` sits beside it) |
| plotting | none: check captions and values in the ledger |
| write | `latex_writeup/raw_draft_paper.tex` |
| refine | `refine/round_N/final_refined_paper.tex` |
