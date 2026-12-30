# Paper Orchestra workers

Start with the [materials review](materials.md) to check the source records.
Use the [outline worker](outline.md) for model-assisted planning. The default
command below runs factcheck. Each service hosts a single capability.

`sci.paper-orchestra.factcheck@v1` runs a numerical check and flags possible
placeholders in an existing manuscript. It uses the local
[checker](../../utils/factcheck.py) on UTF-8 text. It never runs TeX, reads a
project directory, calls a model or changes the approved draft.

## Run locally with the SDK

Use Python 3.11 or newer with the host-supplied SciCollab platform package
and its Temporal dependencies. The tested SDK is `scicollab-platform` 0.4.0
with the `connected` extra. Use a build with explicit `SINGLE_TASK` artifact
grants, upload replay, per-worker identities and capability approvals. The
package version alone does not identify those changes. The local Paper
Orchestra CLI has no SDK dependency.

From the Paper Orchestra root, install the test dependencies and run the worker
unit tests without credentials. See [offline property tests](../../tests/README.md)
for focused runs and failure replay.

```bash
python -m pip install -r requirements-test.txt
python -B -m unittest discover -s integrations/scicollab/tests -v
```

## Approve, register and enable

1. Provision a dedicated worker identity. Give the host its public key and
   the worker its own private key. Keep the keys outside both checkouts.
2. A platform administrator sends the following request with their user
   authorization. Use the provisioned identity and its dedicated queue.

```http
PUT /api/v1/admin/capabilities/sci.paper-orchestra.factcheck@v1
Content-Type: application/json

{"workerId":"paper-orchestra","taskQueue":"cap.paper-orchestra.factcheck","minimumRole":"EDITOR"}
```

3. Start the worker with the environment below. It registers the `REVIEW`
   manifest for a `SINGLE_TASK` operation. Check `registered` and `recentlySeen`
   with `GET /api/v1/admin/capabilities`.
4. A workspace OWNER sends `PUT /api/v1/workspaces/{workspaceId}/capabilities/sci.paper-orchestra.factcheck@v1`
   with their user authorization. Check the workspace capability list and
   submit the fixture as an EDITOR or OWNER. Each workspace opts in separately.

Keep approval and enablement separate from service startup. A restart must
respect a previous disablement or revocation. A workspace OWNER can stop new
runs using `DELETE` on the workspace setting. A platform administrator can
revoke the approval across all workspaces using `DELETE` on the admin path.
Stop the worker separately when retiring it.

## Start the worker

Provide the following environment through the worker's service manager.

| Variable | Value |
| --- | --- |
| `CONTROL_PLANE_INTERNAL_URL` | API base URL, HTTPS or loopback |
| `TEMPORAL_HOST` | Temporal host and port on the trusted network |
| `SCICOLLAB_WORKER_ID` | Approved identity, for example `paper-orchestra` |
| `SCICOLLAB_WORKER_KEY_FILE` | Path to the worker service key supplied by the host |
| `PAPER_ORCHESTRA_REVISION` | Immutable build identifier such as a source commit or digest |
| `TEMPORAL_TASK_QUEUE` | Optional override matching the host's queue policy |

```bash
python -B -m integrations.scicollab.worker
```

The worker registers its manifest and polls the assigned queue. Keep service
keys outside the checkout. Keep HTTP debug logging disabled because object
storage requests contain temporary credentials. Run the same build for all
attempts of a run so filenames and contents remain stable.

## Submit and retrieve a check

Upload the draft, idea and experimental log with a user identity. Finalize each
upload, then finalize the [version 1 snapshot](../../design/05-manuscript-artifacts.md#initial-snapshot)
containing their IDs. Limit the snapshot to 16 KiB, each text file to 512 KiB
and the four inputs together to 1 MiB. IDs use 1–128 ASCII letters, digits,
underscores or hyphens. A parent snapshot is provenance only.

The submitting client saves the backend, workspace, request and idempotency
key before sending `POST /api/v1/workspaces/{workspaceId}/runs`. Supply the
user's authorization and `Idempotency-Key` headers. Replace the sample IDs
with the finalized IDs.

```json
{
  "capabilityId": "sci.paper-orchestra.factcheck@v1",
  "inputs": {"snapshotId": "art_snapshot"},
  "contextRefs": {"artifactIds": ["art_snapshot", "art_draft", "art_idea", "art_log"]}
}
```

Save the returned run ID. On an uncertain submission, replay the identical
request with its original key. Poll `GET /api/v1/runs/{runId}` with the user
identity and `X-Workspace-ID`. On success, `resultSummary.bundleArtifactId`
identifies the single output manifest. Fetch it through
`GET /api/v1/artifacts/{artifactId}` and follow its short-lived download URL
without forwarding the user's authorization header. Repeat for `reports.json`
and `reports.markdown`. Display Markdown as untrusted content and attach the
check only to the returned `snapshotId`. The counts support human review.
The [factcheck report format](../../design/06-factcheck-capability.md#report-versions)
now uses version 2 for `factcheck.json`. Read `issue` for the discrepancy and
`review` for the explanation with any citation advice. The manifest remains
at version 1.

## Exercise a local K3s development cluster

The [connected test](tests/connected.py) needs the host's test dependencies
and its `identities`, `keys`, `admin`, `workspace` and `connected_api` test helpers. Set
`SCICOLLAB_TESTS` to the absolute path of that checkout's tests directory.
Use a Python environment with the matching SDK, pytest and pytest-asyncio.
Use only a local development cluster with the host's test configuration.

```bash
export PAPER_ORCHESTRA_REVISION="$(cat integrations/scicollab/*.py integrations/scicollab/capabilities/*.py utils/factcheck.py utils/latex.py methods/claims.py methods/evidence.py methods/materials.py methods/outline.py methods/outline_review.py methods/prompts/astronomy_outline.py methods/prompts/outline_agent.py utils/prompt_utils.py | sha256sum | cut -d' ' -f1)"
unset SCICOLLAB_TEST_PROVIDER_DIR
SCICOLLAB_TEST_K3S=1 PYTHONPATH="${SCICOLLAB_TESTS:?}:${PYTHONPATH:-}" \
  python -B -m pytest -q -p conftest -p test_k3s_single_task \
  --asyncio-mode=auto -o asyncio_default_fixture_loop_scope=function \
  integrations/scicollab/tests/connected.py
```

The factcheck test starts a temporary localhost API and a dedicated queue, approves an
ephemeral worker, enables the capability in one workspace, submits the
[synthetic fixture](../../design/examples/factcheck/), interrupts the first
activity after one upload, then replaces the API and worker. It checks replay,
a corrected revision, invalid inputs, audit history, output lineage and
viewer downloads after the test approval is revoked.
It removes test artifacts and the isolated database schema. Temporal retains
test workflow history. The test leaves the resident API and its policy alone.

The [outline test](outline.md#test-on-local-k3s) uses the host’s model gateway
and a separate synthetic provider. The materials test grants only the source
records, figure index and required references. It verifies the reports, lineage,
absence of model calls and exclusion of manuscript content from workflow history.
All tests clean up their test artifacts.
