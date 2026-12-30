"""citecheck.propose_fixes: how a proposed edit's re-check sets its status.

Run from the repository root:  python -m unittest tests.test_propose_fixes
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import citecheck  # noqa: E402

TEX = r"We use plane-parallel layers \citep{Clough2005}. Other text."
ROW = {"verdict": "not_supported", "key": "Clough2005", "claim_id": "c1", "line": 1,
       "attributed_claim": "plane-parallel", "explanation": "not in the paper", "evidence": [],
       "paragraph": TEX}


def propose(kind, new, checked):
    old = r"We use plane-parallel layers \citep{Clough2005}."
    llm = lambda p: {"kind": kind, "old": old, "new": new, "rationale": "r"}
    return citecheck.propose_fixes([ROW], TEX, llm, lambda t, probe: checked, log=lambda *a: None)[0]


class Status(unittest.TestCase):
    def test_dropping_the_only_citation_passes(self):
        f = propose("drop_citation", "We use plane-parallel layers.", [])
        self.assertEqual(f["status"], "passes (no citation left in the sentence)")

    def test_a_narrowed_sentence_that_finds_no_citation_does_not_pass(self):
        f = propose("narrow", "We use layers.", [])
        self.assertEqual(f["status"], "does not pass the re-check")

    def test_recheck_verdicts_decide(self):
        ok = propose("narrow", r"We use layers \citep{Clough2005}.", [{"key": "Clough2005", "verdict": "supported", "explanation": ""}])
        bad = propose("narrow", r"We use layers \citep{Clough2005}.", [{"key": "Clough2005", "verdict": "partially_supported", "explanation": ""}])
        self.assertEqual(ok["status"], "passes")
        self.assertEqual(bad["status"], "does not pass the re-check")


if __name__ == "__main__":
    unittest.main()
