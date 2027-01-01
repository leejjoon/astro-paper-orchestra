# An editable first draft from a two-night observing log

This [issue #8](https://github.com/leejjoon/astro-paper-orchestra/issues/8)
example uses fictional observations and papers. The author supplied the
[AASTeX template](template.tex), including the abstract and a Methods citation.
The [opening](claims.json) links to the aim and to two [literature passages](literature_passages.json).
The [outline](../outline.json) places the records in the manuscript.
The writer leaves the interpretation in Discussion.

## Build the fixed case

Run from the repository root with the application dependencies. For a PDF, install
pdfLaTeX, BibTeX and the LaTeX packages required by the bundled AASTeX class.
These commands use no model, network or credentials.

```bash
set -e
v=design/examples/velocity
d=$v/writing
w=$(mktemp -d)
paper_step() { python run_steps.py "$1" --workdir "$w" "${@:2}"; }
paper_step init --materials "$v/raw_materials" --cutoff 2026-01
cp "$d/template.tex" "$w/latex_writeup/template.tex"
cp "$d/literature_passages.json" "$w/raw_materials/"
cp "$v/outline.json" "$w/outline.json"
caption=$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))[0]["caption"])' "$v/template/figures/info.json")
paper_step add-figure --file "$v/figures/velocity.pdf" --caption "$caption" \
    --values "$v/figures/values.json" --data "$w/raw_materials/experimental_log.md"
paper_step materials
paper_step review-outline
paper_step research --mode library-only
paper_step literature --claims "$d/claims.json" --no-compile
paper_step write --from-outline
paper_step review-figures
echo "$w/latex_writeup"
```

Review the reading list and opening before writing your own paper. For a
passage-based opening, edit the sentences in the saved claims and rerun
`literature --claims` with that file. For an ordinary literature run,
edit the opening in `latex_writeup/template.tex`. Both writer modes check
the preamble, opening, bibliography commands, cited keys and figure placements
before replacing an existing draft. Rejected candidates are saved under
`history/rejected_write_*`. A new write backs up the previous draft and PDF.

## How to read the draft

Open `latex_writeup/raw_draft_paper.tex` and its PDF. In Results, compare
the table with log lines 15–17 and Figure 1. Both fixed estimates are
provisional. The target shifts by +7.30 ± 0.20 m/s and the comparison by
+7.50 ± 0.20 m/s. The corrected target shifts by −0.20 ± 0.28 m/s. These are
standard errors. Check the assumption of independent errors and the stability
of the comparison. The discarded +7.03 m/s extraction stays in the log.
The measured residual is consistent with zero. Stellar variability remains possible.

The offline writer needs one `% ORCHESTRA` line inside each planned body
section, with plain section titles in outline order. It keeps other template
text intact. It takes measurement values, units, status and uncertainties
from the linked rows, skips superseded rows, and uses the registered filename
and LaTeX caption for each linked author plot. Source IDs appear in comments.
Use unique figure stems and simple filenames. Use only trusted templates,
captions and local TeX inputs. Disabling shell escape does not sandbox TeX.

A prose bullet must repeat its source passage verbatim. This can leave
imperative sentences from the observing log in Methods. Edit them for publication.
Questions, unsupported paraphrases, derived claims and stale links go to
the write warnings. Inspect `logs/*_write.status.json` for missing observations
and `raw_draft_paper_review.md` for numerical findings and citations.
Check both reports even when the build succeeds. To generate prose with the
configured model instead, omit `--from-outline`. That sends inputs to a model
and can incur charges.

If a build fails, the CLI exits with code 3 and keeps the editable TeX.
Check `raw_draft_paper.build.log` for the failed command, missing package
or unresolved reference. Verify both tool names are on PATH. Repair the
template or inputs and repeat the write, or compile your edited TeX directly.
The build uses fresh auxiliary files. A failed run leaves no old PDF beside
the new draft.

## Repeat with generated inputs

Keep the first workspace. Repeat the commands in a fresh workspace, replacing
the figure registration and research commands with the following at their
respective steps.

```bash
python "$v/figures/plot_velocity.py" "$w/raw_materials/experimental_log.md" "$w/plot"
paper_step add-figure --file "$w/plot/velocity.pdf" --caption "$caption" \
    --values "$w/plot/values.json" --data "$w/raw_materials/experimental_log.md"
# After reviewing the outline
paper_step research --mode automatic --frozen design/examples/literature/catalog.json
```

In the offline trial the eligible library grew from two papers to four of
six. The regenerated PDF plot and values matched the fixed files byte for
byte. Both builds produced identical TeX and extracted PDF text, including
Figure 1, Table 1 and both citation keys. Three citation occurrences still
need independent verification. The opening passage links alone cannot verify
the full papers. The synthetic BibTeX entries lack journal fields, so BibTeX
warns and the references are incomplete. The outline review also flags the
abstract because the author supplied it separately.

Run `python -m unittest discover -s tests -p test_writing.py -v` for controlled
model replies through the real outline, literature and writer code. These
are regression tests and do not measure a live model's accuracy.

| Where introduced | Controlled change | What happened |
| --- | --- | --- |
| Observing log | Unknown passband | The inventory asked for the missing information. The draft omitted the field. |
| Outline | A confirmed planet in Discussion | Outline review flagged the claim. The offline writer withheld the unsupported prose. |
| Literature | Author revised the opening question | The revised sentence survived assembly. |
| Body writer | +71.83 m/s in place of +7.30 m/s | Draft review flagged the new value for the author. |
| Build | Deleted label still present in an old auxiliary file | The fresh build failed and withheld the PDF. |
