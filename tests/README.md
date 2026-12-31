# Offline property tests

Install `python -m pip install -r requirements-test.txt` in the application test
environment after installing `requirements.txt`. For the staged outline tests,
install the same test dependencies in the [worker SDK environment](../integrations/scicollab/README.md#run-locally-with-the-sdk).
Hypothesis is only needed for testing.

Run each command from the repository root in its respective environment.
The first uses temporary workspaces and frozen search pages. The second
validates local V3 and V3.1 replies. Neither needs API keys, a model, or a cluster.

```bash
python -B -m unittest discover -s tests -p 'test_literature_properties.py' -v
python -B -m unittest discover -s integrations/scicollab/tests -p 'test_staged_properties.py' -v
```

The date test compares calendar dates with the first day of the cutoff month.
The state machine edits an author's BibTeX entry, discovers a same-title candidate
and repeats offline reviews. It checks the decision, reasons, identifiers, citation
map and exported BibTeX independently of workspace timestamps and history paths.

## Replay and retain a failure

1. Rerun the failing command in the same checkout. Hypothesis replays saved
   cases from the local, Git-ignored `.hypothesis/` directory. Keep the failing
   output, including the minimized arguments or sequence of actions.
2. For a generated function, copy the minimized arguments into an
   `@example(...)` alongside `@given`. See the [staged search regression](../integrations/scicollab/tests/test_staged_properties.py).
   If the failure prints a `@reproduce_failure` decorator, it can also be used
   temporarily with the same Hypothesis version.
3. For a state machine, copy the printed sequence into a test in
   [MinimizedHistories](test_literature_properties.py). Register
   `self.addCleanup(state.teardown)` immediately after construction.
   Keep only the steps needed to reproduce the failure. Verify the saved
   case fails before the fix and passes afterward. Commit the readable
   regression and leave the local database out of Git.

## Regression evidence for #24

On revision `54f60ee`, Hypothesis found that changing the year of a title-only
entry from 2000 to 2001 before discovery let a same-title 2000 paper attach
`doi:10.0000/drift-2000`. The corrected code withholds the citation and flags
ambiguous identity. Another sequence removed the year, discovered the 2000
paper, and confirmed the inferred year. The older code rejected the confirmation.
Both cases pass on `db98bd3` with the new tests.

To run just these two saved sequences, use the application environment.

```bash
PYTHONPATH=tests python -B -m unittest test_literature_properties.MinimizedHistories -v
```
