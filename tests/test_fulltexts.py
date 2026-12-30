"""Full texts for the whole library: arXiv only for arXiv-only papers; the rest listed for the inbox.

Run from the repository root:  python -m unittest tests.test_fulltexts
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import fulltext_fetch as ff  # noqa: E402

PDF = b"%PDF-1.4\n" + b"x" * ff.MIN_BYTES


def response(status=200, content=b"", url="https://x", text=""):
    return mock.Mock(status_code=status, content=content, url=url, text=text)


class ArxivOnly(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = tmp.name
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

    def test_download_and_inbox_share_the_arxiv_identifier(self):
        for key, suffix in enumerate(("arXiv.2507.06357", "arxiv.2507.06357", "ARXIV.astro-ph/0601234v2")):
            paper = {"key": "A", "bibcode": str(key), "doi": "10.48550/" + suffix}
            expected = suffix.split(".", 1)[1]
            with mock.patch.object(ff, "_get", return_value=response(content=PDF)) as get:
                manifest = ff.fetch_all([paper], self.src)
                self.assertEqual(get.call_args.args[1], "https://arxiv.org/pdf/" + expected)
                (wanted,) = ff.wanted_list([paper], manifest, lambda _: False, {})
                self.assertEqual(wanted["links"]["arxiv"], "https://arxiv.org/abs/" + expected)
                get.reset_mock()
                ff.fetch_all([paper], self.src, retry_failed=True)
                get.assert_not_called()
                self.assertEqual(Path(self.src, f"{key}.pdf").read_bytes(), PDF)

    def test_malformed_arxiv_doi_does_not_generate_links_or_requests(self):
        for suffix in ("arxiv.", "bad", "arxiv.2507.06357/extra", "arxiv.2507.06357?x"):
            paper = {"key": "A", "bibcode": "doi-A", "doi": "10.48550/" + suffix}
            with mock.patch.object(ff, "_get") as get:
                manifest = ff.fetch_all([paper], self.src, retry_failed=True)
                get.assert_not_called()
            (wanted,) = ff.wanted_list([paper], manifest, lambda _: False, {})
            self.assertEqual(wanted["links"], {})
            self.assertIn("Invalid arXiv DOI", wanted["reason"])

    def test_published_paper_never_goes_to_arxiv(self):
        urls = []

        def get(session, url):
            urls.append(url)
            return response(status=403, text="captcha")
        with mock.patch.object(ff, "_get", side_effect=get), mock.patch("builtins.print"):
            ff.fetch_all([{"key": "S", "bibcode": "2020A&A...600A...1S", "doi": "10.1051/x"}], self.src)
        self.assertFalse([u for u in urls if "arxiv" in u])
        self.assertEqual(urls[0], "https://doi.org/10.1051/x")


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
