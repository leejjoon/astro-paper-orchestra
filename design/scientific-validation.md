# Scientific validation for staged outlines and numerical review

## What the checks establish

The [shared plan validator](../methods/plan_validation.py) uses the roles in
the current V3 and V3.1 schemas. It runs locally before publication. It
requires neither a model nor a worker SDK.

| Role | Plan fields | Rule |
| --- | --- | --- |
| Search concept | Introduction search directions, related-work subsection titles and limitation queries | Keep the proposed wording. Recognize the supported survey names, line phrases and exact research cutoff. Reject residual numbers and common result assertions. |
| Assertion | Body bullet with a `source` claim link | Reconstruct the text from the cited passages, measurements and figures in order. Require each supplied record exactly once, with all of its IDs. |
| Open question | Motivation, gap, limitation and body questions | Require question punctuation. Body questions have no evidence IDs. A question cannot supply a missing measurement. |

For example, `2MASS source detection completeness` names a search concept.
The complete topics “Direct detection of exoplanets” and “Observed scaling
relations” can contain result words. This exception stops applying when
the query attributes a result to a particular target.
`The target shows 21 cm emission` asserts a result. A log with 21 records
cannot support that result. Generated prose can no longer reuse a number
simply because it occurs in the log. The exact configured cutoff is still
allowed in literature fields. A keyword filter cannot determine the meaning
of every sentence. Authors should check unfamiliar instrument names, implied
conclusions and whether questions are genuinely open.

These rules apply to the staged workers. The flexible V2 and editable local
plans retain their existing claim review, including derived statements.
Check a derivation against its linked inputs before writing.

## Measurement comparison

[Observations](../utils/factcheck.py) retain the original source line, its
name and line number, literal precision, sign, recognized unit, method,
limit direction and symmetric uncertainty. [Comparison](../utils/physical.py)
uses decimal powers of ten for velocities, flux densities, fractions,
times and lengths. Astropy is an optional reference for the scale table.
No new runtime dependency is needed. The text parser still has to recognize
the value, scope and unit before conversion can help.

- A signed velocity of `-2.40 km/s` agrees numerically with `-2400 m/s`.
  Staged outlines retain the recorded notation and measurement ID.
- A symmetric error must agree with the same observation after conversion.
  Another occurrence of the error magnitude elsewhere cannot replace it.
  Units can follow a parenthesized measurement or appear in a two-cell
  table label such as `RV (km/s)`. If either unit is missing, the checker
  compares literal values and uncertainties without assuming a conversion.
  The words ppm and percent are case-insensitive. Unit symbols retain case.
- Upper and lower bounds are distinct from unqualified measurements.
  The checker now flags even a dropped bound on a negative value. It groups
  strict and inclusive inequalities by direction. A prose statement of a
  bound can omit the estimation error in a log row. If the draft reports
  an error it must agree. For a detection, omitting a recorded uncertainty
  raises a warning, including in an abstract.
- A four-column table or an explicit `for METHOD` label can disambiguate
  otherwise equal values. If the draft or source lacks a label, an author
  must verify ownership. Arbitrary prose, asymmetric uncertainties, missing
  units, unrecognized units and values derived from multiple measurements
  still need review. Matching the number does not verify a citation.
- The [report contract](06-factcheck-capability.md#report-versions) is
  unchanged. The numerical reason goes in `issue`. Only `review` adds
  citation advice. The checker keeps alerts on cited lines visible.

## Offline evaluation for #26

Baseline application revision `e272df3`. Benchmark revision `d71681b`.
The focused cases are regression examples selected to expose known
weaknesses. Their counts do not estimate performance on unseen manuscripts.

| Check | Before | After |
| --- | ---: | ---: |
| Saved search fields accepted across six benchmark plans | 42/42 | 42/42 |
| False alarms on five valid search phrases | 1 | 0 |
| Missed errors on ten invalid search phrases | 7 | 0 |
| False alarms on six equivalent quantities | 6 | 0 |
| Missed alerts on fourteen altered quantities | 5 | 0 |

The [search controls](../tests/test_plan_validation.py) use an exact cutoff of
2026-10. For the previous validator the permitted log numbers were 2, 21,
2026 and 11. Both local and hosted checks passed the same [twenty numerical
pairs](examples/factcheck/quantities.json), including the expected reason
for each discrepancy. The benchmark velocity and nondetection examples
also passed eight paired checks. Astropy 8.0.3 agreed on all 35 convertible
ordered unit pairs and rejected all 134 incompatible pairs. The comparison
uses one part per million for ppm and a relative tolerance of 1e-14 for
Astropy's floating-point results only.

### Broader manuscript verification

The offline replay ran the current numerical checker on all 27 fixed
`verification.sources` drafts. It reused the saved citation decisions in
`verification-v1` and checked each input fingerprint through the benchmark
scorer. This isolates numerical changes from model variability. No new
citation verdicts were generated.

- **False alarms.** All six valid drafts retained one alert on a cited
  literature value absent from the author's log, either 2.4 m/s or 960 ppm.
  The citation verdicts raised no alerts on those drafts.
- **Detected errors.** Of 19 flawed drafts, a new alert appeared at the
  target on 14. Numerical review caught the reversed velocity sign and
  ppm-to-percent substitution. The saved citation decisions caught 12
  other cases. Both additional inserted-value controls were flagged.
- **Missed errors.** Five cases lacked a new target alert. They concerned
  an excluded paper, a missing citation, an omitted research gap, excessive
  certainty and an omitted alternative explanation. Authors must check the
  reading list, omitted content and strength of the argument.
- **Strict score.** Both versions passed 4/27. The strict check penalizes
  unrelated alerts even on drafts where the intended error was detected.
  The focused conversion improvements did not change this score.

## Combined draft review

`review-draft` separates a missing value from numerical warnings only when
the current citation resolves to a supported full read and the complete
statement matches a verified quote. At report creation or refresh,
`citecheck` checks the quote against the original indexed node. It collapses
whitespace and allows a missing final period in the quote. It requires
complete sentences and preserves case, TeX commands, symbols and qualifiers.
For example, `mJy` and `MJy` differ. Omitting “only in simulations” leaves a
warning even when the more permissive citation check accepts the fragment.

The evidence field `verbatim_sentence` records the first sentence of a
matching quote. A saved `quote_ok` alone cannot clear a number. Refresh
older reports with `citecheck --report-only` against the current corpus.
This also removes stale matches after a paper is reindexed. The offline
draft review uses the saved report and cannot detect subsequent changes to
the indexed text. Direct full reads and `routed→full` escalations qualify.
The default `auto` mode can produce excerpt-only `routed` verdicts, which
leave the warning in place.

The draft match must occupy one source line with one trailing citation
and no citation notes. First-person wording, grouped citations, a paper
outside a known selection and number hints keep the warning. A citation
cannot clear a sign, unit, bound, method or uncertainty conflict.

For a paraphrase, the warning can include `matching_nodes` in the cited
paper. The checker compares quantities with recognized units, using the
same scale, sign, limit and uncertainty rules as the numerical check.
The pointer only helps locate a passage. Verify that the instrument,
sample and comparison in the draft agree with the paper.

The JSON list `literature_measurements` retains the original discrepancy,
line, number, citation key, claim ID and evidence node. It is separate
from `measurements`. The Markdown report keeps both lists visible. A match
establishes what the saved quote says. The author must still confirm
ownership, permission and appropriate quotation or paraphrase. A missing
reading list still appears under evidence gaps. In a workspace without a
library, saved evidence can still explain a value. An error verifying an
existing selection blocks reclassification. Independent local and
hosted numerical reports continue to use the author materials alone.

### Paired replay with saved verdicts

The same 27 synthetic drafts and saved citation verdicts were scored twice
using the unchanged `verification.sources` scorer at benchmark revision
`d71681b`. The independent pass used the original standalone numerical
output. The combined pass refreshed the sentence matches from the
fingerprinted synthetic paper nodes. Both passes retained every saved
full-read citation decision. The fixtures contain an idea and a log,
without figures, author notes or reading-list policies. These results
describe full reads on those inputs. Excerpt-only reports can retain
more warnings.

| Outcome | Independent checks | Combined review |
| --- | ---: | ---: |
| Strict passes | 4/27 | 22/27 |
| Valid drafts with any warning | 6/6 | 0/6 |
| Flawed drafts with a new alert on the target line | 14/19 | 15/19 |
| New author values detected | 2/2 | 2/2 |

The combined review moved 22 repeated findings into the literature list.
Removing the citation now leaves an unmatched value on the affected line
in `velocity-unlinked`. This accounts for the one additional localized
detection. Most strict gains come from removing unrelated warnings. The
valid cases repeat two sentences across related variants, so the result
does not estimate accuracy on new submissions or paraphrased measurements.

Five drafts still fail the strict rule.

| Case | Remaining problem |
| --- | --- |
| `velocity-unit` | The wrong unit was caught. A saved negative verdict also flagged the adjacent software version. |
| `velocity-excluded` | The paper supports the claim but is excluded by selection policy. The fixed inputs omit that policy. |
| `velocity-gap`, `transit-alternative` | An omitted statement has no line to check. Compare with required opening content. |
| `transit-certainty` | The saved verdict missed a change from possibility to certainty. |

### Separate synthesis pilot

All 34 numerical warnings remained visible across eight generated openings
that used paraphrases. The review linked 28 of them to matching quantities
in verified quotations. Two derived differences lacked a direct match and
four values lacked a citation verdict. These counts measure the availability
of review pointers. The pilot does not score correctness of attribution.

## Paired manuscript checks for #10

The [writing regression](../tests/test_writing.py) assembles the synthetic
velocity manuscript with its registered figure, then changes one property
at a time. Each affected observation occurs twice, once in prose and once
in the table. The test checks the reason and number of flagged lines.
The original draft had zero numerical warnings. The last two rows use
separate controls from the [quantity pairs](examples/factcheck/quantities.json)
and the [offline citation workflow](../tests/test_workflows.py).

| Change | Missed / affected lines | False alarms on corresponding correct lines |
| --- | ---: | ---: |
| Reverse the target sign | 0/2 | 0/2 |
| Substitute km/s for m/s without rescaling | 0/2 | 0/2 |
| Shorten the target value by one decimal place | 0/2 | 0/2 |
| Shorten its uncertainty by one decimal place | 0/2 | 0/2 |
| Exchange target and comparison values | 0/4 | 0/4 |
| Exchange fixed calibration and drift correction | 0/6 | 0/6 |
| Replace standard error with standard deviation | 0/6 | 0/6 |
| Exchange current and provisional status | 0/6 | 0/6 |
| Report the 820 ppm upper bound as a detection | 0/1 | 0/1 |
| Attribute the author's velocity to the atlas | 0/1 | 0/1 |

The last control uses a synthetic index and a simulated positive verdict.
The logged velocity passes numerical review in both variants. Only the
misattributed variant puts the number in the cited clause when the paper
contains no such value. That discrepancy triggers a review hint. A missing
paper remains incomplete. A separate simulated negative verdict is marked
for review. These controls exercise the reporting logic, and do not measure
a model's ability to judge scientific support.

The [additional regression cases](../tests/test_factcheck.py) check that a
four-column log and a plot can share the same number without the plot
overriding the method or adding an uncertainty to the log row. They also
cover an upper limit from an eight-column log, escaped labels, Unicode
minus and en dash characters, and measurements in K, mag, dex and days.
The latter units support like-for-like comparisons only. For unrecognized
units the generic parser may lose attribution and uncertainty context.

The checker compares decimal places only within the same recognized unit.
Precision after conversion can be ambiguous, as in `-2400 m/s`. The extended
log format binds quantity, sample, method, convention and status to a single
observation. The generated single-line sentences and labeled table rows
supply the corresponding fields. Rewording or reflowing them can lose that
context. An author must still inspect arbitrary prose and inferred claims.

Replaying the 27 fixed drafts against the saved verdicts reproduced the
[combined review](#combined-draft-review) results above. It caught 15 of
19 seeded problems and raised no alerts on six valid drafts. Both inserted
values were detected. The four misses and the extra software-version alert
remain. These small controls reuse sentences and are not independent samples.

## Reproduction

Use the [test environments](../tests/README.md). From the application root,
run the public fixtures with the standalone benchmark checkout alongside it.

```bash
python -B -m unittest discover -s tests -p test_plan_validation.py
python -B -m unittest discover -s tests -p test_factcheck.py
python -B -m unittest discover -s tests -p test_review_measurements.py
python -B -m unittest discover -s tests -p test_writing.py
python -B -m unittest discover -s tests -p test_workflows.py
python -B -m unittest discover -s tests -p test_propose_fixes.py
PYTHONPATH=. python -B tests/replay_science.py ../astro-paper-orchestra-benchmarks
```

For the independent unit comparison install `astropy==8.0.3` in a test
environment and add `--astropy`. For the full offline comparison, supply
the directory containing the privately saved citation reports as the
second positional argument. The replay reads these files without changing
them. The public benchmark checkout alone contains no private runs.

```bash
b=../astro-paper-orchestra-benchmarks
PYTHONPATH=. python -B tests/replay_science.py "$b" "$b/runs/verification-v1" --astropy
```

To include the separate pilot, append `--synthesis "$b/runs/synthesis-v1"`
when the private synthesis inputs and corresponding verification reports
are available. The replay checks their fingerprints and prints aggregate
counts without writing to either run.
