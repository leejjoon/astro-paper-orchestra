# Choosing which papers a manuscript may cite

Run `research` after reviewing the outline. Start with the author's own papers
or ask the catalog for candidates. Read the reasons and decide which papers the
writer can use. Neither `research` nor `review-literature` generates prose.
See [bibliographic records and compatibility](bibliography.md) for identifier
matching, publication date sources and recovery of saved reviews.

## Try the offline example

From the repository root, install the updated requirements. The
[synthetic study](examples/literature/) asks whether a velocity shift could
come from instrument drift or stellar variability. All identifiers and records
in this example are invented. Keep using `--frozen` when rerunning it.

```bash
example=design/examples/literature
work=$(mktemp -d)
python run_steps.py init --workdir "$work" --materials "$example/raw_materials" --cutoff 2026-01
cp "$example/outline.json" "$work/outline.json"
python run_steps.py research --workdir "$work" --frozen "$example/catalog.json"
cat "$work/literature_agent_output/reading_list.md"
```

Six unique papers appear. The two author papers are eligible. Both queries
found *Nightly offsets*, so it has one key and two explanations. To approve
it for use and exclude *Stellar oscillations*, append these entries under
`papers` in the example's working copy.

```bash
cat >> "$work/raw_materials/citation_policy.yaml" <<'POLICY'
  ref48170585696f:
    policy: may_cite
    sections: [Discussion]
    note: Compare the nightly offsets with the control.
  refdab1cf13ec79:
    policy: excluded
    note: A different class of target.
POLICY
python run_steps.py review-literature --workdir "$work"
python run_steps.py research --workdir "$work" --frozen "$example/catalog.json" --follow Control
cat "$work/literature_agent_output/references.bib"
```

The bibliography now has three keys. Following the control paper finds
*Stellar oscillations* again. Its exclusion survives. The required calibration
reference lacks evidence in the fixture, so the report asks for review.
See [expected selections before editing](examples/literature/expected.json)
and [the executable checks](../tests/test_literature_research.py).

## Migrate an existing manuscript

Use this path for an older workspace with `outline.json`, a citation map
and a bibliography but no reading list. It works with an edited draft and
existing refinement rounds. The migration runs offline without calling a
catalog, a writing model or a TeX compiler.

1. Preview the keys and decisions. This command leaves all files unchanged.

   ```bash
   work=work/paper1
   python run_steps.py migrate-literature --workdir "$work"
   ```

2. Check each citation key, identifier, title and decision. The command
   treats the old bibliography as a local library, checks it against the
   citation map and author inputs, and applies the publication cutoff and
   `citation_policy.yaml`. It checks citations in the template, raw draft and
   current refinement against their own bibliographies. Resolve conflicts
   before applying. Keep mandatory references and exclusions in the inputs.

   When both sources list authors, migration compares them in order before
   importing abstracts. It accepts common name formats such as `Ellen Davis`
   and `{Davis}, Ellen`. Check disagreements, including initials versus full
   names, against the paper and correct the source records before retrying.
   The reading list retains custom BibTeX `@string` definitions so later
   reviews can regenerate entries that use them.

   If an older catalog export omitted a required identifier, confirm the
   paper yourself. Supply the existing key and the DOI, ADS bibcode or arXiv
   ID with `--bind`. For example, the following uses an invented ADS record.

   ```bash
   python run_steps.py migrate-literature --workdir "$work" --bind Atlas2020=2020ApJ...123..456A
   ```

3. Repeat the same command with `--apply`, including any verified bindings.

   ```bash
   python run_steps.py migrate-literature --workdir "$work" --apply
   cat "$work/literature_agent_output/reading_list.md"
   ```

The command backs up the previous library and state in
`history/migrate-literature_*/`, then writes a library-only reading list,
citation map and bibliography under `literature_agent_output/`. The original
inputs, manuscript files, working bibliography and previous rounds stay
in place. A repeated migration leaves the reading list alone. Use
`review-literature` for subsequent policy changes.

Migration preserves citation permissions. Verify scientific support with
`review-draft` and `citecheck`. If you have `literature_passages.json`,
[replay the reviewed claims](literature-claims.md) with `literature --claims FILE`
before writing or refining. A workspace that previously ran `research`
and lost its reading list needs restoration from history.

## Supply papers at any time

After `init`, work in the project's `raw_materials/` directory. The runner
copies the input directory at initialization. It leaves these inputs intact.

| Input | How to use it |
| --- | --- |
| `references.bib` | BibTeX entries with a key, title and publication year. Include a DOI, ADS URL or arXiv eprint when available. |
| `references.txt` | One DOI, ADS bibcode or arXiv ID per line. Optionally append `\| section \| note`. Use ADS for bibcodes. |
| `papers/KEY.pdf` | Match a local PDF to its BibTeX key. A PDF with a DOI in its metadata can also be resolved by identifier. Unknown identities, conflicting matches and unreadable PDFs need review. |
| `must_cite.txt` | Existing required references in `bibcode \| intro or body \| note` format. Default placement is intro. |
| `must_cite.bib` | Required BibTeX entries. Include `intro` in keywords for Introduction placement. Otherwise the paper is for the body. |
| `citation_policy.yaml` | Optional [policy file](examples/literature/raw_materials/citation_policy.yaml). Set the author library default and per-key policy, suggested sections and note. |

Use the key shown in the reading list. `may_cite` makes the paper optional.
`must_cite` asks the writer to use it where justified. `pending_review` and
`excluded` withhold it from both writing steps. Set a new policy explicitly to
change an earlier decision. Removing a rule alone retains the previous decision.
Resolve conflicting rules or conflicting legacy requirements in the author files.
Reuse the same key for the same work. A later import with another key for a
known identifier retains the original key and records the new alias.

For a title or year correction, keep the existing BibTeX key and authors.
Rerun `review-literature` to reconcile the change offline. Check the reading
list for changes before drafting. A conflicting DOI or other strong identifier
stops the update. Check the identifier first. For a replacement, assign a fresh
BibTeX key and review the policy and evidence for that key. An exclusion with
an unknown key also stops the update. Correct the key before continuing.

## Discovery and review

| Mode | How new candidates enter the library |
| --- | --- |
| `--mode library-only` | Skip topic searches and citation discovery. Only author papers can be eligible. |
| `--mode assisted` | Keep discoveries pending until reviewed. This is the initial default. |
| `--mode automatic` | Allow a discovery when its abstract is available and it passes the matching rule for at least one current topic search. The reading list explains each decision. |

Automatic mode evaluates searches separately. It counts distinct words of
at least four characters, skipping `with`, `from`, `that`, `this`, `using` and
`what`. A paper needs to pass one of the following checks for its query.

* A mixed-case query with an uppercase term such as `HARPS` asks for a
  named instrument, survey or other identifier. At least one such term
  must appear exactly in both the title and the abstract. A match on
  “zero point corrections” alone cannot satisfy that search.
* For other queries, more than half the terms must appear in the title or
  abstract, including at least two in the abstract. Matching ignores case.

Missing abstracts, citation-only discoveries and weak matches stay pending.
Capitalization can affect the result, and an instrument name alone cannot
establish scientific relevance. Approve or exclude papers in
`citation_policy.yaml` and run `review-literature` to apply the rules offline.

Subsequent searches keep the selected mode. Explicit author decisions take
precedence. Automatic matching is a keyword heuristic. Review relevance,
method attribution and evidence yourself. The cutoff is exclusive. A paper
from the cutoff year without a known month stays withheld for review.
For example, with `--cutoff 2026-12`, a 2026 entry with `month = mar`
qualifies and one with `month = dec` stays withheld. The library accepts
BibTeX month macros, English month names and abbreviations, and numbers
from 1 to 12 with an optional leading zero. An explicit `date` can supply
the year or month (`YYYY`, `YYYY-MM` or `YYYY-MM-DD`). Invalid or conflicting
fields within an entry block it even if it is mandatory.

The library saves the catalog publication date separately in the reading
list. BibTeX dates take priority, since a catalog may report online release
before the print issue. A catalog record can supply a missing year or fill in
a missing month for the same year. For example, a June issue stays dated
June even if the catalog lists May. Offline `review-literature` reuses the
saved catalog record and checks the current author fields again. If an older
reading list lost the catalog date, rerun `research` to retrieve it.

Live `research` sends the outline's search directions, related-work queries,
citation hints and any extra `--query` values to the configured ADS or
Semantic Scholar catalog. Review queries for private details before use.
Use `--follow KEY` to request one level of references from a known paper.
Both options are repeatable. Lookups use the existing `LIT_SEARCH_BACKEND`
configuration and request up to ten records per query. Even in library-only
mode, resolving a supplied identifier can contact the catalog. PDF contents
stay local. The runner reports local PDF availability. Full-text passage
checks still require the indexed Papertrail corpus.

For **no network access**, use `--frozen PATH` with a saved catalog in the
[example format](examples/literature/catalog.json), or use `review-literature`
after discovery. An empty result array means zero matches. A missing query in
a frozen catalog or failed request records a failure and exits with code 3
after saving the partial report. Truncated pages are marked incomplete.

## Fill missing abstracts

Add `--enrich-abstracts` on the research runs where you want extra DOI lookups.
For example, to enrich your own bibliography without a topic search, run

```bash
python run_steps.py research --workdir work/paper1 --mode library-only --enrich-abstracts
```

The flag sends DOIs for current papers with blank abstracts to configured
catalogs, including papers from your own library. It sends no notes, manuscript
text or PDFs. The default order is ADS (`ADS_API_TOKEN`) then Semantic Scholar
(`SEMANTIC_SCHOLAR_API_KEY`). Only configured providers participate. Supply
`--enrich-abstracts ads` or `--enrich-abstracts s2` to use just one provider for
this step. `LIT_SEARCH_BACKEND` still controls discovery and author ID resolution.

Enrichment skips exclusions, papers blocked by date or identity checks, and
papers without a unique DOI. An empty result, missing abstract or request
failure allows another provider to try. A conflicting identifier or ambiguous
result stops the lookup for that paper. Only the abstract is copied. The
reading list records the provider and DOI, and the JSON includes identifiers
and whether the result came from a frozen catalog. Later runs reuse that
abstract in the workspace. An abstract you add to BibTeX takes precedence.

Rate limits and authentication failures stop further enrichment requests to
that provider for the run. A successful fallback records a warning. An
unrecovered request failure saves partial results and exits with code 3.
Assisted discoveries still require approval. Automatic selection sees the
new abstract before deciding. `review-literature` stays offline.

To try this locally on the example above, run

```bash
python run_steps.py research --workdir "$work" --frozen "$example/catalog.json" --enrich-abstracts
```

Frozen catalogs use `enrichment` → `ads` or `s2` → lowercase `doi:…` → list of
records. Use an empty list for a known miss. A missing page records a failed
request. The example's identifiers are invented. Always use `--frozen` with them.

## Hand off to writing

Inspect `literature_agent_output/reading_list.md`. The JSON version retains
the queries, candidate identifiers, origins, cutoff, decisions and changes.
Only eligible entries go into `citation_map.json` and `references.bib`.
Correct author files and repeat `review-literature` offline. Run `research`
again for a changed outline or a new identifier lookup. Earlier outputs are
backed up under `history/`.

When ready, run `literature` with your configured writing model. It uses the
selection for Introduction and Related Work without repeating the searches.
If you have reference excerpts, follow the [passage review guide](literature-claims.md)
to see the evidence for each sentence and revise the claims before drafting the body.
Review the generated template before `write`. If the selection changes, rerun
`literature` first. The writer checks recognized citation commands against the
eligible keys and flags missing mandatory citations. A citation still needs
source support. Use `citecheck` on the draft to review individual claims.

Before calling the writer, `write` checks the cited entries in
`latex_writeup/references.bib` against the reviewed library. It repeats the
check on the proposed draft before replacing the previous draft. A missing
key, a duplicate key or a changed paper stops the handoff. For entries
without a DOI or ADS identifier, even a formatting change can invalidate
the match. Restore the cited entries from the reviewed bibliography, or
update the author library and rerun the review and literature steps.
Edits to unrelated entries are preserved.

These controls apply to `run_steps.py`. Existing workspaces with a legacy
citation map and no library inputs can still repeat the old combined
literature step until they run `research`. The all-in-one generator and
hosted workers do not implement this review step.
