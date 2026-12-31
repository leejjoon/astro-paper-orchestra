"""Only a verified quotation for this exact claim can explain an absent value."""

import unittest

from citations.bibliography import bib_identities
from citations.evidence import annotate_verbatim
from citations.manuscript import cite_occurrences
from pipeline.draft_review import match_citations, review_measurements
from utils.factcheck import check

STATEMENT = "The survey measured a depth of 134 ppm in the inner ring"
TEXT = STATEMENT + r" \citep{Atlas}."


class LiteratureMeasurements(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.identities = bib_identities("@article{Atlas,doi={10.1234/atlas}}")

    def review(self, text=TEXT, *, quote=STATEMENT, source="", allowed=None, **edits):
        claims = cite_occurrences(text)
        evidence = {"quote": quote, "quote_ok": True, "node_id": "results"}
        annotate_verbatim(evidence, quote.removesuffix(".") + ".")
        row = {
            **claims[0], "doc_id": "doi-10.1234_atlas", "verdict": "supported", "read": "full",
            "evidence": [evidence],
            **edits,
        }
        citations = match_citations(claims, [row], self.identities, [], allowed=allowed)
        numbers = check(text, {"log": source}, detailed=True)
        warnings, literature = review_measurements(text, numbers, citations, allowed=allowed)
        self.assertEqual(len(warnings) + len(literature), len(numbers))
        self.pointers = {r["number"]: r["matching_nodes"] for r in warnings if "matching_nodes" in r}
        return [r["number"] for r in warnings], [r["number"] for r in literature]

    def test_verbatim_sentence_and_multiple_values(self):
        self.assertEqual(self.review(allowed={"Atlas": {}}), ([], ["134"]))
        self.assertEqual(self.review(read="routed→full"), ([], ["134"]))
        quote = STATEMENT + " and 201 ppm in the outer ring."
        text = quote[:-1] + r" \citep{Atlas}."
        self.assertEqual(self.review(text, quote=quote), ([], ["134", "201"]))
        self.assertEqual(self.review(text, quote=quote, source="201 ppm"), ([], ["134"]))

    def test_ineligible_evidence_leaves_warning(self):
        for edits in (
            {"allowed": {}}, {"read": "routed"}, {"doc_id": "another"}, {"paper_binding": "old"},
            {"numbers_not_in_paper": ["134"]}, {"verdict": "names_only"}, {"verdict": "partially_supported"},
            {"evidence": [{"quote_ok": True, "quote": STATEMENT, "node_id": "results"}]},
            {"evidence": [{"quote_ok": False, "quote": STATEMENT, "node_id": "results"}]},
            {"quote": STATEMENT.replace("inner", "outer")}, {"quote": STATEMENT.replace("ppm", "percent")},
            {"quote": STATEMENT + " only in simulations."}, {"quote": "Contrary to the claim that " + STATEMENT},
        ):
            with self.subTest(edits=edits):
                self.assertEqual(self.review(**edits), (["134"], []))

    def test_abbreviation_cannot_detach_a_qualifier(self):
        claim = "The survey measured an extinction of 134 mag"
        paper = claim + ". in the inner ring of simulated galaxies."
        for quote in (claim, claim + ".", paper):
            with self.subTest(quote=quote):
                evidence = {"quote": quote, "quote_ok": True, "node_id": "results"}
                annotate_verbatim(evidence, paper)
                self.assertNotIn("verbatim_sentence", evidence)
                self.assertEqual(self.review(claim + r" \citep{Atlas}.", evidence=[evidence]), (["134"], []))

    def test_ownership_and_context_remain_warnings(self):
        for text in (
            TEXT.replace("Atlas", "Atlas,Other"), TEXT.replace("{Atlas}", "[see][]{Atlas}"),
            TEXT.replace("inner", "outer"), TEXT.replace("survey measured", "survey measured\n"),
            "We measured 152 ppm. " + TEXT, TEXT + " We measured 152 ppm.",
            TEXT.replace("The survey", "We"), TEXT.replace("The survey", "Our survey"),
        ):
            with self.subTest(text=text):
                quote = text.split(r" \citep")[0] if text.startswith(("We ", "Our ")) else STATEMENT
                warnings, literature = self.review(text, quote=quote)
                self.assertIn("134", warnings)
                self.assertFalse(literature)

    def test_citation_cannot_clear_a_physical_conflict(self):
        for source in ("-134 ppm", "134 percent", "134 ± 8 ppm", "<134 ppm"):
            with self.subTest(source=source):
                self.assertEqual(self.review(source=source), (["134"], []))
                self.assertFalse(self.pointers)

    def test_paraphrased_quantities_link_to_evidence_without_clearing_warnings(self):
        text = TEXT.replace("134 ppm", "134 ppm, an increase of 12 ppm,")
        quote = "A depth of 0.0134 percent was measured."
        self.assertEqual(self.review(text, quote=quote, numbers_not_in_paper=["12"]), (["134", "12"], []))
        self.assertEqual(self.pointers, {"134": ["results"]})
        for value in ("134", "134 percent", "-134 ppm", "<134 ppm", "134 ± 2 ppm"):
            with self.subTest(value=value):
                self.review(quote=f"A different observation gave {value}.")
                self.assertFalse(self.pointers)
        self.review(quote=quote, verdict="partially_supported")
        self.assertFalse(self.pointers)
