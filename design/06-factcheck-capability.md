# 06 · First capability — factcheck

The [worker guide](../integrations/scicollab/README.md) covers setup, submission,
retrieval and connected testing. See the
[snapshot format](05-manuscript-artifacts.md) and [integration plan](04-aios-integration.md).

## Why start here

A user uploads a LaTeX draft and two text sources, starts a check and downloads a
report. This tests artifact access, dispatch, lineage and retries without using a model,
a publisher, a PDF parser or a TeX engine. A second machine can reproduce the exact
scientific result from this repository alone.

## Offline reference run

From the repository root, use Python 3.11. This example requires only the standard
library. It reads the [synthetic fixture](examples/factcheck/) and writes the report
inside a temporary directory.

```bash
python -B - <<'PY'
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from utils.factcheck import artifact_check, check, write_report

root = Path("design/examples/factcheck")
draft = (root / "draft.tex").read_text(encoding="utf-8")
sources = {name: (root / name).read_text(encoding="utf-8")
           for name in ("idea.md", "experimental_log.md")}
actual = {"schemaVersion": 1, "findings": check(draft, sources),
          "leftovers": artifact_check(draft)}
assert actual == json.loads((root / "expected.json").read_text(encoding="utf-8"))
with TemporaryDirectory() as tmp:
    report = Path(tmp) / "factcheck.md"
    write_report(actual["findings"], "draft.tex", sources, report, actual["leftovers"])
    print(report.read_text(encoding="utf-8"))
PY
```

The value 42 appears in the log. The report flags **57 on line 3** and **TODO on line 4**.
The [expected JSON](examples/factcheck/expected.json) gives the exact row fields.
For recognized velocities, ppm and percentages, the checker compares the sign
within the same unit when that unit is recorded. Unrecognized or missing units
limit the comparison. Small integers without a recognized unit and some LaTeX
commands are skipped. A matching quantity for a different sample can still
suppress a warning. The local CLI also reports a reason and marks lines that
contain a citation. The hosted JSON keeps its three fields per finding.
Treat findings as prompts for review. A clean report cannot establish scientific validity.

## Plugin contract

| Input | Interpretation |
| --- | --- |
| Snapshot ID | Identifies the revision being checked |
| Explicit artifact grants | Snapshot plus its draft, idea and experimental log, all finalized in the same workspace |
| File contents | UTF-8 text only. Treat LaTeX as inert text. Reject invalid encodings and enforce file and total byte limits before processing. |

Use [the pure check functions](../utils/factcheck.py) directly. The
[local pipeline command](../pipeline/verification.py) also reads figure PDFs and local
configuration, which are outside the first remote test. Use stable logical filenames in
the report so retries produce the same bytes. A later profile can include verified
figure text after isolated extraction.

Publish `factcheck.json` and `factcheck.md`, then a small JSON result manifest.
Associate each report with the authorized inputs. Associate the manifest with both
reports and the input snapshot. Use the host's artifact metadata for digests.
An example finalized manifest follows.

```json
{
  "schemaVersion": 1,
  "snapshotId": "art_snapshot",
  "capabilityId": "sci.paper-orchestra.factcheck@v1",
  "implementationRevision": "example-build",
  "reports": {"json": "art_findings", "markdown": "art_report"},
  "counts": {"findings": 1, "leftovers": 1}
}
```

Return the finalized manifest ID and counts to the host. Keep paper content and
download URLs out of logs, progress events and workflow history. Render Markdown as
untrusted content. An authorized user can download both reports even after a restart.

## Acceptance tests for the first integration

| Scenario | Required observation |
| --- | --- |
| Run the fixture | Success, one numerical finding and one leftover. Downloaded JSON equals the offline fixture. |
| Replace 57 with 42 and remove TODO | New revision, both counts zero, earlier result remains accessible. |
| Omit the log grant or reference another workspace | Reject before processing the manuscript. No report or partial success. |
| Submit malformed or oversized content | Clear validation failure, no document execution and no blind retries. |
| Lose the submit response and retry with the same key | Recover the same run. A different request with that key must conflict. |
| Stop the worker after one report is stored | Recover that artifact or resume idempotently. Publish a single complete result manifest. |
| Restart the portal and worker | Recover status and download by stored IDs. No dependency on the old scratch directory. |
| Approve another draft while the check is running | Attach the late report only to its original revision. |

Record the two Git revisions, sanitized run ID, result IDs, counts and failures in the
integration test notes. Stop after this milestone to review the host contract before
adding model-dependent operations.
