"""Offline checks for bibliographic records shared across manuscript stages."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from citations.bibliography import (
    bib_bibcodes, bib_entry_texts, bib_identities, bib_papers, changed_references,
)
from citations.records import identifier, parse_bibtex
from methods.literature_inputs import bib_entries
from utils import fulltext_fetch, paper_notes


ADS = "2020A&A...600A...1S"
URL = "https://ui.adsabs.harvard.edu/abs/2020A%26A...600A...1S/abstract"


class BibliographyTests(unittest.TestCase):
    def test_legacy_fields_keep_corpus_locations_and_canonical_ids(self):
        for fields, location, ids in (
            ("doi={10.1234/Paper},adsurl={" + URL.replace("/abs/", "/#abs/") + "}",
             "doi-10.1234_Paper", ("ads:" + ADS, "doi:10.1234/paper")),
            ("adsurl={http://cdsads.u-strasbg.fr/abs/2010A%26A...518L...1P}",
             "2010A&A...518L...1P", ("ads:2010A&A...518L...1P",)),
            (r"doi={10.1007/978-3-319-10614-4\_1}", r"doi-10.1007_978-3-319-10614-4\_1",
             ("doi:10.1007/978-3-319-10614-4_1",)),
            ("doi={10.1234/Paper},eprint={hal-01234567}",
             "doi-10.1234_Paper", ("doi:10.1234/paper",)),
        ):
            with self.subTest(fields=fields):
                bib = "@article{A,title={Paper}," + fields + "}"
                self.assertEqual(parse_bibtex(bib)["A"].ids, ids)
                self.assertEqual(bib_bibcodes(bib), {"A": location})
                paper, = bib_papers(["A"], bib)
                self.assertEqual(paper["bibcode"], location)
                if paper["doi"]:
                    self.assertEqual(identifier(paper["doi"]), ids[-1])
                    self.assertNotIn("\\", paper["doi"])

    def test_same_identifier_from_input_to_inbox(self):
        for raw, expected in (
            (URL, "ads:" + ADS),
            ("ADS: " + ADS, "ads:" + ADS),
            ("doi: 10.1234/Paper", "doi:10.1234/paper"),
            ("https://dx.doi.org/10.1234/Paper", "doi:10.1234/paper"),
            ("arXiv:astro-ph/0601234v2", "arxiv:astro-ph/0601234"),
            ("https://arxiv.org/abs/2507.06357v2", "arxiv:2507.06357"),
        ):
            self.assertEqual(identifier(raw), expected)
            self.assertEqual(identifier(expected), expected)

        bib = (
            '@string{prefix = "https://doi.org/10.1234/"}\n'
            '@article{A, title={Study}, doi=prefix # "Paper", adsurl={' + URL + '}}'
        )
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "references.bib"
            path.write_text(bib)
            record, = bib_entries(path, [])
        self.assertEqual(record["ids"], ["ads:" + ADS, "doi:10.1234/paper"])
        self.assertEqual(bib_identities(bib)["A"].identifiers, tuple(record["ids"]))
        docs = paper_notes.library_docs(["A"], bib)
        self.assertEqual(docs["A"], ADS.replace("&", "+"))
        self.assertEqual(paper_notes.body_keys({}, URL + " | body", docs), {"A"})
        corpus = Mock()
        corpus.has.return_value = False
        _, _, body = paper_notes.build({"A": {}}, bib, {}, "DOI: 10.1234/paper", corpus)
        self.assertEqual(body, {"A"})
        papers = fulltext_fetch.cited_papers(r"\cite{A}", bib)
        wanted, = fulltext_fetch.wanted_list(papers, {}, lambda _: False, {})
        self.assertEqual(wanted["doc_id"], docs["A"])
        self.assertEqual(wanted["links"]["publisher"], "https://doi.org/10.1234/Paper")

    def test_distinct_works_never_compare_by_location_alone(self):
        bib = "@article{A, doi={10.1234/a_b}, adsurl={" + URL + "}}"
        approved = bib_identities(bib)
        alternate = bib.replace("10.1234/a_b", "https://doi.org/10.1234/A_B")
        self.assertFalse(changed_references(["A"], bib_identities(alternate), approved))
        for replacement in ("10.1234/other", "10.1234/a/b"):
            actual = bib_identities(bib.replace("10.1234/a_b", replacement))
            self.assertEqual(changed_references(["A"], actual, approved), {"A"})
        # The legacy path encoding itself is lossy.
        a = bib_identities("@article{A, doi={10.1234/a_b}}")
        b = bib_identities("@article{A, doi={10.1234/a/b}}")
        self.assertEqual(a["A"].bibcode, b["A"].bibcode)
        self.assertNotEqual(a, b)
        collision = "@article{A,doi={10.1234/a_b}}\n@article{B,doi={10.1234/a/b}}"
        self.assertEqual(bib_identities(collision), {})
        self.assertTrue(all(p["doi"] is None for p in bib_papers(["A", "B"], collision)))

    def test_duplicate_and_malformed_entries_do_not_supply_a_document(self):
        for bad in (
            "@article{A,doi={10.1234/x}}\n@article{A,doi={10.1234/y}}",
            "@article{A,doi={10.1234/x 10.1234/y}}",
            "@article{A,doi={doi:2507.06357}}",
            "@article{A,doi={10.48550/arXiv.2507.06357/extra}}",
            "@article{A,eprint={2507.06357v0}}",
            "@article{A,eprint={hal-01234567},archiveprefix={arXiv}}",
            r"@article{A,doi={10.1234/paper\other}}",
            "@article{A,adsurl={" + URL.replace("ui.adsabs.harvard.edu", "example.org") + "}}",
            "@article{A,adsurl={" + URL.replace("/abs/", "/#abs/") + "},bibcode={2020A&A...600A...2S}}",
            "@article{A,eprint={2507.06357},doi={10.48550/arxiv.2507.06358}}",
            "@article{A,adsurl={" + URL + "},bibcode={2020A&A...600A...2S}}",
            "@article{A,doi=undefined}",
            "@article{A,doi={10.1234/a}",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    parse_bibtex(bad)
                self.assertNotIn("A", bib_identities(bad))
                self.assertNotIn("A", bib_bibcodes(bad))
                paper, = bib_papers(["A"], bad)
                self.assertIsNone(paper["bibcode"])
                self.assertIsNone(paper["doi"])

    def test_entry_boundaries_preserve_exact_identifier_free_hash(self):
        entry = '@article{A,\n\ttitle={Example\n@article{not a key}}, note={doi={10.1234/x}}}'
        bib = '@string{prefix="Journal"}\n' + entry + '@misc(B, title="Another")'
        self.assertEqual(bib_entry_texts(bib)["A"], entry)
        self.assertEqual(set(bib_identities(bib)), {"A", "B"})
        identity = bib_identities(bib)["A"]
        self.assertIsNone(identity.bibcode)
        self.assertEqual(identity.entry_hash, hashlib.sha256(entry.encode()).hexdigest())

    def test_versioned_arxiv_doi_preserves_download_and_cached_file(self):
        bib = '@article{A,doi={https://doi.org/10.48550/arXiv.astro-ph/0601234v2}}'
        paper, = bib_papers(["A"], bib)
        doc = "doi-10.48550_arXiv.astro-ph_0601234v2"
        self.assertEqual(paper["bibcode"], doc)
        with tempfile.TemporaryDirectory() as root, patch.object(fulltext_fetch, "_get") as get:
            pdf = Path(root) / (doc + ".pdf")
            pdf.write_bytes(b"local copy")
            manifest = fulltext_fetch.fetch_all([paper], root)
            wanted, = fulltext_fetch.wanted_list([paper], manifest, lambda _: False, {})
            get.assert_not_called()
            self.assertEqual(wanted["file"], pdf.name)
            self.assertEqual(wanted["links"], {"arxiv": "https://arxiv.org/abs/astro-ph/0601234v2"})
            self.assertEqual(pdf.read_bytes(), b"local copy")
