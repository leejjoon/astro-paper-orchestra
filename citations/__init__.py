"""Check every citation in a LaTeX draft against the full text of the cited paper.

The full texts live in a papertrail corpus (kb.sqlite: one node per paragraph, table,
figure caption or equation). Two ways of reading a cited paper:

  full    one model call reads the whole paper (every non-reference node, with its
          node_id) and every citation of it in the draft. The first full read of a paper
          also writes a detailed summary of it, every point tied to node_ids, which is
          saved in <corpus>/summaries/<doc_id>.json.
  routed  for a paper that already has a summary: one call reads the summary and picks,
          per citation, the passages that could support AND the passages that could
          qualify or contradict the claim; a second call judges from those passages
          plus every passage the summary lists under scope limits, things not done,
          limitations and status. Any verdict other than supported/names_only, and any
          "not enough in the excerpts", is escalated to a full read.

Routed reading is for re-checks after edits; the final pass before submission should be
a full read (--mode full).

After the model, deterministically:
  - every (citation occurrence, key) pair must get a row (asserted);
  - every quote must occur in the node it names (after normalizing markup); a verdict
    whose quotes cannot be found becomes "quote_not_found".

Verdicts: supported, partially_supported, not_supported, names_only, quote_not_found,
no_fulltext. Results are cached per (citing sentence + the sentence before it, key,
paper, model, prompt version), so editing one sentence re-checks only that sentence.
"""

from .checker import CitationChecker
from .corpus import Corpus
from .report import CheckResult

__all__ = ["CitationChecker", "Corpus", "CheckResult"]
