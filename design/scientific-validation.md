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
  strict and inclusive inequalities by direction.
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

## Reproduction

Use the [test environments](../tests/README.md). From the application root,
run the public fixtures with the standalone benchmark checkout alongside it.

```bash
python -B -m unittest discover -s tests -p test_plan_validation.py
python -B -m unittest discover -s tests -p test_factcheck.py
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
