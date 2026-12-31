# Paper Orchestra outline worker

`sci.paper-orchestra.outline@v2` generates an editable outline from a manuscript
snapshot. The worker shares [source preparation and figure checks](../../methods/outline.py)
with the CLI and uses instructions for structured responses. It sends one structured request through `ctx.llm.generate`. Only
the host selects the provider and handles its credentials. A successful run
leaves the project’s approved revision unchanged.

## Staged outline for short research notes

The optional `sci.paper-orchestra.outline@v3` worker accepts the same snapshot and
run inputs. Choose it for a source-linked outline with author-supplied figures.
Use v2 when the task includes proposing new plots or a more flexible section structure.

Follow the host steps below with ID `sci.paper-orchestra.outline@v3`, a separate
worker identity, queue `cap.paper-orchestra.outline-v3` and minimum role `EDITOR`.
Allow this ID on the model, approve and register the worker, enable it in the
workspace and query its own `/models` endpoint. Substitute the v3 ID in the
submission example. Start its service with

```bash
python -B -m integrations.scicollab.worker staged-outline
```

The worker uses two serial calls bound to the same host model alias.

1. `outline-body-1` assigns each log passage and author figure to one body section.
   The model proposes one subheading and an optional author question per section.
   The worker inserts the source text, formats recognized four-column measurement
   rows and attaches passage, measurement and figure IDs. Empty sections receive a
   question. The candidate has no new plot requests.
2. `outline-research-1` plans three introduction queries and two related-work topics.
   It receives the same source materials independently. It proposes questions for
   future research and performs no literature search.

The staged numeric check permits the exact configured `researchCutoff` month
in literature fields. Its year and month do not become allowed measurements.
In V3 and V3.1 the three introduction queries and both related-work queries
and topic titles can also use these terms without a matching log value.

- The allowed survey and instrument names are `2MASS`, `2MRS`, `2dF`, `2dFGRS`,
  `6dF`, `6dFGS` and `4MOST`.
- The 21 cm spectral line needs context, as in `H I 21 cm`,
  `21 cm neutral hydrogen surveys` or `21-cm emission`. The research prompt
  lists the accepted contexts, including `21 cm signal` and
  `21 cm power spectrum`. A bare length such as `21 cm aperture` still
  needs a source.

The worker accepts `2MASS source detection completeness` and rejects
“the target shows 21 cm emission” even if the log mentions 21 records.
The [local checks](../../design/scientific-validation.md) preserve the
original search wording. Authors still need to review the science.

Generated fields cannot borrow numbers from the log. For example,
`2MASS sample 999` is rejected even if 999 records were logged. A numerical
assertion belongs in a source-linked body bullet. The worker checks those
bullets against the original records after assembly. Both workers
raise a non-retryable `OutlineValidation` error for invalid replies. Its details
give the first failing field path and rule. Array indices start at zero. Unknown
properties are reported at the containing object to avoid recording generated keys.

Each call requests at most **4,096 output tokens**, including reasoning when the
provider counts reasoning as completion tokens. Unused tokens do not transfer
between stages. Input is metered on each call. On priced aliases the run budget
must cover the first charge and the next gateway reservation. A failed body check
stops the run before research. A failed second call can leave a first-call charge.
The worker validates the assembled plan before writing any candidate. A successful
v3 manifest has `schemaVersion: 2`, per-stage `calls` with usage, limits and prompt
digests, and aggregate `usage` and `maxTokens`. The outline file keeps the v2 format.

Use plain, distinct TeX section headings and concise, curated experimental log
lines. Keep qualifiers on the same line as the result where possible. Only parsed
headings enter the prompt from the template. The placement schema grows with
record and section counts and must fit the gateway's 16 KiB schema limit.
A copied line can still be incorrect, misleading out of context or contain an
imported instruction. Review section placement, questions and literature suggestions
against the sources before drafting. Keep private or unverified notes out of the log.

V3 and V3.1 mark unresolved measurement rows with “Unresolved measurement.”
and retain the original cells and passage link. The manifest warning
identifies the field or incomplete header and its source line. The author
can still review the candidate. Correct the [measurement table](../../design/07-outline-evidence.md#record-a-measurement)
and rerun with the corrected snapshot before using those values in a draft.

### Opt in to V3.1

V3.1 uses the existing `sci.paper-orchestra.outline@v3` capability, input
contract and output outline format. It has a separate worker command and
default queue, `cap.paper-orchestra.outline-v3-1`.

```bash
python -B -m integrations.scicollab.worker staged-outline-3.1
```

Configure the host assignment and worker identity for the selected queue.
If you set `TEMPORAL_TASK_QUEUE`, it overrides the default. Keep each revision
on its own queue. Finish in-flight V3 runs on the original revision before
switching because the two workers use different prompts and response schemas
with the same call IDs. The original `staged-outline` command remains available.

V3.1 asks for concise subheadings and questions about missing details.
For questions beginning with a recognized English interrogative, it can add a
missing final question mark, replace a terminal period or normalize repeated
or full-width question marks. Statements missing a question mark still fail.
The worker validates the repaired reply against the same text length, numeric
and filename checks. It never truncates fields or makes a repair call.

The literature stage receives the idea, guidelines, experimental records and
figure captions without the placement map or a list of filenames. Source
text can still contain filenames. The model proposes the search directions
and topics. The worker assembles a prospective overview from the validated
topics and the configured cutoff. If the combined overview would exceed 512
characters, it refers to the topics below without shortening either topic.
No literature search takes place.

The manifest adds `stagedVersion` equal to `"3.1"` and `questionRepairs`,
a list of stage and field paths changed by punctuation normalization. Review
the wording even when a question passes validation. Publication still
requires complete evidence placement and valid links.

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

### Updating a v2 worker

Drain in-flight v2 runs before switching revisions. The request still uses
`outline-1`, but the new prompt and response schema change the request fingerprint.
Keep the old worker available for recovery of runs started with its revision.

The model returns each bullet as an object containing text, claim kind, a primary
evidence ID and any additional IDs. A question without a source uses `none` and
an empty list. The worker limits the IDs in the response schema to those in the
current index when that schema fits the gateway’s 16 KiB limit. For larger indexes
it uses string fields. In both cases it checks the links against the complete
index before writing any artifact. The published outline retains the original
`content_bullets` and `claim_links` arrays in matching order.

## Review the result

Follow the [download procedure](README.md#submit-and-retrieve-a-check) for
`resultSummary.bundleArtifactId`. The manifest records the base, candidate and
outline IDs, input lineage, worker revision, cutoff, prompt digest, token
limit, provider usage, cost and review warnings. The run summary contains only artifact IDs.

In v2, AASTeX and Open Journal of Astrophysics use [astronomy instructions](../../methods/prompts/astronomy_outline.py)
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
inference and checks that recovery reuses completed calls with one charge per
stage and intact artifacts. The tests cover v2 and both stages of V3 and V3.1. A lost response
on the final call verifies
that the worker publishes nothing, the gateway retains the reservation and
the provider receives no retry.

For an explicit internal model smoke test, set `SCICOLLAB_TEST_PROVIDER_DIR`
for the test process only. Supply a host registry containing one internal
zero-price model authorized for v2. This replaces the mock and makes a real
inference request. The temporary API and worker share the test process.
Keep this setting unset for ordinary tests and out of worker services.
