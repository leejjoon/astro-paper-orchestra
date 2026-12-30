# Review the evidence for the opening sections

A calibration paper can explain how a reference spectrum tracks drift.
The measured velocity and reduction software belong to the author's
experimental log. The [synthetic example](examples/grounded-literature/)
keeps those statements on separate lines. Each sentence has its own
evidence IDs, and only literature sentences receive citations.

## Run the example offline

From the repository root, use the normal Paper Orchestra Python environment.
The example uses invented studies, a saved outline and a saved proposal.
It needs no model, catalog, TeX installation or credentials.

```bash
example=design/examples/grounded-literature
work=$(mktemp -d)
python run_steps.py init --workdir "$work" --materials "$example/raw_materials" --cutoff 2026-01
cp design/examples/literature/outline.json "$work/outline.json"
python run_steps.py research --workdir "$work" --mode library-only
cat "$work/literature_agent_output/reading_list.md"
python run_steps.py literature --workdir "$work" --claims "$example/claims.json" --no-compile
cat "$work/literature_agent_output/literature_claims.md"
python run_steps.py review-draft --workdir "$work" --tex "$work/latex_writeup/template.tex"
cat "$work/latex_writeup/template_review.md"
```

Read the calibration sentence in `latex_writeup/template.tex`. It cites
`Calibration`. The sentences containing `+6.2 m/s` and `DriftTool v3.4.1`
point to separate log lines in the review and carry no literature citation.
Related Work discusses the limitation of the calibration, the possibility
of starspots and the difficulty of distinguishing the two explanations.
The bibliography in `latex_writeup/references.bib` comes from the reviewed
library and includes eligible papers available for later sections.

The combined review shows seven opening claims with their sources. It
marks the four citations incomplete because this example has no saved
full-text check. Review the permission and note for each paper alongside
the cited passages. An approved paper may still support only part of a
sentence.

## Use your own passages

1. Run [research and review](literature-research.md). Inspect the reading
   list and approve the papers you intend to make available. The manuscript
   author is responsible for verifying each excerpt against its source.
2. Add [literature_passages.json](examples/grounded-literature/raw_materials/literature_passages.json)
   to the workspace's `raw_materials/` directory. Supply a `passages` array.
   Give each excerpt a unique `ref-` ID, the reading list's exact citation
   `key`, a `location` such as a page and paragraph, the verbatim `text`
   and a `role`. Use `context`, `method` or `result` for supporting material.
   Use `alternative`, `limitation` or `gap` for passages that must remain
   visible. Choose a new ID when replacing an excerpt.
3. Run `python run_steps.py literature --workdir "$work"` to request claims
   from the configured model. Use only excerpts suitable for that provider.
   The model receives the opening plan, guidelines, eligible excerpts, required
   keys and indexed author passages. Pending, excluded and body-only papers
   are unavailable as references for the opening. The application makes
   no catalog requests during this step.
4. Review `literature_agent_output/literature_claims.md` alongside the original
   sources. The JSON report links each proposed sentence to IDs, source
   locations, excerpts and the generated template line when accepted.
   Confirm that each citation supports the wording and that qualifications
   and alternative interpretations are still present.

The file enables passage-based drafting for the local step runner. Existing
projects without this file keep their original literature workflow. All
bundled templates have paired INTRODUCTION and RELATED WORK comment
markers. Custom templates need those same markers and support for `\citep`.
Use `--no-compile` to generate just the source files and review.

## Correct a draft

Edit `literature_agent_output/literature_draft.json` using the
[example format](examples/grounded-literature/claims.json). Each entry is a
single plain sentence ending in punctuation. Use `kind` equal to `author`
with `p-` IDs from the [materials inventory](07-outline-evidence.md), or
`literature` with `ref-` IDs from the collection. The application derives
citation keys and renders LaTeX locally. Leave the evidence list empty to
flag an unsupported proposal.

```bash
python run_steps.py literature --workdir "$work" \
  --claims "$work/literature_agent_output/literature_draft.json" --no-compile
```

For a negative control, change the calibration sentence to “The reference
spectrum measured +6.2 m/s with DriftTool v3.4.1.” Keep its `ref-drift` link.
The command exits with code 3 and records both missing literals. The prior
template and bibliography stay intact. Restore the method sentence and
rerun before `write`.

Checks cover source type, eligibility, shared words, literal numbers, units,
dotted versions and some wording that indicates negation or uncertainty.
Every cited paper must contain the claimed literals in its own linked passages.
The review preserves the proposed wording. Comparison and TeX output use
slash notation for velocities such as `6.2 m s⁻¹` and `6.2 m/s`. Signs,
written precision and scale still matter. Percent and ppm are distinct.

When comparing samples, give each value its own short clause with an
explicit label, such as “The red band gave 291 ppm and the blue band gave
143 ppm.” The checker compares those pairs within each paper. It recognizes
simple labels before aperture, band, sample, filter, epoch and channel.
Multiple values in one clause, implied labels and more complex comparisons
still need manual review.

The checker also flags a stated factor such as “by half” when the source
only gives the direction of a change. In transit photometry it recognizes
common paraphrases about added light and shallower transits. A single
shared term in an otherwise different passage can trigger a relevance
warning. When proposing an alternative explanation, keep the uncertainty
in the clause that describes the cause.

For longer excerpts the validator compares the claim's words and values
with the affirmative and negative statements separately. For example,
“No outlying epochs were removed” need not qualify a separate measurement.
Ambiguous matches still need review. A claim that a method can locate a
source may reverse “cannot locate” even if it also says “without extra data”.
These checks can flag sound paraphrases or miss overclaims. They cannot
prove scientific support or detect every possible unit or version.
Use `citecheck` for a separate full-text review of the later manuscript.

The unfilled template remains in `latex_writeup/template_skeleton.tex`.
Reruns back up the previous template, bibliography, proposal and review
under `history/literature_*/`. The backup's `latex_writeup/template.tex`
contains manual edits and `literature_agent_output/updated_template.tex`
holds the previous generated version. Revise linked sentences through the
claim file to keep their evidence current. Both `write` and `refine` check the opening, the
selection and the bibliography used by the draft before and after generation.
The check covers each full `\section{Introduction}` and `\section{Related Work}`,
including the space between its heading and first marker and after its last
marker up to the next section. Keep the headings and both marker pairs in
place. Whitespace changes are allowed. If `review-draft` flags an opening
change, revise the claims and rerun `literature --claims` before continuing.
Changes to passages or author records require a fresh literature run.

A successful `write` makes the new raw draft current. Earlier rounds stay
available through `refine --from-tex FILE`. A refinement becomes current only
after validation. Inspect rejected proposals under `refine/candidate_*/` or
`history/rejected_write_*/`. Run `review-draft` to check measurements and
citation evidence elsewhere in the manuscript, including appendices.
