# <div align="center">🎻 PaperOrchestra: A Multi-Agent Framework for Automated AI Research Paper Writing</div>
<div align="center">Yiwen Song<sup>1</sup>, Yale Song<sup>1</sup>, Tomas Pfister<sup>1</sup>, and Jinsung Yoon<sup>1</sup></div>
<div align="center"><sup>1</sup>Google Cloud AI Research</div>
<br><br>

PaperOrchestra is a multi-agent framework for automated AI research paper writing. It flexibly transforms unconstrained pre-writing materials (ideas and experimental logs) into submission-ready LaTeX manuscripts, including comprehensive literature synthesis and generated visuals, such as plots and conceptual diagrams.

Acting like an orchestrated team of specialized agents, it handles outline generation, literature review, section writing, content refinement, and plotting to close the gap between raw research materials and submission ready papers.

<div align="center">
  <img src="assets/overview.png" alt="PaperOrchestra Overview" width="90%"/>
</div>

**This fork helps researchers turn their own materials into manuscripts they can verify, one step at a time.**
Read the [project vision and success criteria](VISION.md) or start with the
[SciCollab integration handoff and offline factcheck example](design/README.md).
Try the [staged outline worker](integrations/scicollab/outline.md#staged-outline-for-short-research-notes)
for short research notes with source-linked results.
Use the separate [astronomy benchmarks](https://github.com/leejjoon/astro-paper-orchestra-benchmarks)
to score materials inventories and outlines offline or inspect the
[published outline results](https://github.com/leejjoon/astro-paper-orchestra-benchmarks/blob/main/results/README.md).

## Key Features

- **Multi-Agent Pipeline**: Orchestrates specialized agents (Outline, Literature Review, Section Writing, Content Refinement, Plotting) for end-to-end paper generation.
- **Comprehensive Literature Synthesis**: Automatically searches, prioritizes, and integrates relevant literature into the manuscript.
- **Visuals Generation**: Generates plots and supports the inclusion of conceptual diagrams.
- **LaTeX Automation**: Produces submission-ready LaTeX manuscripts adhering to target conference templates.

## Installation

1.  **Environment Setup**: The project relies on a Conda environment named `paper_orchestra`. You can set up a similar environment with Python 3.11 and install the required dependencies.
    ```bash
    conda create -n paper_orchestra python=3.11
    conda activate paper_orchestra
    pip install -r requirements.txt
    ```

2.  **Environment Variables**: Create a `.env` file in the root of the project and add your API keys:
    ```env
    # Add keys if you have them, otherwise leave them empty
    # You need to specify related keys if you want to use the model
    # For example, if you want to use Gemini models, you need to specify either VERTEX_AI_PROJECT and VERTEX_AI_LOCATION, or GEMINI_API_KEY
    # If you want to use OpenAI models, you need to specify OPENAI_API_KEY
    
    SEMANTIC_SCHOLAR_API_KEY=your_semantic_scholar_api_key
    OPENAI_API_KEY=your_openai_api_key
    VERTEX_AI_PROJECT=your_vertex_ai_project
    VERTEX_AI_LOCATION=your_vertex_ai_location
    GEMINI_API_KEY=your_gemini_api_key

    # Optional: verify citations with NASA ADS / SciX instead of Semantic Scholar
    # (recommended for astronomy). When ADS_API_TOKEN is set, ADS is used by default
    # and references.bib uses ADS's BibTeX (AAS journal macros such as \apj).
    ADS_API_TOKEN=your_ads_api_token
    # LIT_SEARCH_BACKEND=ads   # or s2

    # Optional: run all LLM calls through an OpenAI-compatible gateway (BizRouter,
    # OpenRouter, LiteLLM, vLLM, ...) instead of Google. No Gemini/Vertex/OpenAI keys
    # are needed then; any model the gateway offers (Gemini, GPT, Claude, ...) can be used.
    # PAPER_ORCHESTRA_LLM_BACKEND=openai-compatible   # google (default without a base URL),
    #                                                 # openai-compatible (default with one),
    #                                                 # or a preset: bizrouter
    PAPER_ORCHESTRA_LLM_BASE_URL=https://gateway.example/v1   # a preset may supply it
    PAPER_ORCHESTRA_LLM_API_KEY=your_gateway_api_key
    # How the literature step's web search is requested (none: the step fails rather
    # than running without search; the bizrouter preset defaults to
    # model:google/gemini-3.1-pro-preview:search):
    #   suffix:<s>   append to the model id     e.g. suffix::online (OpenRouter)
    #   model:<id>   a dedicated search model   e.g. model:perplexity/sonar-pro
    #   body:<json>  extra request fields       e.g. body:{"web_search_options":{}}
    # PAPER_ORCHESTRA_LLM_SEARCH=suffix::online
    # Model names are passed through unchanged; map pipeline names to gateway ids with
    # PAPER_ORCHESTRA_LLM_MODEL_ALIASES=gemini-3-flash=google/gemini-3-flash,...
    # (the bizrouter preset adds google/, openai/, anthropic/ prefixes itself).
    # PDFs are sent as page images + extracted text (_PDF_DPI 100, _PDF_MAX_PAGES 40).
    # Requests over PAPER_ORCHESTRA_LLM_MAX_REQUEST_MB have their images re-encoded as
    # JPEG and scaled down to fit (no limit by default; 8 for bizrouter, which answers
    # larger bodies with HTTP 413).
    # PAPER_ORCHESTRA_LLM_MAX_REQUEST_MB=8
    # A gateway with other quirks (model names, parameters, image API) is a Provider
    # subclass registered in utils/llm_gateway.py (see BizRouterProvider).

    # if you want to run demo and send emails to yourself at the end, set these 2 fields as well
    SMTP_EMAIL=your_email
    SMTP_PASSWORD=your_password
    ```

## Dataset

The dataset used for paper generation is **not included** in this code repository. It will be released separately at a later date.
Once available, you should download the dataset and place it under the `datasets/` directory.

## Usage

You can run the paper generation pipeline using the provided bash script or directly via the Python CLI.

### Using the Bash Script
```bash
./paper_writing_cli.sh
```

### Using the Python CLI directly
```bash
python paper_writing_cli.py \
  --raw_materials_dir /path_to_your_raw_materials/ \
  --latex_template_dir /path_to_your_latex_template/ \
  --output_dir /path_to_your_output_folder/ \
  --use_plotting true
```

### Key Arguments
*   `--raw_materials_dir`: (Required) Directory containing the raw materials (e.g., idea and experimental log).
*   `--latex_template_dir`: (Required) Directory containing the LaTeX template (e.g., `templates/cvpr2025`).
*   `--output_dir`: Directory to output the generated paper. If not specified, an automatic folder with a timestamp is created.
*   `--use_plotting`: Enable the plotting agent workflow to generate figures from code (Default: `False`).
*   `--writer_model_name`: LLM for writer and literature agents.
*   `--reflection_model_name`: LLM for reflection agents.

### Step-by-step runner (review between steps)
`run_steps.py` runs the same agents one step at a time in a work directory, so each step's output can be
reviewed and edited before the next step uses it. Reruns back up overwritten files to `<workdir>/history/`.
```bash
python run_steps.py init --workdir work/paper1 --materials my_materials --template templates/aastex7 --cutoff 2026-11
python run_steps.py add-figure --workdir work/paper1 --file fig1.pdf --caption "..."   # your own figures
python run_steps.py materials --workdir work/paper1    # offline, before generating an outline
python run_steps.py outline    --workdir work/paper1   # -> outline.json
python run_steps.py review-outline --workdir work/paper1  # offline, also after manual edits
python run_steps.py research --workdir work/paper1     # discover papers and inspect reading_list.md
# Edit work/paper1/raw_materials/citation_policy.yaml to approve or exclude papers.
python run_steps.py review-literature --workdir work/paper1  # offline selection and bibliography
python run_steps.py literature --workdir work/paper1   # write Intro + Related Work
python run_steps.py plotting   --workdir work/paper1   # optional: generated figures
python run_steps.py write      --workdir work/paper1   # -> latex_writeup/raw_draft_paper.tex/.pdf
python run_steps.py review-figures --workdir work/paper1  # offline figure and panel checks
python run_steps.py refine     --workdir work/paper1 --rounds 1   # -> refine/round_N/ (built with the input's own .bib, classes, figures)
#   refine rewrites with reflection_model and reviews with review_model (config.json or --review-model);
#   set review_model to another model family so the reviewer is not checking its own work
python run_steps.py status     --workdir work/paper1
```
Each model step writes `<workdir>/logs/<time>_<step>.status.json` with its problems. A sub-step that
produced nothing (for example a review that got an HTTP error) is an error: the step exits with code 3
and prints the errors, even though its output files exist. A fallback (a failed paper lookup) is a warning.
Tests: `python -m unittest tests.test_fail_loudly` (no network).
#### Reviewing proposed revisions

Use [the velocity example](design/examples/velocity/revisions/README.md) to
review a scientific correction separately from wording and formatting.
This path gives the author control over every edit. The existing `refine`
command runs the automated rewrite and scoring loop.

```bash
python run_steps.py propose-revisions --workdir work/paper1 --findings review.json
# Read refine/proposals/ID/review.md, proposed.tex and proposed.diff first.
python run_steps.py apply-revisions --workdir work/paper1 --review ID \
    --accept detection --reject tone --defer spacing --build
```

Use [the saved JSON format](design/examples/velocity/revisions/findings.json)
for an offline review. With no `--findings`, the configured review model
(falling back to the reflection model) receives the draft text, idea,
experimental log and open questions. This can incur charges. Override it
with `--model`. This is a text review. Inspect the PDF for layout and use
`review-figures` and `citecheck` for plots and full papers.

Each finding needs a unique ID, an exact, unambiguous old passage, a
replacement, category, severity, reason and either an exact source quote
or explicit null evidence. Incomplete or invalid responses produce a failed
status and cannot be applied. Generate a new proposal after correcting them.
Use the latest review ID and decide every finding exactly once. Changed
source files, modified proposal files and changed lines containing an
accepted edit require a new review. Other author edits carry forward.

`apply-revisions` works offline. It preserves the input and writes
`refine/round_N/decisions.json`, `accepted.diff` and `final_refined_paper.tex`.
The new round becomes current. With `--build`, a failed PDF build leaves
the previous manuscript current. Only compile trusted TeX. Run
`review-draft` on the new version to check for outstanding evidence gaps.

#### Reviewing author figures

Register an existing plot with `add-figure`. Optional `--data`, `--script`,
`--values` and `--provenance` record the inputs and origin of that revision.
Run `review-figures` before or after writing to inspect `figure-review.md`
and `figure-review.json`. The [worked velocity example](design/examples/velocity/figures/README.md)
shows how to check a panel against exact values and review a replacement.

#### Reviewing materials and outlines without model calls

After `init`, register any author figures and run `materials`. Read `materials.md` for
source lines, figures, required references and open questions. The same inventory
is in `materials.json`. Correct the inputs in `<workdir>/raw_materials/` and rerun.
The reports are optional and have no effect on author approval or later inputs.

For [measurement tables and evidence links](design/07-outline-evidence.md), record
the quantity, method, value and unit together. Astronomy outlines link section
bullets to passages, measurements or figure captions. Review calculations and
author questions separately. Correcting a source can invalidate earlier links.

The outline agent selects astronomy instructions for AASTeX and Open Journal of
Astrophysics. Run `review-outline` on a saved `outline.json` to write
`outline-review.md` with linked excerpts and `outline-review.json` with
source coordinates. Check the warnings against the original measurements and
literature. Literal comparisons can flag a valid derived value or miss swapped
measurements. Both review commands work without API keys or the SciCollab SDK.
See the [materials worker](integrations/scicollab/materials.md) and
[outline worker](integrations/scicollab/outline.md) for hosted runs.

#### Choosing papers before drafting

If your workspace already has a draft and a citation map but no reading list,
[preview the offline migration](design/literature-research.md#migrate-an-existing-manuscript)
with `python run_steps.py migrate-literature --workdir work/paper1` before running
discovery. Review the keys, then repeat with `--apply` to keep the existing prose.

Bring your own BibTeX library and use `research --mode library-only` to skip discovery.
The default assisted mode keeps discovered papers pending until you approve them.
Add `--enrich-abstracts` to look up missing abstracts by DOI in ADS and then
Semantic Scholar. This includes author papers. Use `--enrich-abstracts ads`
to restrict these extra lookups to ADS.
The [reading list guide](design/literature-research.md) includes a synthetic astronomy
example that runs without API keys or model calls. It explains the selection modes,
how to follow references and how to change your decisions between searches.

For [passage-based drafting](design/literature-claims.md), supply a frozen
collection of excerpts in `raw_materials/literature_passages.json`. The
`literature` step pairs each sentence with an author record or reference
passage. Inspect `literature_agent_output/literature_claims.md` before `write`.
The guide includes an offline example that separates a calibration method
from the author's measured velocity and software version.

#### Building an editable first draft

Use `write --from-outline` for an offline draft assembled from linked
observations, measurement tables and registered plots. The
[AASTeX walkthrough](design/examples/velocity/writing/README.md) shows where
to put the `% ORCHESTRA` markers in your template. Omit `--from-outline`
to use the configured writer model. Both paths run an offline evidence review
and check the PDF build. On a build error, inspect
`latex_writeup/raw_draft_paper.build.log` alongside the editable TeX.

#### Checking the draft against its sources
```bash
python run_steps.py factcheck --workdir work/paper1          # numbers in the draft vs. materials, figure text
python run_steps.py fulltexts --workdir work/paper1          # fetch the library's full texts; list the rest
python run_steps.py citecheck --workdir work/paper1 --mode full [--propose-fixes]
python run_steps.py review-draft --workdir work/paper1       # offline review before editing
python run_steps.py citefix   --workdir work/paper1 --apply <id> ...
```

Start with `review-draft` for an **offline evidence review**. It writes
`<draft>_review.md` and `<draft>_review.json` beside the latest draft. It
reruns the numerical check and reads saved citation results. It makes no
model calls, publishes nothing and leaves the manuscript untouched. Previous
reviews go into the workspace history. Run it again after edits.

- **Measurements** lists discrepancies against the author materials. Check
  the source of each value, particularly on lines that also cite a paper.
  A matching quantity in a verified passage gives you a place to check
  the sample and attribution. The warning stays visible for paraphrases.
- **Quoted literature values** lists otherwise missing numbers when a single
  cited sentence matches a complete sentence in the indexed paper and a
  verified quote from a saved full read. Review the
  wording, attribution and sample before reuse. These entries have their own
  JSON list and count, `literature_measurements`, with links to the claim
  and evidence node. Standalone `factcheck` still reports the missing values.
- **Literature claims** pairs each citation with its sentence, reading-list
  policy and author note when available. Inspect the verdict, explanation
  and verified quotations. Author confirmations appear separately.
- **Missing evidence and permissions** highlights absent required papers,
  citations outside the selection and gaps in opening review. The report
  includes the original author records and paper passages only while the
  reviewed opening and inputs still match.

Use `--tex path/to/draft.tex` to pick a draft, `--sources` for extra numerical
records or `--cite-report path/to/report.json` for a labeled check. A missing,
partial or outdated citation report leaves unmatched citations incomplete.
The offline review checks saved evidence against the draft and bibliography
without rereading the corpus.

To read the draft alongside the cited papers, run
`python run_steps.py review-draft --workdir work/paper1 --papertrail`.
Open `<draft>_papertrail.json` in **Verify citations → Manuscript** in Papertrail
using the corpus from `citecheck`. Each citation has its own explanation and
links to the passages with verified quotations. Unmatched claims remain visible.
The export includes manuscript text, explanations and literal excerpts. It stays
local until you share it. Inspect the file for private draft text before sharing.
Author confirmation notes stay in the local review. If a quotation matched only
after normalization, or a saved check lacks literal evidence, the export marks
the claim unchecked. Refresh older reports with `citecheck --report-only`.
Regenerate it after changing the draft or bibliography. **Save review** in
Papertrail downloads a separate copy with the reviewer's decisions and notes.

For papers without an ADS identifier or DOI, it compares the individual
BibTeX entry with the one recorded by `citecheck`. Reformatting that entry
can invalidate the comparison. Older reports without this record leave
those citations incomplete. If a key now refers to a different paper,
review its author confirmation before rerunning `citecheck`.
Use `citecheck --mode full --no-publish` to
check the papers without publishing, then run `review-draft` again.

The default `citecheck --mode auto` can use excerpts when a summary exists.
Numerical warnings stay visible for excerpt-only verdicts. Both direct full
reads and escalations from excerpts to a full read qualify for the stricter
sentence check. If an existing report lacks that check, refresh it locally
with `citecheck --report-only` against the indexed corpus, then rerun
`review-draft`. A stale reading list must also be reviewed before a value
can move out of the warning list.

The [worked example](design/literature-claims.md#run-the-example-offline)
starts with an author-approved selection and saved opening.

`factcheck` compares numbers with the supplied materials. It flags missing
values, sign changes and conflicts between known units (m/s, cm/s, km/s,
ppm and percent). It recognizes adjacent value and unit cells in Markdown
source tables and common LaTeX spellings such as `$-$7.3 km s$^{-1}$`.
It checks the decimal place of the value and symmetric uncertainty in
the same recognized unit. For example, shortening `+7.30` to `+7.3`
raises a precision warning. Exact unit conversions are compared numerically.
The checker also compares K, mag, dex and days in their own units. For
unrecognized units, check the sample, method and precision manually.
For the [velocity example](design/examples/velocity), it checks the generated
Results sentences and table against individual log rows, including sample,
method, uncertainty convention and status. Plot inputs supply sample and
uncertainty convention when those records are the available evidence.
See the [paired tests and limits](design/scientific-validation.md#paired-manuscript-checks-for-10).

The checker keeps findings on lines with citations visible for
review. Check who measured each value and use `citecheck` for claims about
other papers. A matching value can still refer to a different sample.

`fulltexts` fetches full texts for every paper in the writer's library, publisher-direct
(arXiv only for papers that exist only on arXiv), and writes `<workdir>/wanted_fulltexts.json`
listing what is still missing. Open it with papertrail's inbox page
(`papertrail inbox --wanted <workdir>/wanted_fulltexts.json`) to drop in hand-downloaded
files and convert them, or use it from a terminal (`papertrail inbox list`, `add <files>`,
which matches each file to its paper by DOI, and `convert`). Both ask before converting
more than `convert_ask_above` (config.json, default 30) papers at once.

Failed downloads are recorded in `<corpus>/sources/manifest.json` and skipped
on later runs. After correcting a DOI or upgrading from an older version that
misread lowercase arXiv DOIs, run
`python run_steps.py fulltexts --workdir work/paper1 --retry-failed`.
This preserves local EPUBs and PDFs and refreshes the wanted list.

`citecheck` reads every cited paper's full text, never an abstract or the model's memory. Papers
come from a [papertrail](https://github.com/leejjoon/papertrail) corpus (`refs_corpus` and
`papertrail_python` in `<workdir>/config.json`). Publisher EPUB/PDF files are fetched directly
when the publisher allows it; papers it can't fetch are listed for you to download by hand.
- Each citation gets a verdict (supported, names_only, partially_supported, not_supported,
  quote_not_found, no_fulltext, author_checked) with verbatim quotes. A script checks each quote
  against the paper's text.
- Each prompt identifies the sentence to check, including any explanation
  introduced by a colon, and supplies its paragraph for context.
  Verdicts are cached by citation, section and paragraph context, then re-verified against the current index. The first
  run after the v4 citation context update reads citations again and may incur model charges.
  Use `--fresh` to re-read everything or `--report-only` to regenerate the last report.
- The report (`<draft>_citecheck.md`) ends with a "Supporting evidence" section. For each
  citation it gives the draft sentence and every quote with its section, paragraph id and page
  in the cited paper.
- The checker saves local reports before publishing answers to Papertrail. Set
  `papertrail_python` in the workspace config to publish clickable quotes or
  pass `--no-publish` for a local run. Missing configuration gives a warning
  and keeps the run local. A failed publication returns exit code 3 and
  leaves the local reports and proposed fixes available.
- A retry with `--keys A B` writes `<draft>_partial_citecheck.md` and its JSON
  sibling. With `--label retry` the prefix becomes `<draft>_retry_partial`.
  Use `--report-only --keys A B` to refresh the saved partial report.
  Omit `--keys` to refresh the complete report. Neither command calls a model.
  Use `review-draft --cite-report PATH` or `citefix --report PATH` to select
  that JSON file. Run a complete check again to include the cached results.
- `--propose-fixes` drafts a minimal edit for each flagged citation and re-checks it with a full
  read. Check that the proposed sentence still describes your work accurately.
  In earlier trials two of thirteen edits changed the method's description.
- `citefix --apply ID1 ID2` saves your selections in a new sibling file named
  `<draft>_corrected.tex` (then `_corrected_2.tex`, etc.). It preserves the input
  draft and proposal report. Each selected passage must occur exactly once in
  the original. Overlapping edits stop the operation before it creates a file.
  Use `--tex PATH` to select the corrected draft in later commands.
- By default, `citefix` reruns the offline draft review. It reuses only current
  citation evidence. Changed claims and citations shifted by earlier edits
  can appear as unchecked because the review uses exact source positions.
  For full-text review,
  add `--recheck` and, if needed, `--corpus PATH`. This runs `citecheck` in full
  mode on the entire corrected draft, bypasses cached verdicts and may incur
  model charges. It saves reports locally and skips Papertrail publication.
  If the full read fails, the new draft still gets an offline review.
- Papers with no full text that the authors vouch for go in
  `<workdir>/citecheck_author_checked.json` (`{key: note}`).
- The report also lists "Numbers not in the cited paper": numbers in the clause around a citation
  that occur nowhere in the cited paper's text, usually this work's own value put inside a
  citation. It is a hint, not a verdict (no model call); the step records a warning when any are found.
- The model is `citecheck_model` in `<workdir>/config.json` (default: `writer_model`); `--model`
  overrides it for one run. The cache is per model, so switching models re-reads everything.
  On 223 labelled citations (2026-12-11), Gemini 4 Hydrogen kept 21 of 22 earlier Gemini 4 Neon
  flags, as a fresh Neon run did, at about 2.7× the speed. It was more lenient on a grouped
  citation (one real miss) and gave one false flag. Hydrogen suits routine runs; do the final
  run before submission with `--model google/gemini-4-neon --fresh`. `--propose-fixes` was not
  tested with Hydrogen.
- `--mode routed` (summary-guided excerpts) is experimental.

Experimental, off by default: per-paper notes for the writer (`design/01-passages-for-the-writer.md`,
stage B). It didn't reduce citation errors in four trial drafts.
```bash
python run_steps.py summaries --workdir work/paper1 [--keys K ...] [--force] [--workers 4]
python run_steps.py write     --workdir work/paper1 --paper-notes [--corpus <papertrail corpus>]
```
`summaries` writes a claim-free summary (made without any draft citations, marked `claim_free`) for
every library paper with full text. `write --paper-notes` (or `"writer_paper_notes": true` in
config.json) gives the writer more than the abstract for each paper it can cite in the body: every
must-cite plus the outline's candidates outside the Introduction. It gets that paper's guard points
(status, not done, limitations, data and codes) and up to 8 verbatim passages. Papers without a
full text are marked "Full text: NOT AVAILABLE". The writer prompt grows about 4×.

`templates/aastex7` is an AAS journals (AASTeX v7.0.1) template with astronomy-specific writing guidelines. `templates/openjournal` is the same for The Open Journal of Astrophysics (`openjournal.cls`, with `aasjournalmacros.sty` so ADS BibTeX journal macros resolve, and `aasjournal.bst`).

### Using the pipeline from Python

Existing work directories, CLI flags and report formats still work. After `init`, edit
`latex_writeup/template.tex` before the first literature run. That run saves the unfilled
input in `template_skeleton.tex`. Later literature runs start from the skeleton and back
up the current template and bibliography under `history/` before replacing them.

The `pipeline` package separates workspace management, drafting, figures, refinement
and verification. Use `run_step` for the same status logs and exit codes as the CLI.
Run one step at a time in a process because the agents share a problem recorder.

```python
from pipeline import Workspace
from pipeline.refinement import refine
from pipeline.runner import run_step

work = Workspace.open("work/paper1")
code = run_step(work, "refine", refine, rounds=1)
if code:
    raise RuntimeError("Review the step status in the workspace logs")
print(work.latest_draft())
```

### Checking an independent LaTeX manuscript

The `citations` package needs an indexed Papertrail corpus and a callable that accepts
a prompt and returns the model's parsed JSON dictionary. The following example uses
the repository's model configuration. You can supply your own callable instead.

```python
from pathlib import Path
from citations import CitationChecker, Corpus
from utils.llm_backend_utils import call_llm_with_text_prompt

model = "google/gemini-3.1-pro-preview"

def ask(prompt):
    return call_llm_with_text_prompt(
        prompt, model, generation_configs={"temperature": 0.0},
        check_parsed_response_not_none=False,
    ).get("parsed_response")

with Corpus("refs_corpus") as corpus:
    checker = CitationChecker(corpus, ask, model, "citecheck_cache.json")
    result = checker.check(Path("draft.tex").read_text(), Path("references.bib").read_text())
    counts = result.write_report("draft_citecheck.md", tex_path="draft.tex")
    print(counts)
```

This writes Markdown and JSON locally. Python checks default to `mode="full"`.
The CLI defaults to `--mode auto`. A full check can reuse verified full reads,
including escalated reads. It rereads excerpt-only verdicts and old cache entries
for repeated identical citation commands on one line. Use `fresh=True` or `--fresh`
to bypass all cached verdicts.

Install the test dependencies with `python -m pip install -r requirements-test.txt`
and run the offline suite from the repository root with `python -m unittest discover -s tests`.
See [offline property tests](tests/README.md) for focused runs and failure replay.

### Interactive Demo

We provide an interactive Streamlit demo for the paper generation pipeline. For instructions on how to run and use it, please refer to the [README.md](frontend/README.md) in the `frontend` directory.

## Project Structure

*   `autoraters/`: Contains scripts for automated evaluation.
*   `methods/`: Core logic for agents and pipeline execution.
*   `templates/`: LaTeX templates for target conferences, you can add your own template by creating a new subfolder under this directory.
*   `utils/`: Utility functions for API calls, PDF handling, etc.

## Citation

If you find this repo or our paper helpful, please cite it as follows:

```bibtex
@article{song2026paperorchestra,
  title={PaperOrchestra: A Multi-Agent Framework for Automated AI Research Paper Writing},
  author={Song, Yiwen and Song, Yale and Pfister, Tomas and Yoon, Jinsung},
  journal={arXiv preprint arXiv:2604.05018},
  year={2026}
}
```

# Disclaimer

This is not an officially supported Google product.
