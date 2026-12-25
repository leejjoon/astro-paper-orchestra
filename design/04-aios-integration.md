# 04 · Paper Orchestra as a SciCollab capability

**Direction agreed for Paper Orchestra, 2026-12-22.** Use the plugin as a first
scientific workload to test a multi-user host. This is a proposal for integration,
not a claim about a released platform. The code at `cbc45b8` supports local use.
Start with the [handoff](README.md) for the order of work.

## What changes for the author

The author creates a manuscript project, uploads source materials and selects a
journal template. The portal shows a list of steps. The author chooses when to
run each one and can compare, edit, approve, reject or retry its result.
An existing draft can go straight to verification. An author preparing a new
paper starts by checking the extracted facts and missing materials.

A project can live for months. A step can finish in seconds or minutes. Store the
approved manuscript and every candidate as [versioned snapshots](05-manuscript-artifacts.md).
Let the worker finish after publishing a result. A reviewer returning days later
can make a decision without keeping a job, shell or sandbox alive.

## Where each responsibility belongs

| Owner | Responsibility |
| --- | --- |
| Portal | User experience, manuscript project, current approved revision, revision comparison, explicit review decisions, usage display and sharing |
| SciCollab | Workspace membership and authorization, capability registration, durable runs, artifact storage and lineage, job events and isolated execution |
| Paper Orchestra | Manuscript schema, required inputs for each operation, scientific checks, writing prompts, templates and interpretation of the results |
| Papertrail | Full-text ingestion, indexed passages, source metadata and stable evidence locations under the researcher's permissions |

The portal submits a versioned operation with artifact IDs. SciCollab authorizes
the request and schedules the plugin. The worker reads only the granted files,
executes one operation and publishes a result manifest. The portal recovers state
by run ID after a disconnect. An event stream helps refresh the view. It does
not replace the stored run record.

## Code layout

The [integration package](../integrations/scicollab/README.md) contains the host
SDK dependency. Keep imports of that package out of [pipeline](../pipeline/),
[citations](../citations/) and the local [CLI](../run_steps.py).

| File | Responsibility |
| --- | --- |
| `schemas.py` | Validate the requested operation, snapshot and result format |
| `artifacts.py` | Validate direct grants, bound downloads and verify artifact digests |
| `capabilities/factcheck.py` | Call [the text checks](../utils/factcheck.py) and publish both reports and their manifest |
| `capabilities/materials.py` | Publish a [source inventory](../integrations/scicollab/materials.md) for author review without inference |
| `capabilities/outline.py` | Request a [structured outline](../integrations/scicollab/outline.md) through the model gateway and publish a candidate with warnings |
| `worker.py` | Register the capability, configure the worker and expose its version |

Add workspace reconstruction when the first writing operation needs it. The local
[Workspace](../pipeline/workspace.py) is a filesystem layout. A hosted workspace
governs access. Materialize a fresh local directory per run and keep durable state
in artifacts. The current [runner](../pipeline/runner.py) clears a process-wide
problem recorder, so do not run overlapping pipeline steps in the same process.

## Decisions for a multi-user deployment

This proposal revises the per-person hosting plan in [design 03](03-hosted-service.md).
Keep the local CLI, manual review and the service's approved manuscript as the
master for exports. Use shared infrastructure with explicit membership and private
corpus access. A contributor's permission to read a draft does not automatically
grant access to publisher files used to check it.

- Use a versioned operation per independently runnable step. Add a composite run
  when the individual operations are demonstrably reusable.
- Submit a new run for a deliberate rerun. For an uncertain response, reconcile the
  original run before deciding whether another paid request is warranted.
- Run text-only checks in a trusted worker. Delegate untrusted document conversion,
  compilation and generated code to the host's isolated execution provider. Keep
  these operations unavailable remotely until the provider has been validated.
- Use tightly scoped temporary inputs and outputs. Keep credentials, cluster access
  and the full corpus outside the sandbox. Disable shell escape for TeX. The current
  [compiler](../utils/pdf_utils.py) and [plot executor](../utils/paper_banana_utils.py)
  are local implementations and need an isolated execution path before hosting.
- For scientific figures, accept author-produced files and verification data as
  described in [design 02](02-figures.md). Review requests for changes explicitly.
- Never expose local absolute paths, environment variables, raw stack traces or
  private text in shared events. Do not silently fall back to local execution.

## Milestones and release criteria

| Order | Demonstration | Decision before advancing |
| --- | --- | --- |
| 1 | [Text-only factcheck](06-factcheck-capability.md) | Can a worker read authorized user inputs, publish traceable outputs and recover from a retry? |
| 2 | Materials review and outline | Can the author correct facts, authorize a model call and approve a candidate? |
| 3 | Literature and citation map | Can the worker resolve required references and surface failed searches? |
| 4 | Isolated compilation | Can a fixed template build from a bounded input set without secrets or unrelated files? |
| 5 | Drafting and refinement | Can long runs survive restart and cancellation without duplicate charges or clobbering edits? |
| 6 | Full-text citation checks | Can the user inspect verified quotes and apply selected changes without exposing the private corpus? |
| 7 | Collaborative revision | Can co-authors select changes and resolve conflicting approvals against the exact reviewed revision? |

The present [drafting code](../pipeline/drafting.py) compiles during literature and
writing, and [refinement](../methods/agents/content_refinement_agent.py) compiles
repeatedly. To demonstrate literature before isolated builds, stop at the
bibliography and textual outputs. Split compilation from these operations before
enabling their full hosted versions.
