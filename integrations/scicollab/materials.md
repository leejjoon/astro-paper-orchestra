# Materials review

`sci.paper-orchestra.materials@v1` produces a source inventory for the author
before [outlining](outline.md). It makes no model calls, fetches no papers and
does no image analysis. The CLI uses the same [inventory code](../../methods/materials.py)
through `python run_steps.py materials --workdir work/paper1`.

## Register and enable

Follow the [worker setup](README.md#approve-register-and-enable) with the ID
above, a dedicated identity, queue `cap.paper-orchestra.materials` and minimum
role `EDITOR`. Supply the normal service environment, then start the worker.

```bash
python -B -m integrations.scicollab.worker materials
```

After registration, a workspace OWNER enables the capability. An EDITOR or
OWNER can then request an inventory. The run requires no model or budget policy.

## Review a snapshot

Upload and finalize the [outline sources](../../design/examples/outline/) and
any required reference lists. Use their artifact IDs in a v2 snapshot. The
template and guidelines IDs allow the same snapshot to be used for outlining.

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
    "figuresInfo": "art_figures",
    "mustCite": "art_cites",
    "mustCiteBib": "art_bib"
  }
}
```

The last three fields are optional. Omit absent fields and their grants.
`figuresInfo` uses the [figure index](outline.md#submit-a-snapshot). The inventory includes only
filenames and captions for figures supplied by the author. Use `must_cite.txt` for ADS bibcodes
with optional placement and notes, e.g. `bibcode | body | instrument reference`.
Use `must_cite.bib` for raw BibTeX. The inventory recognizes keys on entry
header lines. The literature step handles full parsing and lookup.

Finalize the snapshot and send the following body to
`POST /api/v1/workspaces/{workspaceId}/runs` with user authorization and a saved
idempotency key. Grant only the snapshot and the records being reviewed.
The worker skips the template, guidelines, previous draft, outline and parent.
Limits are 16 KiB per snapshot, 64 KiB per consumed material and 128 KiB total.
Use UTF-8 throughout.

```json
{
  "capabilityId": "sci.paper-orchestra.materials@v1",
  "inputs": {"snapshotId": "art_base"},
  "contextRefs": {
    "artifactIds": ["art_base", "art_idea", "art_log", "art_figures", "art_cites", "art_bib"]
  }
}
```

## Correct the record

Follow the [download procedure](README.md#submit-and-retrieve-a-check) for
`resultSummary.bundleArtifactId`. The summary also contains `questionCount`.
The manifest links the snapshot, input IDs, worker revision and both reports.

- Read `reports.markdown` for the checklist and source excerpts. Treat the
  Markdown as untrusted manuscript content.
- Use `reports.json` for the tagged passages with one-based line numbers,
  numeric strings, structured measurements, author figures, required references
  and questions. The [evidence guide](../../design/07-outline-evidence.md)
  describes the supported measurement table and how IDs change after an edit.
  Keyword tags and missing information checks are heuristic. The author
  decides whether a question applies and whether the evidence is sufficient.

Correct the source records and upload the changed files. Make a new snapshot
with the reviewed snapshot as its parent, keeping unchanged artifact IDs.
Rerun the review on that snapshot with a fresh idempotency key. Once satisfied,
submit the corrected snapshot for outlining with the outline worker's own grants.
An inventory never updates the manuscript or records author approval.
