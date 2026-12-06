"""citecheck flags numbers next to a citation that the cited paper never gives.

Run from the repository root:  python -m unittest tests.test_cited_numbers
"""

import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import citecheck  # noqa: E402


def corpus_with(doc_id, texts):
    root = tempfile.mkdtemp()
    os.makedirs(os.path.join(root, "data"))
    db = sqlite3.connect(os.path.join(root, "data", "kb.sqlite"))
    db.execute("CREATE TABLE docs (doc_id TEXT, has_fulltext INTEGER)")
    db.execute("CREATE TABLE nodes (id INTEGER PRIMARY KEY, doc_id TEXT, node_id TEXT, kind TEXT, "
               "block_type TEXT, parent_title TEXT, page INTEGER, text TEXT)")
    db.execute("INSERT INTO docs VALUES (?, 1)", (doc_id,))
    for i, t in enumerate(texts):
        db.execute("INSERT INTO nodes (doc_id, node_id, kind, block_type, parent_title, text) "
                   "VALUES (?, ?, 'leaf', 'paragraph', 'S', ?)", (doc_id, f"{i:04d}", t))
    db.commit()
    db.close()
    return citecheck.Corpus(root)


class CitedClause(unittest.TestCase):
    def test_bracket_note_and_clause(self):
        s = r"We fit the atlas ⟦\citep[598 page-epochs;][]{H95}⟧, and our own residual is 1.1\%."
        self.assertIn("598", citecheck.cited_clause(s))

    def test_stops_at_semicolon(self):
        s = r"The line list ⟦\citep{A}⟧; we then find 0.35\% at deep pixels."
        self.assertNotIn("0.35", citecheck.cited_clause(s))

    def test_latex_numbers_are_normalised(self):
        self.assertEqual(citecheck._plain_numbers(r"$R \approx 45{,}000$ in 2014"), {"45000"})


class FlagNumbers(unittest.TestCase):
    def setUp(self):
        self.corpus = corpus_with("2010X", ["IGRINS has a resolving power of 40,000 over H and K."])

    def row(self, sentence, doc="2010X"):
        return {"key": "Yuk2010", "line": 3, "verdict": "supported", "doc_id": doc, "sentence": sentence}

    def test_number_absent_from_paper_is_flagged(self):
        rows = [self.row(r"IGRINS ⟦\citep[$R \approx 45{,}000$;][]{Yuk2010}⟧ covers H and K.")]
        self.assertEqual(citecheck.flag_numbers(rows, self.corpus), 1)
        self.assertEqual(rows[0]["numbers_not_in_paper"], ["45000"])

    def test_number_in_paper_is_not_flagged(self):
        rows = [self.row(r"IGRINS ⟦\citep[$R = 40{,}000$;][]{Yuk2010}⟧ covers H and K.")]
        self.assertEqual(citecheck.flag_numbers(rows, self.corpus), 0)
        self.assertNotIn("numbers_not_in_paper", rows[0])

    def test_version_written_with_a_prefix_in_the_paper_counts(self):
        corpus = corpus_with("2013A", ["LBLRTM v12.1 uses v3.1 of the AER line parameter database."])
        rows = [self.row(r"the AER line list ⟦\citep[version 3.1;][]{A}⟧ is used.", doc="2013A")]
        self.assertEqual(citecheck.flag_numbers(rows, corpus), 0)

    def test_rows_without_full_text_are_skipped(self):
        rows = [self.row(r"X ⟦\citep[R = 45000;][]{Z}⟧.", doc="nope")]
        self.assertEqual(citecheck.flag_numbers(rows, self.corpus), 0)

    def test_report_lists_flagged_numbers(self):
        rows = [self.row(r"IGRINS ⟦\citep[$R \approx 45{,}000$;][]{Yuk2010}⟧ covers H and K.")]
        rows[0].update(attributed_claim="", explanation="", evidence=[])
        citecheck.flag_numbers(rows, self.corpus)
        out = tempfile.mkdtemp()
        citecheck.write_report(rows, {}, "d.tex", os.path.join(out, "r.md"), os.path.join(out, "r.json"),
                               "m", "http://x", "full", citecheck.Stats())
        md = open(os.path.join(out, "r.md")).read()
        self.assertIn("## Numbers not in the cited paper", md)
        self.assertIn("| 3 | Yuk2010 | supported | 45000 |", md)


if __name__ == "__main__":
    unittest.main()
