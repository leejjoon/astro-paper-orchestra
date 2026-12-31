# Bibliographic records and compatibility

A paper's library identifiers determine whether observations can be merged.
Its corpus location tells the writer and citation checker where to read the
full text. Keep both when moving a manuscript between workspaces.

## Who reads each record

| Stage | Shared interface | Decision |
| --- | --- | --- |
| Author files and migration | [parse_bibtex](../citations/records.py) | Expand fields and custom strings once, retain the individual source entry and reject duplicate keys. |
| Author lists, PDF metadata and catalog pages | [identifier and compatible_ids](../citations/records.py) | Recognize whole identifiers and reject contradictory observations for one scheme. Only the research pipeline performs catalog lookups. |
| Rediscovery and offline review | [resolve_publication and publication_issue](../citations/publication.py) | Recompute effective dates from author fields and saved observations before matching and selection. |
| Migration, writing and refinement | [bib_identities and changed_references](../citations/bibliography.py) | Compare each cited key with its reviewed work, including additional identifiers. |
| Writer notes, citecheck and draft review | [bibliography](../citations/bibliography.py), [checker](../citations/checker.py) | Locate the indexed text and check the identity attached to saved evidence. |
| Downloads and inbox | [bib_papers](../citations/bibliography.py), [fulltext_fetch](../utils/fulltext_fetch.py) | Use the same corpus location and DOI. Only an arXiv DOI selects the arXiv download route. |

The parser uses the project's existing `bibtexparser` 1.x grammar. Its private
`_expr` hook supplies source positions for exact entry slices, including tabs,
adjacent entries and nested braces. Keep the boundary tests when upgrading.
No library can confirm that a plausible DOI and an ADS record describe the
same work from syntax alone. Verify uncertain matches against the paper.

## Identifier comparison

I tested IDUtils 1.7.2 in an isolated Python 3.11 environment with
`detect_identifier_schemes(value)` and `normalize_pid(value, scheme)`.
These examples use synthetic records.

| Input | IDUtils observation | Paper Orchestra requirement |
| --- | --- | --- |
| `https://doi.org/10.1234/Ab.C-01` | DOI with case retained | Lowercase for library matching and preserve original spelling for legacy file paths |
| `2020A&A...600A...1S` | ADS | Preserve the bibcode and use `+` for `&` in corpus paths |
| `https://ui.adsabs.harvard.edu/abs/2020A%26A...600A...1S` | URL | Decode the ADS bibcode on the recognized host |
| `astro-ph/0601234v2` | Versioned arXiv identifier | Match by work, preserve versions for download URLs |
| `https://arxiv.org/abs/2507.06357v2` | URL | Recognize the abstract URL as an arXiv identifier |
| `2507.06357v0` | arXiv | Reject version zero |
| `10.1234/x 10.1234/y` | DOI and handle | Reject the ambiguous value |
| `10.48550/arXiv.2507.06357/extra` | DOI and handle | Reject the malformed arXiv suffix |

Keep the project-specific checks in one module. IDUtils would still need
additional validation and URL handling for these cases. The comparison
introduces no application dependency.

## What to check in an existing workspace

- Review `entry`, `catalog_publication` and `publication_sources` in the reading
  list. The last field is added on the next research or review run. An author
  month takes precedence over an online publication date. A catalog can fill
  a missing month in the same year. Conflicting author dates block selection.
  Correct the author file and rerun research for a new title-only match.
- Keep a unique citation key across the two author BibTeX files. Use the
  citation policy to mark one entry mandatory. Correct malformed values,
  undefined macros or conflicting IDs in the original sources before retrying.
  A malformed bibliography can prevent the checker from resolving any entry.
  Duplicated keys and incompatible works sharing one corpus path are withheld
  from lookup. Verify the correct publication before using a fresh key or
  [migrating a verified binding](literature-research.md#migrate-an-existing-manuscript).
- ADS paths under `/abs/` retain priority, including the Strasbourg mirror.
  Fragment links under `/#abs/` contribute an ADS identifier but keep an
  existing DOI location. DOI-backed corpus IDs keep their original case,
  escaped underscores and slash-to-underscore mapping. Matching and publisher
  links use unescaped underscores. An explicit bibcode can resolve an
  entry without a DOI or ADS URL. A bare eprint can identify a work for
  research when it matches arXiv syntax. Other archive entries such as HAL
  remain in the source fields without being treated as arXiv identifiers.
  Keep existing file names, author BibTeX and review reports. If a newly
  resolved macro or corrected identifier points elsewhere, verify the source
  and reindex the right document before repeating citecheck.
- New saved verdicts have a `paper_binding` derived from canonical IDs or, for
  entries without a corpus location, expanded fields. Exact-entry hashes
  still protect author confirmations. Older reports and caches lack the
  additional binding and retain the earlier document and context checks.
  If macros or extra identifiers changed since an old review, rerun citecheck
  with `--fresh` and then review the draft again.

## Offline comparison for #25

The [public example](literature-research.md#try-the-offline-example) used the
saved catalog, a January 2026 exclusive cutoff and a new workspace per mode.
Compared with `8bc73b2`, eligibility, identifiers, decision reasons and issues
were identical both before and after offline review.

| Mode | Eligible | Withheld |
| --- | ---: | ---: |
| Library only | 2 | 0 |
| Assisted | 2 | 4 |
| Automatic | 4 | 2 |

The [standalone benchmark](https://github.com/leejjoon/astro-paper-orchestra-benchmarks/tree/d71681b)
used the same synthetic inputs as the earlier run on `67d996e`, which has the
same application code as the baseline. From that checkout, run
`python -B -m adapters.literature --app ../paper-orchestra --out "$(mktemp -d)/discovery"`.
All four case evaluations matched exactly. Assisted, automatic, reviewed and
outage selected 1, 4, 3 and 1 papers respectively. No selected paper was a
false match and no expected selection was missing. The broader discovery
candidate lists still include distractors.

The 27 fixed verification fixtures also produced identical key-to-document
mappings via `bib_bibcodes`. This comparison covered index lookup only.
No catalog or model was contacted. See [the replay guide](../tests/README.md)
and [record tests](../tests/test_bibliography.py) for regression coverage.
