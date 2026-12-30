"""Full texts for the whole library: arXiv only for arXiv-only papers; the rest listed for the inbox.

Run from the repository root:  python -m unittest tests.test_fulltexts
"""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import fulltext_fetch as ff  # noqa: E402

PDF = b"%PDF-1.4\n" + b"x" * ff.MIN_BYTES


def response(status=200, content=b"", url="https://x", text=""):
    return mock.Mock(status_code=status, content=content, url=url, text=text)


class ArxivOnly(unittest.TestCase):
    def setUp(self):
        self.src = tempfile.mkdtemp()
        mock.patch.object(ff.time, "sleep").start()
        self.addCleanup(mock.patch.stopall)

    def test_arxiv_only_paper_is_fetched_from_arxiv(self):
        get = mock.Mock(return_value=response(content=PDF))
        with mock.patch.object(ff, "_get", get), mock.patch("builtins.print"):
            m = ff.fetch_all([{"key": "Li2025", "bibcode": "2025arXiv250706357L",
                               "doi": "10.48550/arXiv.2507.06357"}], self.src)
        self.assertEqual(get.call_args.args[1], "https://arxiv.org/pdf/2507.06357")
        rec = m["2025arXiv250706357L"]
        self.assertEqual((rec["status"], rec["file"], rec["arxiv_only"]), ("ok", "2025arXiv250706357L.pdf", True))

    def test_old_arxiv_refusal_is_retried(self):
        with open(os.path.join(self.src, "manifest.json"), "w") as f:
            json.dump({"2025arXiv250706357L": {"status": "failed",
                                               "reason": "arXiv-only record (publisher versions only)"}}, f)
        with mock.patch.object(ff, "_get", return_value=response(content=PDF)), mock.patch("builtins.print"):
            m = ff.fetch_all([{"key": "Li2025", "bibcode": "2025arXiv250706357L",
                               "doi": "10.48550/arXiv.2507.06357"}], self.src)
        self.assertEqual(m["2025arXiv250706357L"]["status"], "ok")

    def test_published_paper_never_goes_to_arxiv(self):
        urls = []

        def get(session, url):
            urls.append(url)
            return response(status=403, text="captcha")
        with mock.patch.object(ff, "_get", side_effect=get), mock.patch("builtins.print"):
            ff.fetch_all([{"key": "S", "bibcode": "2020A&A...600A...1S", "doi": "10.1051/x"}], self.src)
        self.assertFalse([u for u in urls if "arxiv" in u])


class Wanted(unittest.TestCase):
    def test_wanted_list(self):
        papers = [{"key": "S", "bibcode": "2020A&A...600A...1S", "doi": "10.1051/x"},
                  {"key": "Li", "bibcode": "2025arXiv250706357L", "doi": "10.48550/arXiv.2507.06357"},
                  {"key": "Jax", "bibcode": None, "doi": None},
                  {"key": "In", "bibcode": "2010ApJ...700....1O", "doi": "10.1088/y"}]
        manifest = {"2020A&A...600A...1S": {"status": "failed", "reason": "bot protection"},
                    "2025arXiv250706357L": {"status": "ok", "file": "2025arXiv250706357L.pdf", "arxiv_only": True}}
        cmap = {"S": {"title": "T", "year": 2020, "authors": ["A", "B", "C", "D"]}}
        got = {w["key"]: w for w in ff.wanted_list(papers, manifest, lambda d: d == "2010ApJ...700....1O", cmap)}
        self.assertEqual(sorted(got), ["Jax", "Li", "S"])
        self.assertEqual(got["S"]["doc_id"], "2020A+A...600A...1S")
        self.assertEqual(got["S"]["authors"], ["A", "B", "C"])
        self.assertEqual(sorted(got["S"]["links"]), ["ads", "publisher"])
        self.assertEqual((got["Li"]["arxiv_only"], got["Li"]["file"]), (True, "2025arXiv250706357L.pdf"))
        self.assertEqual(sorted(got["Li"]["links"]), ["ads", "arxiv"])
        self.assertIsNone(got["Jax"]["doc_id"])
        self.assertIn("needs an id", got["Jax"]["reason"])


if __name__ == "__main__":
    unittest.main()
