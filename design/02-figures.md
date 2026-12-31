# Design #2: figures the writer and reviewer can ask for, made from real data

The [offline author plot example](examples/velocity/figures/README.md) implements
local registration, source snapshots, replacement history and manuscript checks
through `add-figure` and `review-figures`. The hosted push protocol, figure
requests and automatic synchronization of refinement rounds below remain proposals.
The original design and its baseline follow.

## The problem

A paper's figures come from the authors' scripts and data. The pipeline can use them, but
it has no way to say "this figure should change" or "a figure is missing", and no clean way
to take a changed figure back in. Its only way to make a new figure is to have a model
draw it, which is not acceptable for data plots.

## How figures move through the pipeline today

| Step | What it does with figures |
|---|---|
| `add-figure` | Copies the file to `<workdir>/figures/` and registers it in `figures/info.json` with a caption, `source: "user"`, and an optional `verification` note (read by factcheck only, never by the writer). Paper I's `setup_workdir.sh` registers 14 figures from `materials/paper1/figures.json`. |
| `outline` | Gets the registered user figures and must place each one in `section_plan` without replanning it (HANDOFF recommendation #4). On Paper I it planned 0 new figures and placed all 14. |
| `plotting` | PaperBanana, from the original PaperOrchestra. For a "plot", a model writes matplotlib code from a text description, with numbers taken from the `.md` materials; for a "diagram", an image model draws it. A critic loop revises the image. Registered as `source: "plotting_agent"`. Not used for Paper I. |
| `write` | Sees every figure (PDFs as a rendered first page) and its caption. On Paper I it read 8 numbers off figure images, 2 of them wrong; they were fixed from the figure scripts' JSON. |
| `refine` | The peer review reads the compiled PDF as text only, so it never sees a figure. The formatting review sees page images, but only checks whether figures and tables fit the page; its fixes are `\includegraphics` widths. |
| `factcheck` | Compares numbers in the draft with captions, text extracted from figure PDFs, and `verification` notes. |

On the authors' side, Paper I's figures come from 23 scripts in
`lblrtm/paper/figures/`. Each script writes PDF and PNG to `output/`, and 21 of the 35
figures also have a JSON of the values they show beside them. The scripts are documented
(what they read, how panels and zooms are chosen) and are run by hand.

## What is missing

1. **Asking for a change.** Nothing lets the writer or the reviewer say "zoom panel (b)
   on the O2 A band", "add the LBLRTM residual", or "use the y-range of Fig. 3". The
   peer review can't see figures, so it can't even notice.
2. **Asking for a new figure.** When the writer thinks a figure is missing, the best it
   can do is describe one in prose, and it has invented figure content before.
3. **Taking a changed figure back in.** A rerun script's output was copied by hand into
   four places (`materials/`, `raw_materials/`, `latex_writeup/`, `refine/round_N/`)
   with the caption edited in four JSON files (HANDOFF, "factcheck and figures").
   `c816f18` made a new refine round take figures from the previous round, which
   helps, but `figures.json` still doesn't know which script made a figure.
4. **Generated data plots.** `plotting` puts numbers a model typed into a plot. It looks
   like a measurement but isn't one.

## Principles

- **Models request; scripts draw.** No model draws a data figure. A figure that shows
  data comes from a script that reads data files, in the authors' repository.
- **A request is a review item, like a citecheck fix.** It is proposed, a person accepts
  or declines it, and it is logged. The model proposes, the human disposes.
- **One source of truth per figure.** The script and its outputs (image + values JSON)
  are the source; everything in the work directory is a copy made by one command.
- **The writer never describes a figure that doesn't exist.** Text waits for the figure.

## Proposed design, in three stages

### Stage 1: script-backed figures (`figure-sync`)

The pipeline never reaches into the authors' repository or runs their scripts. Figures
come in as a **push** from the authors' side: the image, the values JSON and the commit
that made them. Run locally, the push is a command on the same machine; when the
pipeline is hosted (`design/03`), it is an upload through the API, from the
authors' machine or their CI. The receiving side is the same in both cases.

Each `figures.json` entry can name where it comes from, by identifier, not by local path:

```json
{"file": "fig_igrins_standard.pdf",
 "caption": "...",
 "script": {"repo": "lblrtm",                     // a name, not a path
            "path": "paper/figures/fig_igrins_standard.py",
            "outputs": ["paper/figures/output/fig_igrins_standard.pdf"],
            "values": "paper/figures/output/fig_igrins_standard.json"}}
```

- **Push (authors' side):** `figure-push [--rerun] [NAME ...]`, run in the authors'
  repository, optionally reruns the scripts there, then sends each figure's outputs,
  values JSON, the repo commit and whether the tree was clean.
- **Receive (pipeline side):** `run_steps.py figure-sync --workdir W` takes a push,
  copies each figure into the work directory and into every place the draft is built
  from (the latest `latex_writeup/` and `refine/round_N/`), and updates captions in one
  pass.
- It records each figure's commit and file hash in `figures/info.json`, so `status` can
  say "fig_igrins_standard changed since the draft was written" and list the sentences
  that cite it (`\ref{fig:...}`) for review, like a stale number. A figure pushed from a
  dirty tree is marked as such.
- `verification` stays a hand-written note, but the values JSON is also given to
  factcheck as a source, so numbers read off a figure are checked against what the
  script computed.
- The writer still gets the caption and the image, not the values JSON; whether it should
  is decision 4.

Stage 1 is useful on its own: it removes the four-copies problem whether or not
requests exist.

### Stage 2: figure requests

**Who can request.**
- `write` may add requests to its output instead of describing a figure that isn't there.
- `refine`'s peer review gets the figure images and captions (today it is text only) and
  may request changes to existing figures or a new one.
- You can add requests by hand.

**What a request says.** `<workdir>/figure_requests.json`, one entry each:

```json
{"id": "fr-003", "from": "refine round 1 review", "figure": "fig_igrins_standard",
 "kind": "change",                      // change | new | drop
 "what": "Add a panel with the residual of the uncoupled fit for the same order.",
 "why": "Section 5.6 claims coupling removes a 1% residual; the figure shows only the coupled fit.",
 "data": "the uncoupled run in data/corrected/igrins/... (named in experimental_log.md)",
 "draft_lines": [512, 530],
 "status": "open"}                      // open | accepted | declined | done
```

A request must name the claim or sentence it serves (`why`, `draft_lines`) and the
data it needs. A request for data the materials don't mention is still allowed, but
marked: it means new analysis, which only the authors can decide on.

**What the draft does meanwhile.** For a new figure, the writer leaves a LaTeX comment
`% FIGURE REQUEST fr-003` where the figure would go, and no `\ref` to it. factcheck
already flags leftover markers; it will also list open requests, so a draft with open
requests can't pass as finished.

**Who does the work.** You accept or decline each request (`figure-requests list`,
`figure-requests accept|decline ID`). An accepted request goes out to the authors' side
(a file locally; through the API or a webhook when hosted) and is done in the authors'
repository: by you, or by a coding agent (Claude Code) working in that repository with
the request as its brief. Either way, the change is a script change, committed there, and
comes back as a push with the request id. The coding agent's change is reviewed like any code
change; it doesn't commit to the paper repository.

**Closing.** `figure-sync` marks a request `done` when the figure it names changes.
After that, the sentences listed in `draft_lines` are flagged for review, since the
figure they describe has changed.

### Stage 3: limit `plotting` to schematic diagrams

- `plotting` keeps making diagrams (an architecture or pipeline overview), which have no
  data in them. Each one goes through a person before it is registered.
- It no longer makes data plots. A planned data plot becomes a figure request instead.
- Optional, later: a data plot from a file the materials name (a CSV or the values
  JSON), with the code saved beside the figure so it can be rerun. This is the only
  form of generated data plot that would meet the principles; it's not part of this
  design.

## Trial

On Paper I, after Stage 1 and 2 are built:

1. Fill in `script` for the 14 figures; run `figure-sync`; check that the build files
   and the four former copies agree (one command instead of four edits).
2. Rerun `refine` once with figure images in the peer review, on a copy of the work
   directory. Count the requests; for each, judge whether it is useful, whether the
   data exists, and whether it is a request we would have made ourselves.
3. Take one accepted request through the whole loop: a coding agent changes the script
   in `lblrtm`, you review the change, `figure-sync` brings the figure in, and the
   flagged sentences are reviewed.

Success: no hand copies; requests that are worth reading (most of them useful, none
asking the writer to describe data that doesn't exist); one request closed end to end.

## Decisions for you

1. **Where requests live:** `figure_requests.json` in the work directory (proposed), or a
   doc that you comment on, like the facts approval.
2. **Who may request:** the writer and the reviewer (proposed), or the reviewer only.
   The writer asking for figures may encourage it to plan figures instead of writing.
3. **Who implements accepted requests:** you, or a coding agent in `lblrtm` with your
   review of the diff (proposed: either, decided per request).
4. **Does the writer get each figure's values JSON?** It would stop wrong readings off
   images, but it is another source the writer may quote numbers from.
5. **`plotting`:** limit it to diagrams (proposed), or remove it from this fork.
6. **Overleaf:** whether `figure-sync` should also update the Overleaf copy, or leave that
   to the existing `sync.sh --push`.
