# Design #3: paper-orchestra as a hosted service, group first

Status: decided 2026-12-13 (all four decisions answered). No code yet.

## Goal

You upload the starting material for a paper, then run and review each step through an
API and a web page, instead of a terminal session with an agent. The first version is for
the group; outside users come later, and the first version must not have to be rebuilt to
get there.

## Decided (2026-12-13)

- **Phase 1 runs on a group machine**, for group members.
- **Each person keeps their own corpus.** Whether publisher full texts may be shared
  within the group is unresolved, so no shared corpus for now.
- **Downloads are the user's job.** The service never fetches from publishers. Full texts
  come in as uploads: papertrail's inbox page, `ingest-epub`/`ingest-pdf`, or `ingest-json`
  for an existing Datalab/Marker conversion. Fetching from the server stays limited to
  open-access and arXiv-only papers (the standing rules).
- **The service's copy of the `.tex` is the master.** Overleaf follows it. `sync.sh`
  already refuses to push when `main.tex` was edited on Overleaf since the last push,
  and shows the diff; those edits are ported into the master by hand, then reviewed.
- **Each person runs their own service instance** under their own account on the
  group machine: their own keys, work directories and corpus. No shared login.
- **API and command line first;** the web page comes after.
- **An agent at review points:** Claude Code or the Agent SDK, with the pipeline
  commands, papertrail (MCP) and git as tools.

## How each step fits

| Step | Fit | Notes |
|---|---|---|
| Materials | Gap | The step that mattered most is done outside the pipeline: tagged facts, the must-not list, `must_cite`, figure captions and verification notes. Phase 1 needs at least a checker (untagged numbers, no must-not list, figures without captions) and a facts approval view. |
| init / config | Fits | Becomes project settings; absolute paths go (below). |
| outline | Fits | Short job + review. |
| literature (ADS) | Fits | Job + review; ADS proves a paper exists, not that it's the right one. ADS token per person; ADS terms and limits to check. |
| fulltexts | Fits as uploads | See "Decided". |
| corpus (papertrail) | Fits for phase 1 | One corpus per person. papertrail is single-corpus and mid-migration; serving many corpora is phase 2. |
| figures | Fits with design/02 | Figures arrive as a push from the authors' machine (`figure-push`); requests go out to them. The server never runs the authors' scripts. |
| plotting | Fits | Diagrams only (design/02 Stage 3). |
| write | Fits | Long job (~8 min). LaTeX compiles with shell-escape off. |
| refine | Fits, needs a guard | ~20 min. Its review screen is HANDOFF recommendation #5: every added number, citation and claim listed against the input and re-checked. |
| factcheck | Fits | Fast, automatic. |
| citecheck / propose-fixes | Fits | Up to tens of minutes; one job per project at a time because the cache has one writer. Fixes are suggestions with an apply button. |
| Overleaf | Fits | The service's copy is the master. `sync.sh` already refuses to overwrite Overleaf edits (it compares with the last pushed `main.tex` and shows the diff). |

## Build the phase-2 way now

These are cheap now and a rewrite later:

1. **Storage per project.** No absolute paths in `config.json` (`refs_corpus`,
   `papertrail_python`); a project has its own work directory and refers to its owner's
   corpus by id.
2. **Keys per person** (BizRouter, ADS, Datalab), not one `.env` for the machine.
3. **Steps as jobs.** Each step writes a status JSON (input hashes, outputs, model, cost,
   errors); the page shows failures, costs and what is stale from it.
4. **An action log.** Every accept, decline, apply and hand edit is logged with who did
   it.
5. **Figures by push** (design/02 Stage 1), even though the authors' repository is on the
   same machine.
6. **One master copy of the `.tex`:** the service's copy.

## Safe to leave for phase 2

- Sign-up, login and billing (phase 1 uses each person's machine account).
- Strict isolation between users.
- Full LaTeX sandboxing (shell-escape stays off in phase 1).
- Concurrent jobs on one project, and papertrail's whole-index rebuild per ingest.
- Model providers' data-retention terms.
- papertrail serving many corpora.

## What phase 1 should test

- **Materials prepared by someone else.** So far one person prepared every materials
  set. A second group member, or a second paper, should go through materials
  preparation on the service. This is the real test of whether outside users can work.
- **Review with the agent's tools only.** At each review point the work was diffing,
  reading papers, hand fixes and logging, done by an agent with full shell access. Check
  that the agent can do the same through the pipeline commands, papertrail and git alone,
  and that every change it makes lands in the action log.

## Decisions (answered 2026-12-13)

1. **Master copy of the `.tex`:** the service's copy; Overleaf follows it.
2. **Login on the group machine:** each person runs their own instance.
3. **First interface:** API and command line first; the web page after.
4. **Agent at review points:** Claude Code / the Agent SDK with the pipeline commands,
   papertrail and git as tools.
