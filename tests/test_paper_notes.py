"""Stage B: claim-free summaries and the writer's per-paper notes.

Run from the repository root:  python -m unittest tests.test_paper_notes
"""

import json
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import citecheck, paper_notes  # noqa: E402
from methods.agents import section_writing_agent as swa  # noqa: E402

DOC = "2020A+A...600A...1S"
BIB = """@ARTICLE{Smith2020,
   adsurl = {https://ui.adsabs.harvard.edu/abs/2020A&A...600A...1S},
}
@ARTICLE{Old1984,
   adsurl = {https://ui.adsabs.harvard.edu/abs/1984sfat.book.....K},
}
@ARTICLE{Intro2019,
   adsurl = {https://ui.adsabs.harvard.edu/abs/2019AJ....158..164B},
}
"""


def make_corpus(root, n_nodes=12):
    os.makedirs(os.path.join(root, "data"))
    db = sqlite3.connect(os.path.join(root, "data", "kb.sqlite"))
    db.execute("CREATE TABLE docs (doc_id TEXT, has_fulltext INT)")
    db.execute("CREATE TABLE nodes (id INTEGER PRIMARY KEY, doc_id TEXT, node_id TEXT, kind TEXT, "
               "block_type TEXT, parent_title TEXT, page INT, text TEXT)")
    for d in (DOC, "2019AJ....158..164B"):
        db.execute("INSERT INTO docs VALUES (?, 1)", (d,))
        for i in range(n_nodes):
            db.execute("INSERT INTO nodes (doc_id, node_id, kind, block_type, parent_title, text) "
                       "VALUES (?, ?, 'leaf', 'text', 'Sec', ?)", (d, f"n{i}", f"passage {i} " + "x" * 50))
    db.commit()
    return citecheck.Corpus(root)


def point(text, *nodes):
    return {"text": text, "node_ids": list(nodes)}


SUMMARY = {"scope": [point("what it is", "n0")],
           "status": [point("planned A", "n1"), point("planned B", "n2")],
           "not_done": [point("no X", "n3"), point("no Y", "n3", "n4")],
           "limitations": [point("lim", "n5")],
           "data_and_codes": [point("code v4.0", "n6"), point("data", "n7"), point("more", "n8")]}


class Summaries(unittest.TestCase):
    def setUp(self):
        self.corpus = make_corpus(tempfile.mkdtemp())

    def test_claim_free_summary_is_marked_and_citecheck_summaries_are_not(self):
        self.corpus.save_summary(DOC, SUMMARY, "m")              # citecheck's own, in-sample
        self.assertIsNone(self.corpus.claim_free_summary(DOC))
        s = citecheck.summarize(self.corpus, DOC, lambda p: {"summary": SUMMARY}, "m")
        self.assertTrue(s["claim_free"])
        self.assertEqual(s["prompt_version"], citecheck.SUMMARY_PROMPT_VERSION)

    def test_summary_prompt_holds_no_claims(self):
        p = citecheck.summary_prompt(DOC, "PAPER TEXT")
        self.assertIn("PAPER TEXT", p)
        self.assertNotIn("CITATIONS TO CHECK", p)

    def test_no_usable_summary_fails_loudly(self):
        for bad in (None, {}, {"summary": "text"}, {"summary": {"not_done": []}}):
            with self.assertRaises(ValueError):
                citecheck.summarize(self.corpus, DOC, lambda p, b=bad: b, "m")
        self.assertIsNone(self.corpus.claim_free_summary(DOC))

    def test_passages_cycle_through_fields_and_are_capped(self):
        citecheck.summarize(self.corpus, DOC, lambda p: {"summary": SUMMARY}, "m")
        n = citecheck.writer_notes(self.corpus, DOC, max_passages=6)
        # status, not_done, limitations, data_and_codes, then round two: status, not_done (n3 taken -> n4)
        self.assertEqual([q["node_id"] for q in n["passages"]], ["n1", "n3", "n5", "n6", "n2", "n4"])
        self.assertEqual(sorted(n["points"]), sorted(citecheck.WRITER_FIELDS))
        self.assertNotIn("scope", n["points"])


class Build(unittest.TestCase):
    def setUp(self):
        self.corpus = make_corpus(tempfile.mkdtemp())
        self.cmap = {"Smith2020": {}, "Old1984": {}, "Intro2019": {}}
        self.outline = {"section_plan": [
            {"section_title": "1. Introduction", "subsections": [{"citation_candidates": ["Intro2019"]}]},
            {"section_title": "2. Method", "subsections": [{"citation_candidates": ["Smith2020", "Nope"]}]}]}

    def test_body_papers_need_a_claim_free_summary(self):
        notes, missing, body = paper_notes.build(self.cmap, BIB, self.outline, "", self.corpus)
        self.assertEqual(body, {"Smith2020"})
        self.assertEqual(missing, ["Smith2020"])
        self.assertFalse(notes["Old1984"]["fulltext"])
        self.assertTrue(notes["Intro2019"]["fulltext"])
        self.assertIsNone(notes["Intro2019"]["notes"])           # intro-only: abstract as before

    def test_every_must_cite_counts_as_body(self):
        must = "# 2020A+A...600A...1S | body | commented out\n2019AJ....158..164B | intro | wobble\n1984sfat.book.....K | body | atlas\n"
        _, _, body = paper_notes.build(self.cmap, BIB, {"section_plan": []}, must, self.corpus)
        self.assertEqual(body, {"Intro2019", "Old1984"})

    def test_notes_built_once_summarized(self):
        citecheck.summarize(self.corpus, DOC, lambda p: {"summary": SUMMARY}, "m")
        notes, missing, _ = paper_notes.build(self.cmap, BIB, self.outline, "", self.corpus)
        self.assertEqual(missing, [])
        self.assertEqual(len(notes["Smith2020"]["notes"]["passages"]), 8)


class Writer(unittest.TestCase):
    CMAP = {"Smith2020": {"title": "T", "authors": ["A"], "year": 2020, "abstract": "Abs."},
            "Old1984": {"title": "U", "authors": ["B"], "year": 1984, "abstract": "Abs2."}}

    def agent(self, notes):
        return swa.SectionWritingAgent("o", "t", "i", "l", "c", "f", "g", paper_notes=notes)

    def test_without_notes_the_prompt_is_unchanged(self):
        a = self.agent(None)
        self.assertEqual(a.system_prompt, swa.section_writing_agent_prompt)
        lib = a._format_citation_library(self.CMAP)
        self.assertIn("Abstract: Abs.\n\n--- Key: Old1984", lib)

    def test_notes_and_no_fulltext_mark(self):
        notes = {"Smith2020": {"fulltext": True, "notes": {
                    "points": {"status": [], "not_done": [point("does not fit CO2")],
                               "limitations": [], "data_and_codes": [point("uses v4.0")]},
                    "passages": [{"node_id": "n3", "text": "We do not fit CO2."}]}},
                 "Old1984": {"fulltext": False, "notes": None}}
        a = self.agent(notes)
        self.assertIn("Full text: NOT AVAILABLE", a.system_prompt)
        lib = a._format_citation_library(self.CMAP)
        self.assertIn("What it does NOT do or claim:\n    - does not fit CO2", lib)
        self.assertIn("[n3] We do not fit CO2.", lib)
        self.assertNotIn("Only proposed or planned", lib)
        self.assertIn("Abstract: Abs2.\nFull text: NOT AVAILABLE", lib)


if __name__ == "__main__":
    unittest.main()
