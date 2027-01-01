# Does the velocity shift survive a calibration change?

This synthetic, two-night study connects the [author's log](raw_materials/experimental_log.md),
[saved inventory](materials.md) and [reviewed outline](outline.json) to the
[frozen discovery catalog](../literature/catalog.json). All stars, observations and
papers are fictional. The template supplies the caption for outline placement.
The [author figure example](figures/README.md) generates the [two-panel plot](figures/velocity.pdf)
from the same log and checks a short LaTeX draft against the plotted values.
The [first manuscript](writing/README.md) combines that figure with the reviewed
outline, an evidence-linked opening and a measurement table in AASTeX.
The [author review](revisions/README.md) corrects an unsupported planet claim
while preserving an unrelated edit and the original manuscript.

## Scientific review

The provisional fixed calibration gives the target a shift of +7.30 m/s.
The comparison star shifts by +7.50 m/s in the same direction. Subtracting the
comparison leaves −0.20 m/s with a standard error of 0.28 m/s, rounded after
combining independent 0.20 m/s errors in quadrature. The earlier +7.03 m/s
extraction used a faulty mask and is superseded.

The corrected shift is consistent with zero. The comparison suggests instrumental
drift, and the two nights leave stellar variability possible. Neither a planet
discovery nor an exclusion of stellar variability follows from these data.
The author should check the stability of the comparison and the independence
assumption before generalizing.

## Repeat the handoff

Run from the repository root with the application dependencies installed.
The saved outline uses reviewed placements and queries. These commands use
no model, live catalog or credentials.

```sh
v=design/examples/velocity
w=$(mktemp -d)
python run_steps.py init --workdir "$w" --template "$v/template" \
    --materials "$v/raw_materials" --cutoff 2026-01
python run_steps.py materials --workdir "$w"
cp "$v/outline.json" "$w/outline.json"
python run_steps.py review-outline --workdir "$w"
python run_steps.py research --workdir "$w" --mode automatic \
    --frozen design/examples/literature/catalog.json
```

Compare `$w/materials.md` with the saved inventory. Expect four measurements,
one required reference and zero questions. Review `$w/outline-review.md`
beside the outline. Expect zero warnings. Check that Observations identifies
the comparison, Methods explains both calibrations, Results links all four
rows and the caption, and Discussion keeps both possibilities open.

The queries “instrumental drift” and “stellar variability” should yield the
same four eligible papers out of six as the [fixed outline](../literature/outline.json).
Compare `$w/literature_agent_output/reading_list.md` with the
[automatic selection](../literature/expected.json). This checks the handoff
independently of model quality.

## Try a correction or a misleading claim

Make edits in the temporary workspace. Restore the original input before
each independent check.

- Change the unit on line 15 of `$w/raw_materials/experimental_log.md` to
  `m/s or km/s`. Rerun `materials`. The row remains a passage, and the
  inventory asks about its unit. Confirm the unit with the author and edit
  the source. Rerun `materials` and `review-outline`. If a value changes,
  inspect the stale links, recompute dependent results, and update the
  affected bullets and IDs together before repeating the review.
- Change `Passband: optical` to `Passband: unknown`. Compare the question
  with the one produced when the time standard alone is unknown.
- Change only the Results subsection title in `$w/outline.json` to
  “Confirmed discovery of a planet”. Rerun `review-outline`. It should
  succeed with one scientific warning and all links intact. Invalid JSON
  instead fails the command. Check the exit status before reading a report
  that might be left from an earlier run.

Run `python -m unittest discover -s tests -p test_velocity_review.py` for
these checks, altered measurement associations, repeated questions and
omitted alternatives.
