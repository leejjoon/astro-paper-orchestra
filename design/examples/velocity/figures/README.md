# Review an author plot against the manuscript

The [plot](velocity.pdf) compares the target with a stable star in panel (a).
Panel (b) subtracts the comparison shift. The [plotting script](plot_velocity.py)
reads the [observing log](../raw_materials/experimental_log.md), skips superseded
rows and writes both the PDF and [the plotted points](values.json). The
[short draft](draft.tex) is an offline control for figure references.

## Reproduce the example

Run from the repository root with the application dependencies installed.
The author runs the Matplotlib script. Registration only copies the outputs,
inputs and script. None of the commands call a model.

```sh
v=design/examples/velocity
w=$(mktemp -d)
python run_steps.py init --workdir "$w" --template "$v/template" --materials "$v/raw_materials" --cutoff 2026-01
cp "$v/outline.json" "$w/outline.json"
cp "$v/figures/draft.tex" "$w/latex_writeup/raw_draft_paper.tex"
python "$v/figures/plot_velocity.py" "$w/raw_materials/experimental_log.md" "$w/plot"
caption=$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))[0]["caption"])' "$v/template/figures/info.json")
python run_steps.py add-figure --workdir "$w" --file "$w/plot/velocity.pdf" \
    --caption "$caption" --values "$w/plot/values.json" \
    --data "$w/raw_materials/experimental_log.md" --script "$v/figures/plot_velocity.py" \
    --provenance "Synthetic two-night comparison"
python run_steps.py review-figures --workdir "$w"
python run_steps.py factcheck --workdir "$w"
```

Read `$w/figure-review.md` and `$w/figure-review.json`. Expect one placement,
one label and three references, with no discrepancies. Run `review-figures`
before writing to inspect the registration and outline, or use `--tex` to
select a draft. The default is the latest refined draft, then the initial one.
Review findings are advisory. Missing required inputs cause a command failure.

With pdfLaTeX available, compile the example twice to resolve references.
The second pass should show Figure 1(a) twice and Figure 1(b) once. Keep
the label after the caption so it refers to the figure counter.

```sh
(
    cd "$w/latex_writeup" || exit 1
    pdflatex -no-shell-escape -halt-on-error raw_draft_paper.tex &&
    pdflatex -no-shell-escape -halt-on-error raw_draft_paper.tex
)
```

## What the evidence supports

- **Caption.** The registered text says that bars show standard errors. The
  review compares the draft wording after folding whitespace. It looks for
  the registered units, conventions and panel letters in the caption.
- **Data.** The target in panel (a) is +7.30 ± 0.20 m/s. Reading the nearest
  upper tick by eye gives +7.40 m/s. Change only `+7.30` to `+7.40` on line
  11 of the workspace draft and repeat `review-figures`. The number is absent
  from panel (a), even if a tick label supplies it to a general text search.
  A comparison with panel (b) also fails. The panel check uses only points
  in the referenced panel. The general `factcheck` and `review-draft` commands
  pool evidence across sources.
- **Image.** Inspect the PDF to check marker shapes, overlap, clipping and
  visual interpretations. Review compares text and values without interpreting
  pixels or certifying the script's calculation.

## Replace one calibration

Keep the registered filename. Use `--name velocity.pdf` if the input filename
changes. Rerun the plot script and the same `add-figure` command with the
complete set of inputs. Omitted optional inputs are cleared so a new image
cannot silently inherit old values. The filename identifies the logical
figure. The registration revision covers the image, caption, notes and
input hashes. The outline's figure evidence ID continues to identify only
the filename and caption.

The replacement test changes +7.30 to +7.20 m/s in the log and updates
the corrected shift from −0.20 to −0.30 m/s. It regenerates the plot, adds
a caption note and runs review again. Expect the old caption and target lines
11 and 13 to need correction. The comparison on line 12 and an unrelated
registered figure stay unchanged.

```sh
python -m unittest discover -s tests -p test_figure_review.py
```

The prior image and index are in `history/add-figure_*/latex_writeup/figures/`.
The report lists the previous caption, changed inputs and current references.
Review affected lines, rerun `materials` and `review-outline` for changed evidence,
then repeat `factcheck` and `review-draft`. Rebuild the PDF after editing.
Registration leaves the draft and existing refinement rounds intact. If the
draft has a different image or registration, the numerical checks skip the
old caption, verification note, PDF text and panel values. This applies even
to a plot registered without `--values`. Rebuild from the updated inputs or
use `--tex` to inspect a draft with its own adjacent `figures/` directory.

## Input format and scope

The image and `--caption` are required. Supply `--provenance` for an origin
note, `--data` for a source file, `--script` for the script and `--values` for
panel checks. Each optional file is copied to `figure_sources/<sha256>`.
The index stores its original basename and digest. Keep this directory with
the workspace. Inputs directly in `raw_materials/` are also checked against
their current copies. Changes to external files require a new registration.
Only supply files suitable for archiving. The writer's figure list uses the
filename and caption. Source snapshots are outside the manuscript folder.

Use a lowercase letter per panel in `--values`. Give each panel a unit from
[the numerical checker](../../../../utils/physical.py), a convention, and a list
of points. Each point has a sample label, a signed decimal value and a
nonnegative symmetric uncertainty, all strings. Use one panel for an
undivided plot. Other data layouts can be archived with `--data` for manual review.

The checker reads literal `figure` or `figure*` environments with
`\includegraphics{figures/name.pdf}` or `\plotone`, a caption and a label.
For automatic checks, place one reference and its claim on one source line,
using e.g. `\ref{fig:velocity}(a)`. Write the sample after the measurement
as in `+7.30 ± 0.20 m/s for Target`. Other wording may match a number
without checking the sample. Keep distinct plots in separate floats.
Review macros, multi-file documents, multiple references per line and
prose that omits references manually. A LaTeX build remains the final
check of typesetting and cross-reference resolution.
