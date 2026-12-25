# Paper Orchestra integration handoff

**Start here on the SciCollab development machine.** The
[factcheck worker](../integrations/scicollab/README.md) runs a text-only
numerical check on a user-uploaded manuscript. The [materials worker](../integrations/scicollab/materials.md)
indexes sources and open questions before inference. The [outline worker](../integrations/scicollab/outline.md)
uses the shared model gateway to propose a new manuscript revision. The connected
tests use a temporary API and queue. Persistent registration requires host configuration.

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

## Verify a checkout

Record the branch, commit and host SDK revision when comparing runs. Install
the local dependencies from [requirements.txt](../requirements.txt) in a Python
3.11 or newer environment. The local tests run without model credentials.

```bash
PYTHON_DOTENV_DISABLED=1 python -B -m unittest discover -s tests -b
```

1. Run the [offline factcheck](06-factcheck-capability.md#offline-reference-run).
   Confirm one absent number and one placeholder.
2. Read the [integration boundaries](04-aios-integration.md) and
   [snapshot and review rules](05-manuscript-artifacts.md).
3. Run the [worker unit tests](../integrations/scicollab/README.md#run-locally-with-the-sdk)
   with the host SDK, followed by the [isolated connected tests](../integrations/scicollab/README.md#exercise-a-local-k3s-development-cluster)
   on a development cluster. The default connected tests use a synthetic provider.
4. Check the [materials](../integrations/scicollab/materials.md) and
   [outline](../integrations/scicollab/outline.md) guides before enabling real
   inference. Keep private handoff notes, credentials, benchmark results and
   unpublished research outside version control.

## Current milestone

Factcheck, materials inventory and outline generation run as separate workers.
The outline worker publishes a candidate. Author review and the operation
that advances the approved revision remain separate integration work.
Use the [claim review guide](07-outline-evidence.md) to prepare measurement
tables, inspect individual evidence links and review corrected inputs.
An outline can match every reported number while inventing observing conditions
or attributing a measurement to the wrong method. Check the claims against
source passages before approving a candidate.

## Earlier work

- [01 · Evidence for the writer](01-passages-for-the-writer.md) records what helped
  and what failed in earlier drafting trials.
- [02 · Author-supplied figures](02-figures.md) explains scientific figure provenance.
- [03 · Initial hosting proposal](03-hosted-service.md) records the original
  single-user assumptions. Follow [04](04-aios-integration.md) for shared hosting.
- [Existing manuscript handoff](../HANDOFF.md) concerns one research project.
  Its local paths and private materials are unnecessary for the plugin pilot.
