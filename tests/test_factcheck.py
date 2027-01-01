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

    def test_tex_minus_is_unary_across_math_and_spacing_commands(self):
        for draft in (r"$-$7.3 m/s", r"$- 7.3\,\mathrm{m/s}$", r"${-}\,7.3$ m/s", "− 7.3 m/s"):
            with self.subTest(draft=draft):
                self.assertEqual(check(draft, {"log": "-7.3 m/s"}), [])
                (finding,) = check(draft, {"log": "+7.3 m/s"}, detailed=True)
                self.assertEqual(finding["number"], "-7.3")
                self.assertIn("Sign", finding["issue"])
        self.assertEqual(check(r"$12 - 18$ m/s", {"log": "12 to 18 m/s"}), [])
        self.assertEqual(check(r"$12.3^{+0.4}_{-0.3}$", {"log": "12.3 +0.4/-0.3"}), [])
        self.assertEqual(check("7.3 m/s and -5 ppm", {"log": "- 7.3 m/s\n- -5 ppm"}), [])

    def test_separators_are_not_unary_minus(self):
        for source in ("Run A - 7.3 m/s rms", "Run A – 7.3 m/s rms", "Offset — 7.3 m/s", "Run $A$ - 7.3 m/s"):
            with self.subTest(source=source):
                self.assertEqual(check("7.3 m/s", {"log": source}), [])
                (finding,) = check("-7.3 m/s", {"log": source}, detailed=True)
                self.assertIn("Sign", finding["issue"])
                self.assertEqual(check(source, {"log": "7.3 m/s"}), [])
        for draft in ("Kepler-452", "Night one – 452 spectra", "$v - 452$ m/s"):
            self.assertEqual(check(draft, {"log": "452 m/s"}), [])
        for source in (r"Run A - $-$7.3 m/s", "Offset = - 7.3 m/s", "Offset − 7.3 m/s"):
            self.assertEqual(check("-7.3 m/s", {"log": source}), [])

    def test_attached_en_dash_and_negative_limits(self):
        for value in ("Offset –7.3", r"$\approx - 7.3$", r"$\sim-$7.3", "< - 7.3", "-$7.3$"):
            with self.subTest(value=value):
                measurement = value + " m/s"
                expected = "< -7.3 m/s" if value.startswith("<") else "-7.3 m/s"
                self.assertEqual(check(measurement, {"log": expected}), [])
                self.assertEqual(check(expected, {"log": measurement}), [])
                for draft, source in ((measurement, "+7.3 m/s"), ("7.3 m/s", measurement)):
                    (finding,) = check(draft, {"log": source}, detailed=True)
                    self.assertIn("Sign", finding["issue"])
        for value in ("12–18", "12 − 18", "12 – 18", "12 - 18", "$12$-$18$"):
            self.assertEqual(check(value + " m/s", {"log": "12 to 18 m/s"}), [])

    def test_plus_minus_uncertainty_is_unsigned(self):
        tex = r"$12.3 \pm 0.4$ m/s"
        for value in ("12.3 +/- 0.4 m/s", "12.3+/-0.4 m/s", "12.3 ± 0.4 m/s"):
            self.assertEqual(check(tex, {"log": value}), [])
            self.assertEqual(check(value, {"log": "12.3 ± 0.4 m/s"}), [])
            (finding,) = check("-0.4 m/s", {"log": value}, detailed=True)
            self.assertIn("Sign", finding["issue"])

    def test_velocity_units_across_tex_groups(self):
        for value in (
            r"7.3 km s$^{-1}$",
            r"7.3~km\,s$^{-1}$",
            r"7.3 ${\rm km\,s^{-1}}$",
            r"$7.3\,\mathrm{km}\,\mathrm{s}^{-1}$",
        ):
            with self.subTest(value=value):
                self.assertEqual(check(value, {"log": "7.3 km/s"}), [])
                (finding,) = check(value, {"log": "7.3 m/s"}, detailed=True)
                self.assertEqual(finding["issue"], "Unit differs from m/s")
                (reverse,) = check("7.3 m/s", {"log": value}, detailed=True)
                self.assertEqual(reverse["issue"], "Unit differs from km/s")

    def test_markdown_value_and_unit_cells_stay_together(self):
        sources = {
            "log": (
                "| Quantity | Method | Value | Unit |\n"
                "| --- | --- | --- | --- |\n"
                "| Offset | Fit | -2.40 | km/s |\n"
                "| Offset | Centroid | +2.40 | m s⁻¹ |\n"
                "| Depth | Band A | 4 | ppm |\n"
                "| Depth | Band B | 9 | % |\n"
            )
        }
        self.assertEqual(check(r"-2.40 km/s, +2.40 m/s, 4 ppm and 9\%.", sources), [])
        for draft, issue in (
            ("2.40 km/s", "Sign"),
            ("-2.40 m/s", "Sign"),
            ("-2.40 cm/s", "Unit"),
            (r"4\%", "Unit"),
            ("9 ppm", "Unit"),
        ):
            with self.subTest(draft=draft):
                (finding,) = check(draft, sources, detailed=True)
                self.assertIn(issue, finding["issue"])

    def test_table_notes_and_other_dimensions_are_not_velocity_units(self):
        for cell in ("km/s for reference", "km/s²", "ms⁻¹", "km s⁻²"):
            with self.subTest(cell=cell):
                self.assertEqual(check("7.3 m/s", {"log": f"| 7.3 | {cell} |"}), [])

    def test_percent_and_ppm(self):
        for source, draft in [
            ("820 PPM", r"820\%"),
            ("820 Percent", "820 PpM"),
            ("820 ppm", "820 percent"),
            ("4 percent", "4 ppm"),
            (r"820\%", "820 ppm"),
            ("0.5 ppm", r"0.5\%"),
        ]:
            (finding,) = check(draft, {"log": source}, detailed=True)
            self.assertIn("Unit", finding["review"])
        self.assertEqual(check(r"4\%", {"log": "4 percent"}), [])
        self.assertEqual(check(r"0.082\%", {"log": "820 PPM"}), [])

    def test_uncertainties_with_grouped_or_implicit_units(self):
        grouped = r"$(-2.40 \pm 0.08)$ km/s"
        explicit = r"$-2.40 \pm 0.08$ km/s"
        for source in ("-2.40 ± 0.08 km/s", "| RV (km/s) | -2.40 ± 0.08 |"):
            with self.subTest(source=source):
                log = {"log": source}
                for draft in (grouped, explicit, r"$(-2400 \pm 80)$ m/s"):
                    self.assertEqual(check(draft, log), [])
                for draft, reason in ((grouped.replace("km/s", "m/s"), "Unit"),
                                      (grouped.replace("0.08", "0.09"), "Uncertainty")):
                    finding, = check(draft, log, detailed=True)
                    self.assertIn(reason, finding["issue"])
        for draft, source in ((explicit, "-2.40 ± 0.08"), ("-2.40 ± 0.08", explicit)):
            self.assertEqual(check(draft, {"log": source}), [])
            finding, = check(draft.replace("0.08", "0.09"), {"log": source}, detailed=True)
            self.assertIn("Uncertainty", finding["issue"])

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

    def test_quantity_pairs(self):
        path = Path(__file__).resolve().parents[1] / "design/examples/factcheck/quantities.json"
        for log, draft, reason in json.loads(path.read_text()):
            with self.subTest(draft=draft, log=log):
                findings = check(draft, {"log": log}, detailed=True)
                if not reason:
                    self.assertEqual(findings, [])
                else:
                    (finding,) = findings
                    self.assertTrue(finding["issue"].startswith(reason), finding)

    def test_numeric_sample_names_are_labels_only_in_the_measurement_layout(self):
        from pipeline.manuscript import measurement_table

        log = {"log": (
            "| Quantity | Method | Value | Unit | Sample | Uncertainty | Convention | Status |\n"
            "| Shift | Fit | -3.40 | m/s | Star 42 | 0.01 | standard error | current |"
        )}
        row = {
            "id": "x", "quantity": "Shift", "method": "Fit", "value": "-3.40", "unit": "m/s",
            "sample": "Star 42", "uncertainty": "0.01", "convention": "standard error", "status": "current",
        }
        text = "\n".join(measurement_table([row], 1))
        self.assertEqual(check(text, log), [])
        for label in ("Star−42", "Star~42", "A&B_42", "95% sample", "Star^42", "Star $42"):
            with self.subTest(label=label):
                labeled = "\n".join(measurement_table([{**row, "sample": label}], 1))
                self.assertEqual(check(labeled, {"log": log["log"].replace("Star 42", label)}), [])
                self.assertEqual(len(check(labeled, log)), 2)
        extra = r"1 & 2 & 3 & $-3.40 \pm 0.01$ m/s & 42 & 5 \\"
        finding, = check(text + "\n" + extra, log, detailed=True)
        self.assertEqual(finding["number"], "42")

    def test_basic_log_method_survives_a_panel_at_the_same_value(self):
        from pipeline.figure_sources import panel_observations
        from pipeline.manuscript import measurement_table

        log = {"log": "| Shift | Fit | +7.30 | m/s |"}
        panel = {"unit": "m/s", "convention": "standard error",
                 "points": [{"value": "+7.30", "uncertainty": "0.20", "sample": "Target"}]}
        points = list(panel_observations(panel, "plot"))
        row = {"id": "x", "quantity": "Shift", "method": "Fit", "value": "+7.30", "unit": "m/s"}
        draft = "\n".join(measurement_table([row], 1))
        self.assertEqual(check(draft, log, measurements=points), [])
        finding, = check(draft.replace("Fit", "Other"), log, measurements=points, detailed=True)
        self.assertIn("Method", finding["issue"])

    def test_extended_measurement_units_and_method_labels(self):
        from pipeline.manuscript import measurement_table

        for unit in ("K", "mag", "dex", "days", "m s^-1"):
            with self.subTest(unit=unit):
                log = {"log": (
                    "| Quantity | Method | Value | Unit | Sample | Uncertainty | Convention | Status |\n"
                    f"| B−V | Lomb–Scargle | 7.30 | {unit} | Star | 0.01 | standard error | current |"
                )}
                row = {
                    "id": "x", "quantity": "B−V", "method": "Lomb–Scargle", "value": "7.30", "unit": unit,
                    "sample": "Star", "uncertainty": "0.01", "convention": "standard error", "status": "current",
                }
                draft = "\n".join(measurement_table([row], 1))
                self.assertEqual(check(draft, log), [])
                for old, new, kind in (("Lomb–Scargle", "Fit", "Method"), ("7.30", "7.3", "Precision")):
                    findings = check(draft.replace(old, new), log, detailed=True)
                    self.assertEqual([f["issue"].split()[0] for f in findings], [kind, kind])

    def test_prose_limit_from_extended_log(self):
        log = {"log": (
            "| Quantity | Method | Value | Unit | Sample | Uncertainty | Convention | Status |\n"
            "| Depth upper limit | Fit | 820 | ppm | Star | 20 | standard error | current |"
        )}
        self.assertEqual(check("The upper limit is 820 ppm.", log), [])
        for draft, reason in (("Depth was 820 ppm.", "Limit"), ("<820.0 ppm", "Precision"),
                              ("<820 ± 10 ppm", "Uncertainty")):
            finding, = check(draft, log, detailed=True)
            self.assertIn(reason, finding["issue"])

    def test_figure_sample_is_independent_of_calibration(self):
        from pipeline.figure_sources import panel_observations

        panel = {"unit": "m/s", "convention": "standard error",
                 "points": [{"value": "+7.30", "uncertainty": "0.20", "sample": "Target"}]}
        points = list(panel_observations(panel, "plot"))
        draft = ("For Target, the Fixed calibration estimate of Velocity shift was "
                 r"$+7.30 \pm 0.20$ m/s (standard error, provisional).")
        self.assertEqual(check(draft, {}, measurements=points), [])
        for old, new, reason in (
            ("Target", "Comparison", "Sample"),
            ("standard error", "standard deviation", "Convention"),
            ("7.30", "7.3", "Precision"),
        ):
            finding, = check(draft.replace(old, new), {}, measurements=points, detailed=True)
            self.assertTrue(finding["issue"].startswith(reason), finding)

    def test_measurement_provenance_and_precision(self):
        from utils.factcheck import observations

        line = "| Velocity offset | Cross correlation | −2.40 | km/s |"
        (obs,) = observations({"log.md": "# Offsets\n" + line})
        self.assertEqual((obs.source, obs.line, obs.original), ("log.md", 2, line))
        self.assertEqual((obs.method, obs.literal, obs.negative), ("Cross correlation", "2.40", True))
        self.assertEqual(str(obs.magnitude), "2.40")

    def test_uncertainty_with_repeated_units_is_part_of_one_observation(self):
        log = {"log": "7.3 m/s ± 0.4 m/s. Another error was 0.5 m/s."}
        self.assertEqual(check("0.0073 ± 0.0004 km/s", log), [])
        row, = check("7.3 m/s ± 0.5 m/s", log, detailed=True)
        self.assertIn("Uncertainty", row["issue"])
