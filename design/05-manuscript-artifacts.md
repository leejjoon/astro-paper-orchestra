# 05 · Manuscript snapshots and review

**Proposed format v1.** Use this document to implement the handoff between steps. The
[first factcheck](06-factcheck-capability.md) needs only a draft and two sources.
The snapshot belongs to Paper Orchestra. The host stores it as an ordinary JSON artifact.

## What a researcher sees

A researcher creates a project, uploads materials and starts a step. The result appears
next to the revision it used. The researcher can compare, edit, approve, reject or rerun
it. A successful run can still produce a scientifically incorrect draft. Approval is a
separate decision.

| Term | Lifetime and owner |
| --- | --- |
| Workspace | The host checks who can access the shared resources. It may contain several manuscripts. |
| Manuscript | The portal keeps a stable project ID and the ID of its current approved snapshot. |
| Artifact | The host stores one immutable file, its digest, size, media type and provenance. Replacing a file creates another ID. |
| Snapshot | The plugin describes the exact source and draft versions that belong together. Its artifact ID identifies the revision. |
| Run | The host records an execution against a snapshot and the artifacts it produced. A retry of the same request keeps the same logical run. |
| Review | The portal records the reviewer, decision, time, reason, base snapshot and selected output. |

## Initial snapshot

The following IDs are illustrative. Replace each one with the ID returned after the
corresponding upload is finalized. Upload this JSON last and keep its own ID separately.

```json
{
  "schemaVersion": 1,
  "manuscriptId": "paper-01",
  "parentSnapshotId": null,
  "materials": {
    "idea": "art_idea",
    "experimentalLog": "art_log"
  },
  "draft": "art_draft"
}
```

- Require a supported schema version, a stable manuscript ID and an explicit parent
  (null only at the root). Reject malformed IDs, duplicate JSON keys and unknown fields
  in this first version. The factcheck operation requires all three file references.
- A revision number may be convenient for display. Use the snapshot ID for equality
  and concurrency checks because different branches can have the same revision number.
- File fields contain opaque artifact IDs. Keep paths, credentials, signed URLs,
  cluster settings and machine-specific configuration out of snapshots.
- A reference conveys no permission. Before dispatch, the host checks membership,
  workspace ownership, finalization and the explicit input set. The worker checks
  that each required reference is in that set. Never follow arbitrary nested references.
  A parent is provenance only unless explicitly authorized as an input.
- For later steps, extend the schema deliberately for figure data and captions,
  required references, templates, outlines, bibliographies, citation maps and corpus
  revisions. Keep a private reference corpus separate from shared manuscript inputs.

## From a snapshot to a run

1. The portal resolves a specific approved snapshot and selects the minimal inputs
   needed by the operation. Persist the request and a unique submission key before
   sending it. Reuse the key and identical request after a lost response.
2. The trusted worker reads those artifacts. Use an isolated temporary directory when
   an existing operation requires files. Map roles to fixed filenames such as
   `raw_materials/idea.md` and `latex_writeup/raw_draft_paper.tex`.
   Never unpack an entire user workspace or trust supplied filesystem paths.
3. Record input IDs, effective parameters, capability version and implementation
   revision with each result. Finalize the files first, then a result manifest listing
   those outputs. Persist the relationship to the producing run and input artifacts.
4. A check attaches a report to its input snapshot. It does not advance the draft.
   A writing operation creates a candidate snapshot with the input as its parent.
   Preserve unchanged references and replace only the affected fields.
5. On approval, verify the user can still edit the project. Advance the approved
   pointer only if it still equals the candidate's base. If it has moved, show both
   revisions and offer a new review or rerun against the current one.

## Worked example

The author submits a check against S1. While it runs, a co-author corrects the
experimental log and the team approves S2. The check finishes successfully and flags
57 spectra. Its report remains available on S1. The portal labels the result outdated
for S2 and offers a rerun. It cannot mark S2 as checked.

| Change | Revisit first | Keep available |
| --- | --- | --- |
| Correct a result in the log | Number checks, draft passages using that result | Earlier reports and independent literature searches |
| Replace a figure or its caption | Placement, affected prose, number checks and build | Unrelated figures and reviews |
| Edit a citation or its sentence | Citation evidence and bibliography, then build | Verified results for unchanged sentences when the cache permits |
| Change template only | Compilation and formatting review | Source documents and earlier drafts |

Compute freshness from the inputs an operation actually consumed. Record the corpus
revision, model and prompt version for model-based checks. If dependencies are
unknown, mark the result for review. Avoid silently triggering paid reruns.
