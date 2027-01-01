# Author review of a claimed planet detection

Start with the [fixed first draft](../writing/README.md#build-the-fixed-case).
Use the same Bash session with `w`, `v` and `paper_step` defined. The
[reviewer response](findings.json) is a controlled fixture. It tests selection,
evidence and recovery without sending the manuscript to a model.

## Introduce an error in a separate copy

The corrected velocity is −0.20 ± 0.28 m/s. Replace the interpretation in
Discussion with an unsupported detection in a separate test file. Leave the
original TeX and PDF together.

```bash
input="$w/latex_writeup/detection_test.tex"
python - "$input" <<'PY'
from pathlib import Path
import sys

target = Path(sys.argv[1])
text = target.with_name("raw_draft_paper.tex").read_text()
correct = "The corrected target shift is consistent with zero."
assert text.count(correct) == 1
with target.open("x") as stream:
    stream.write(text.replace(correct, "We detected a planet."))
PY
paper_step propose-revisions --from-tex "$input" --findings "$v/revisions/findings.json"
id=$(python -c 'import json, sys; print(json.load(open(sys.argv[1]))["propose-revisions"]["review"])' "$w/state.json")
review="$w/refine/proposals/$id"
cat "$review/review.md" "$review/proposed.diff"
```

The science finding points to the interpretation in the observing log.
Read the values, uncertainties and assumptions in the log before deciding.
A matching quotation only establishes that the cited words occur there.
The other findings propose active voice and a nonbreaking space. Review the
full comparison in `proposed.diff`. The default draft is still unchanged.

## Decide and rebuild

Add a separate author edit while the review is pending. Accept only the
scientific correction, reject the wording change and defer the formatting
change. Use `--build` for a fresh PDF with resolved citations and references.
Only compile trusted inputs after inspecting the TeX.

```bash
python - "$input" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
text = path.read_text()
heading = r"\section{Observations}"
assert text.count(heading) == 1
path.write_text(text.replace(heading, heading + "\nThe authors checked the observing dates."))
PY
paper_step apply-revisions --review "$id" --accept detection --reject tone --defer spacing --build
paper_step review-draft
paper_step review-figures
round="$w/refine/round_1"
cat "$round/accepted.diff" "$round/decisions.json"
cmp "$input" "$round/input_paper.tex"
```

In a fresh workspace, inspect `refine/round_1/final_refined_paper.tex` and its
PDF. The only accepted change restores the statement that the corrected
shift is consistent with zero. The author sentence and the original sign
convention remain. The spacing change is absent. The comparison-star
stability question and deferred item appear in `decisions.json`.

The fixed run produced zero numerical warnings and no figure issues.
Three citation occurrences still require full-text checks. A successful
BibTeX build only resolves the reference keys. The missing journal fields
in the synthetic bibliography still generate warnings.

## Continue or recover

Use `propose-revisions` again on the latest draft to see the open questions.
A later `apply-revisions --review ID` can mark individual questions resolved
with `--resolve QUESTION_ID ...`. The previous decisions remain on disk.
Deferred edits become questions with the originating proposal ID and finding
ID. A reviewer must propose the edit again before it can be accepted.

The proposal directory preserves the draft as reviewed, source notes,
template, build inputs, reviewer response and proposed TeX. The round
preserves the draft as it stood when the author decided, along with its
build inputs and final TeX. To branch from an earlier version, pass its
`input_paper.tex` or `final_refined_paper.tex` to `propose-revisions --from-tex`.
The next round receives a new number.
Open questions follow the latest author decisions in this workspace, including
after an automated refinement, a fresh write or a hand-edited copy. Keep each
project in its own workspace. Restore a missing or modified decisions.json
from backup before continuing.

The [offline tests](../../../../tests/test_revisions.py) also exercise stale
inputs, overlapping replacements, failed reviews and failed builds.
Run them alongside the [writer integration test](../../../../tests/test_writing.py).

```bash
python -B -m unittest discover -s tests -p test_revisions.py -b
python -B -m unittest discover -s tests -p test_writing.py -b
```
