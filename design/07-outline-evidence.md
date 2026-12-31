# 07 · Trace outline claims to author records

A reviewer needs to see which observation supports a sentence and whether the
method, value and unit stayed together. The [materials inventory](../integrations/scicollab/materials.md)
provides those coordinates before inference. The [outline worker](../integrations/scicollab/outline.md)
rebuilds the same index directly from its granted inputs. No model chooses
which evidence IDs exist. Neither operation approves a manuscript revision.

## Record a measurement

Put a Markdown table in `experimental_log.md` when the method matters.
Use these four column headings in order, one measurement per row and a
single numeric value in each value cell. Keep the sign and significant digits.

| Quantity | Method | Value | Unit |
| --- | --- | --- | --- |
| Median absolute flux error | Mean stacking | 9 | counts |
| Median absolute flux error | Median stacking | 5 | counts |

To keep the sample and uncertainty on the same row, append all four
columns shown in the [radial velocity example](examples/velocity/README.md).

| Quantity | Method | Value | Unit | Sample | Uncertainty | Convention | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Velocity shift | Fixed calibration | +7.30 | m/s | Target | 0.20 | standard error | provisional |

Use a nonnegative uncertainty in the measurement unit. The convention and
status are author labels. Record asymmetric errors or more complex limits
separately in prose. Empty fields, explicit unknowns, nonnumeric values
or uncertainties, and units containing `?` or the word `or` prompt a
line-specific question. These rows remain passages without a measurement ID.
The inventory performs no unit conversion.

If at least three of the four base headings appear in the first four
cells, the inventory checks the whole header. A partial or reordered
header prompts one question at the header line. For example, adding
only Sample and Uncertainty leaves Convention and Status unspecified.
All rows under that header stay as raw passages. With a complete header,
only the individual rows with invalid fields need correction.

In `materials.json`, affected passages carry a `tableQuestion`. Linked
outline review shows each question once at the first affected bullet,
or under measurements if no bullet cites the passage. Correct the log
and repeat the inventory and outline review. Refresh the affected
bullets and links to use the newly indexed measurements.

For an extended measurement, keep its qualifiers immediately after the
method and value in the outline. For example, write “Fixed calibration =
+7.30 m/s. Sample Target. Uncertainty 0.20 m/s (standard error). Status
provisional.” The review checks this literal form, so rephrasing can
prompt a warning.

The inventory can also recognize a narrow prose pattern, such as “The median
absolute flux error was 9 counts for mean stacking and 5 counts for median
stacking.” Check the parsed fields in `materials.md`. Other prose remains
available as source passages with numeric literals. Record uncertainties,
limits and sample definitions in their own passages when needed.
The parser cannot infer arbitrary units, uncertainty conventions or methods.

Each passage has a `p-` ID and a one-based source line. Each recognized
measurement has an `m-` ID, a parent passage ID, quantity, method, value
(as text to retain precision), unit, source filename and line. An `f-` ID
refers to an author filename and caption. It provides no evidence about
unseen pixels. Mandatory bibliography records stay out of the outline prompt.

Passage IDs use the source role, heading context, trimmed line and occurrence
of identical lines. Moving a unique passage within its heading preserves its
ID. Changing a line invalidates its ID and all measurements on that line.
Use separate rows to make corrections independent. Changing a caption or
filename invalidates the figure ID. IDs are local references within the
reviewed inputs. Snapshot and artifact IDs provide revision identity and
access control.

## Read a candidate

Each subsection pairs its plain `content_bullets` with `claim_links` in the
same order. A bullet may require more than one record. When manually
reordering bullets, move their links too. The [synthetic outline](examples/outline/outline.json)
includes this measurement and its source context.

```json
{
  "content_bullets": ["Report 4 counts for constant subtraction."],
  "claim_links": [
    {"kind": "source", "evidence_ids": ["m-1069f8869aad"]}
  ]
}
```

The local `outline-review.md` shows each bullet beside its evidence.
Look up the ID in the `evidence` map in the hosted manifest or local
`outline-review.json`. This example leads to [line 1 of the experimental log](examples/outline/experimental_log.md#L1).
Inspect the original line and the surrounding context. The full local
`materials.json` inventory contains the excerpts.

| Kind | What to review |
| --- | --- |
| `source` | Check each linked passage, measurement or figure. For indexed measurements use “9 counts for mean stacking” or “Mean stacking = 9 counts”. |
| `derived` | Inspect the calculation and check its cited inputs. Every derivation prompts review. |
| `question` | Resolve the missing information with the author. Only questions ending in `?` may have an empty ID list. |

The hosted worker and local astronomy agent reject generated plans with
missing or misaligned links, repeated IDs within a link, or unknown IDs
before publishing an outline. A valid ID can still accompany an unsupported statement. The
checks flag missing linked numbers, method or unit mismatches in recognized
measurements, missed figure links and some unsupported descriptions. They
do not verify calculations, scientific meaning, the contents of figures or
claims of novelty. A rephrasing may trigger a warning. Search hypotheses,
citation hints and plotting proposals remain separate review tasks.

The review flags some discovery claims and assumptions about the target
in titles, questions, bullets and search terms. To check alternatives, add
one line per topic in `idea.md`, such as `Alternative: stellar variability`.
Review looks for each phrase in both body statements and proposed searches,
ignoring case. It cannot judge whether a mention gives the alternative a
fair hearing. Explicit log entries such as `Passband: unknown` prompt an
author question. The review also checks repeated questions and simple
requests for fields already supplied, such as “What was the passband?”

## Check a correction offline

Start in an initialized workspace with a saved outline. No new inference is
needed to repeat these checks.

```bash
python run_steps.py materials --workdir work/paper1
python run_steps.py review-outline --workdir work/paper1
```

Correct the experimental log in the workspace's `raw_materials` directory
and repeat both commands. Review stale IDs and the affected bullets. Update
the claim and supporting links together. The commands back up previous
reports and leave the original outline untouched. Older outlines can still
undergo the general checks. Astronomy plans without links receive a warning
and need review before anyone can rely on their source associations.
