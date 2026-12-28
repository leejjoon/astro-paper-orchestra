"""Default numerical verification must preserve sign, scale and author review."""

import json
import unittest
from pathlib import Path

from utils.factcheck import artifact_check, check, format_report


class NumericalChecks(unittest.TestCase):
    def test_published_worker_fixture(self):
        root = Path(__file__).resolve().parents[1] / "design/examples/factcheck"
        draft = (root / "draft.tex").read_text()
        sources = {p.name: p.read_text() for p in root.glob("*.md")}
        data = {
            "schemaVersion": 1,
            "findings": check(draft, sources),
            "leftovers": artifact_check(draft),
        }
        self.assertEqual(data, json.loads((root / "expected.json").read_text()))

    def test_sign_and_unit_have_to_match_together(self):
        sources = {"log": "Velocity +7.3 m/s. Another target showed −7.3 km/s."}
        for text in ("7.3 m s⁻¹", "−7.3 km/s", "+7.3 m s⁻¹"):
            self.assertEqual(check(text, sources), [])
        for text in ("-7.3 m/s", "7.3 km/s", r"$7.3\,\mathrm{km\,s^{-1}}$"):
            (finding,) = check(text, sources, detailed=True)
            self.assertIn("Sign", finding["review"])
        (finding,) = check("-7.3 cm/s", sources, detailed=True)
        self.assertEqual(finding["number"], "-7.3")
        self.assertIn("Unit", finding["review"])

    def test_percent_and_ppm(self):
        for source, draft in [
            ("820 ppm", "820 percent"),
            ("4 percent", "4 ppm"),
            (r"820\%", "820 ppm"),
            ("0.5 ppm", r"0.5\%"),
        ]:
            (finding,) = check(draft, {"log": source}, detailed=True)
            self.assertIn("Unit", finding["review"])
        self.assertEqual(check(r"4\%", {"log": "4 percent"}), [])

    def test_citations_are_review_leads_not_exemptions(self):
        draft = (
            "New result 9.6 m/s. % " + r"\citep{Test}" + "\n" + r"We found 9.6 m/s \citep{Test}."
        )
        findings = check(draft, {"log": "Value 7.3 m/s."}, detailed=True)
        self.assertEqual(len(findings), 2)
        self.assertNotIn("citecheck", findings[0]["review"])
        self.assertIn("citecheck", findings[1]["review"])
        self.assertIn("Check ownership", format_report(findings, "test.tex", {}))

    def test_ranges_exponents_and_tex_metadata(self):
        sources = {"log": "Between 12 and 18 spectra. Noise 1.2e-4. Speed 5 m/s."}
        draft = r"12-18 spectra. Noise $1.2 \times 10^{-4}$. See \ref{fig:98} and 3 examples."
        self.assertEqual(check(draft, sources), [])
        self.assertEqual(check("Speed 5 m/s.", sources), [])
        self.assertEqual(len(check("Speed 5 km/s.", sources)), 1)
        self.assertEqual(check(r"$45\,000$ samples.", {"log": "45000 samples."}), [])
