# Paper Orchestra integration handoff

**Start here on the SciCollab development machine.** The next task is to run a
text-only numerical check on a user-uploaded manuscript through a worker.
This branch contains the design and reproducible input files. It does not register
or deploy a worker.

Read the [project vision](../VISION.md) for the research workflow we want to
support and how we will judge success beyond the first integration test.

## Resume in a separate checkout

If you received a Git bundle, clone the branch directly from it. A fresh checkout
keeps any work in an existing Paper Orchestra directory untouched.

```bash
git clone --branch design/scicollab-integration paper-orchestra.bundle paper-orchestra
cd paper-orchestra
git status -sb
git log --first-parent -4 --oneline
```

The code baseline is `cbc45b8`, which follows the Google upstream merge `1c85ea6`.
The earlier remote development branch may lack both commits. Use this branch for
the integration work. Its isolated fixture requires Python 3.11 and no API keys.
For the entire local test suite, use an environment with the dependencies in
[requirements.txt](../requirements.txt) and run the following command.

```bash
PYTHON_DOTENV_DISABLED=1 python -B -m unittest discover -s tests -b
```

## First working session

1. Run the [offline example](06-factcheck-capability.md#offline-reference-run).
   Confirm one absent number and one placeholder. This is the baseline for a remote test.
2. Read [who owns what](04-aios-integration.md) and the
   [snapshot and review rules](05-manuscript-artifacts.md).
3. In the backend checkout, inspect the current capability SDK, contract, authorization
   checks and integration tests together. Record the revision. Confirm that a generic
   worker can read finalized artifacts owned by the submitting user and cannot read
   another undeclared artifact. Start with a failing integration test if needed.
4. Implement the smallest worker in a separate integration package. Submit the
   fixture through the host and compare downloaded reports with the local result.
   [The test matrix](06-factcheck-capability.md#acceptance-tests-for-the-first-integration)
   defines the first milestone.
5. Record what passed, which backend revision was tested and which platform changes
   remain. Keep host-specific issue drafts and access details in the host's private
   development environment.

## Earlier work

- [01 · Evidence for the writer](01-passages-for-the-writer.md) records what helped
  and what failed in earlier drafting trials.
- [02 · Author-supplied figures](02-figures.md) explains scientific figure provenance.
- [03 · Initial hosting proposal](03-hosted-service.md) records the original
  single-user assumptions. Follow [04](04-aios-integration.md) for shared hosting.
- [Existing manuscript handoff](../HANDOFF.md) concerns one research project.
  Its local paths and private materials are unnecessary for the plugin pilot.
