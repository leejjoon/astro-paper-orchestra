# Paper Orchestra outline worker

`sci.paper-orchestra.outline@v2` generates an editable outline from a manuscript
snapshot. The worker shares the [prompt and figure checks](../../methods/outline.py)
with the CLI. It sends one structured request through `ctx.llm.generate`. Only
the host selects the provider and handles its credentials. A successful run
leaves the project’s approved revision unchanged.

## Configure the host

Use the [worker setup](README.md#approve-register-and-enable) with a dedicated
identity such as `paper-orchestra-outline-v2`, queue `cap.paper-orchestra.outline-v2`,
minimum role `EDITOR` and the v2 capability ID above. Keep the existing heading
demo on its own v1 queue. Use an SDK with the run-scoped model gateway and
`jsonschema` 4.x. Include the shared methods and prompt modules in the worker build.

1. Have the operator allow the v2 capability ID on a model supporting nested
   structured output. The demo’s mock only emits headings. The connected test
   below provides a separate full-plan mock.
2. Approve the worker and start it with the [service environment](README.md#start-the-worker).
   Use its own service key and omit provider credentials.

   ```bash
   python -B -m integrations.scicollab.worker outline
   ```

3. After registration, enable v2 for the workspace. Fetch
   `GET /api/v1/workspaces/{workspaceId}/capabilities/sci.paper-orchestra.outline@v2/models`.
   Choose an available alias and a budget the model permits. The worker uses
   the selected model throughout the run. It makes no fallback calls.

## Submit a snapshot

Upload and finalize each [synthetic source](../../design/examples/outline/)
except `outline.json`, which is a sample response for testing. Use the returned
IDs to finalize a snapshot like this one.

```json
{
  "schemaVersion": 2,
  "manuscriptId": "paper-01",
  "parentSnapshotId": null,
  "materials": {
    "idea": "art_idea",
    "experimentalLog": "art_log",
    "template": "art_template",
    "guidelines": "art_guidelines",
    "figuresInfo": "art_figures"
  }
}
```

A snapshot may also carry top-level `draft` and `outline` IDs. The worker preserves
the draft and replaces the outline in the child. It never fetches those previous
files or the parent. The [materials review](materials.md) uses the same v2 snapshot. Optional
`materials.mustCite` and `materials.mustCiteBib` IDs pass through to the candidate.
Omit those grants for outlining. Their files stay out of the model call. Factcheck
continues to expect its version 1 snapshot.

The optional `figuresInfo` references a JSON list in the CLI's figure index format.
Only names and captions of author figures enter the prompt. No images, generated
entries or verification notes are sent. Use UTF-8, a maximum of 16 KiB for the
snapshot, 64 KiB per material, 128 KiB overall and 65,536 characters for the
combined user message including labels and the evidence index. The model must also accommodate the
instructions, schema and output allowance of 8,192 tokens.

Send `POST /api/v1/workspaces/{workspaceId}/runs` with a saved idempotency key.
The example assumes an internal model with zero input and output prices.
Replace the alias and IDs with values from the workspace.

```json
{
  "capabilityId": "sci.paper-orchestra.outline@v2",
  "inputs": {"snapshotId": "art_base", "researchCutoff": "2026-10"},
  "contextRefs": {
    "artifactIds": ["art_base", "art_idea", "art_log", "art_template", "art_guidelines", "art_figures"]
  },
  "policy": {
    "maxBudgetUsd": 0,
    "llm": {"model": "internal-alias", "payer": "platform"}
  }
}
```

For an external model, show the researcher what will be sent and where.
Only after explicit consent include the selected provider ID in
`policy.llm.externalProvider`. Use the same run and call ID for recovery.
If the gateway reports an unknown outcome, reconcile it before submitting
a new run to avoid duplicate charges.

## Review the result

Follow the [download procedure](README.md#submit-and-retrieve-a-check) for
`resultSummary.bundleArtifactId`. The manifest records the base, candidate and
outline IDs, input lineage, worker revision, cutoff, prompt digest, token
limit, provider usage, cost and review warnings. The run summary contains only artifact IDs.

AASTeX and Open Journal of Astrophysics use [astronomy instructions](../../methods/prompts/astronomy_outline.py)
for sample selection, observations versus simulations, calibration, uncertainty,
upper limits and figure interpretation. Each hosted section bullet has a matching `claim_links` entry. The worker
reconstructs the index from the current sources and rejects unknown or
incomplete links before publication. Look up IDs in `manifest.json` under
`evidence`. See the [claim review guide](../../design/07-outline-evidence.md)
for measurements, calculations and open author questions.

The shared checks cover these areas.

- Compare the body against plain TeX headings and the abstract environment.
  Look for omitted, extra, repeated or reordered sections. Macros are not expanded.
- Check for exact author filenames in section bullets, possible redraws,
  unknown filenames and unmatched numbered figures, equations and TeX references.
- Check numeric literals in section bullets against the idea, log and author
  captions. Review omitted log values by source line. A derived percentage may
  need an explanation even when it is correct. Matching numbers alone cannot
  verify units, significance, method attribution or completeness.
- Verify flagged novelty claims in the literature. The worker does no search.

Rerun `python run_steps.py review-outline --workdir work/paper1` on a local
copy after edits. The checks advise the author and never change the proposal.

- `outlineId` points to [outline.json](../../design/examples/outline/outline.json).
  Review the proposed plots, literature search strategy and section bullets.
  Schema validation cannot establish scientific accuracy.
- `candidateId` points to a child snapshot with the base as its parent. Only
  advance the manuscript after an authorized reviewer accepts it and the
  approved pointer still equals the base. Follow the [review rules](../../design/05-manuscript-artifacts.md).

## Test on local K3s

The [connected tests](README.md#exercise-a-local-k3s-development-cluster)
use a temporary API and synthetic data. The mock interrupts the worker after
inference and checks for one provider call, one charge and intact artifacts
after recovery. A second case simulates a lost provider response and verifies
that the worker publishes nothing, the gateway retains the reservation and
the provider receives no retry.

For an explicit internal model smoke test, set `SCICOLLAB_TEST_PROVIDER_DIR`
for the test process only. Supply a host registry containing one internal
zero-price model authorized for v2. This replaces the mock and makes a real
inference request. The temporary API and worker share the test process.
Keep this setting unset for ordinary tests and out of worker services.
