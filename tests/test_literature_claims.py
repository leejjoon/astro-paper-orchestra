"""A synthetic calibration reference supports a method, never the author's velocity."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bibtexparser

from citations.manuscript import cite_occurrences
from methods.literature_claims import Sentence, evaluate, literals, section_spans
from pipeline import Workspace, WorkspaceError, drafting
from pipeline.cli import main
from pipeline.refinement import refine
from pipeline.research import check_citations, read_json, research
from utils import step_problems

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "design/examples/grounded-literature"
PROPOSE = "methods.agents.literature_review_agent.call_gemini_with_contents"


class EvidenceChecks(unittest.TestCase):
    def review(self, text, source, role="result"):
        sentence = Sentence(text=text, kind="literature", evidence_ids=["ref-result"])
        sources = {"ref-result": {"key": "Result", "role": role, "text": source}}
        return evaluate(sentence, sources)[1]

    def test_a_shared_object_does_not_establish_method_support(self):
        claim = "Repeated lamp exposures trace spectrograph drift."
        unrelated = "The lamp had a scatter of 3.6 m/s."
        self.assertIn("relevance", " ".join(self.review(claim, unrelated)))
        self.assertEqual(self.review(claim, "Lamp exposures reveal drift in the spectrograph."), [])

    def test_qualification_must_apply_to_the_causal_claim(self):
        source = "Pulsations may explain the apparent shift."
        for claim in (
            "Pulsations might occur and certainly caused the shift.",
            "Pulsations caused the shift, but another source may contribute.",
        ):
            self.assertIn("uncertainty", " ".join(self.review(claim, source, "alternative")))
        for claim in (
            "Pulsations could have caused the shift.",
            "Pulsations may be present and could explain the shift.",
            "The cause of the shift could be pulsations.",
        ):
            self.assertEqual(self.review(claim, source, "alternative"), [])

    def test_measurements_stay_with_their_samples(self):
        source = "The depth was 143 ppm for the blue band and 291 ppm for the red band."
        for claim in (
            "The depth was 291 ppm for the blue band and 143 ppm for the red band.",
            "The red band gave a depth of 143 ppm.",
            "For the red band, the depth was 143 ppm.",
        ):
            self.assertIn("red band", " ".join(self.review(claim, source)))
        self.assertEqual(self.review("The red band gave a depth of 291 ppm.", source), [])
        self.assertEqual(
            self.review("The red band gave 291 ppm and the blue band gave 143 ppm.", source), []
        )

    def test_sample_check_is_per_paper_and_allows_separate_passages(self):
        sentence = Sentence(
            text="The large aperture gave 35 ppm and the small aperture gave 48 ppm.",
            kind="literature",
            evidence_ids=["ref-a", "ref-b"],
        )
        sources = {
            "ref-a": {"key": "One", "role": "result", "text": "Large aperture depth was 35 ppm."},
            "ref-b": {"key": "One", "role": "result", "text": "Small aperture depth was 48 ppm."},
        }
        self.assertEqual(evaluate(sentence, sources)[1], [])
        sources["ref-c"] = {
            "key": "Two",
            "role": "result",
            "text": "Small aperture depth was 35 ppm and large aperture depth was 48 ppm.",
        }
        sentence.evidence_ids.append("ref-c")
        issues = evaluate(sentence, sources)[1]
        self.assertTrue(any("Two" in issue and "small aperture" in issue for issue in issues))

    def test_transit_paraphrases_keep_direction_and_magnitude(self):
        source = "Additional light reduces the observed transit depth."
        self.assertEqual(self.review("Extra flux makes transits shallower.", source), [])
        self.assertTrue(self.review("Extra flux makes transits deeper.", source))
        self.assertTrue(self.review("Additional light halves the transit depth.", source))
        claim = "Additional light reduces the observed transit depth by half."
        self.assertTrue(self.review(claim, source))
        self.assertEqual(self.review(claim, claim), [])

    def test_velocity_spellings_preserve_scale_sign_and_precision(self):
        for unit in ("m", "cm", "km"):
            for suffix in ("/s", " / s", " s⁻¹", "·s⁻¹", " s−1", " s^-1"):
                with self.subTest(unit=unit, suffix=suffix):
                    self.assertEqual(
                        literals(f"Velocity −6.20 {unit}{suffix} with Tool v2.1.0."),
                        {f"-6.20{unit}/s", "v2.1.0"},
                    )
        for wrong in (
            "+6.2 m/s",
            "-6.20 m/s",
            "-6.2 km s⁻¹",
            "-6.2 cm/s",
            "-6.2 ms⁻¹",
            "-6.2 m/s²",
            "-6.2 m s⁻²",
            "-6.2",
        ):
            with self.subTest(wrong=wrong):
                self.assertTrue(self.review(f"Velocity {wrong}.", "Velocity −6.2 m s⁻¹."))

    def test_percent_is_distinct_from_parts_per_million(self):
        self.assertEqual(literals("Depth 820 percent."), literals("Depth 820%."))
        self.assertTrue(self.review("Depth 820 percent.", "Depth 820 ppm."))
        self.assertTrue(self.review("Depth 820 ppm.", "Depth 820%."))

    def test_long_abstract_retains_negative_evidence(self):
        source = (
            "The velocity scatter was 6.2 m/s before correction. "
            "After correction it fell to 3.8 m/s. No outlying epochs were removed."
        )
        self.assertEqual(
            self.review("Correction reduced velocity scatter from 6.2 m s⁻¹ to 3.8 m s⁻¹.", source),
            [],
        )
        for statement in (
            "Outlying epochs were removed.",
            "Outlying epochs were removed before measuring velocity scatter of 6.2 m/s.",
        ):
            self.assertIn("negative statement", " ".join(self.review(statement, source)))

    def test_negation_in_a_different_sentence_or_clause(self):
        source = "A single aperture cannot locate the dimming star. The measured depth was 820 ppm."
        self.assertEqual(self.review("The measured depth was 820 ppm.", source), [])
        for text in (
            "A single aperture can locate the dimming star.",
            "A single aperture can locate the dimming star without extra images.",
        ):
            self.assertIn("negative statement", " ".join(self.review(text, source)))
        self.assertEqual(
            self.review("A single aperture cannot locate the dimming star.", source), []
        )

    def test_repeated_measurement_under_different_conditions(self):
        source = "The wide aperture gave 820 ppm. The narrow aperture did not give 820 ppm."
        self.assertIn(
            "negative statement", " ".join(self.review("The narrow aperture gave 820 ppm.", source))
        )
        self.assertEqual(self.review("The wide aperture gave 820 ppm.", source), [])


class LiteratureClaimTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(step_problems.clear)
        step_problems.clear()
        self.work = Workspace(tmp.name)
        self.output = Path(self.work.lit_dir)
        self.template = Path(self.work.template)
        self.packet = Path(self.work.materials) / "literature_passages.json"
        self.claims = Path(tmp.name) / "claims.json"
        self.report = self.output / "literature_claims.json"
        self.bib = Path(self.work.latex) / "references.bib"
        network = patch("requests.sessions.Session.request", side_effect=AssertionError("network"))
        network.start()
        self.addCleanup(network.stop)
        drafting.init(self.work, materials=EXAMPLE / "raw_materials", cutoff="2026-01")
        shutil.copy(EXAMPLE.parent / "literature/outline.json", self.work.outline)
        research(self.work, mode="library-only")

    def replay(self, draft=None):
        draft = draft or read_json(EXAMPLE / "claims.json")
        self.claims.write_text(json.dumps(draft))
        with (
            patch(PROPOSE, side_effect=AssertionError("model")),
            patch("pipeline.drafting.compile_tex", side_effect=AssertionError("compile")),
        ):
            return main(
                [
                    "literature",
                    "--workdir",
                    self.work.root,
                    "--claims",
                    str(self.claims),
                    "--no-compile",
                ]
            )

    def draft_review(self):
        main(["review-draft", "--workdir", self.work.root, "--tex", str(self.template)])
        return read_json(self.template.with_name("template_review.json"))

    def test_draft_review_checks_opening_and_live_selection(self):
        self.replay()
        data = self.draft_review()
        self.assertEqual(len(data["opening"]), 7)
        self.assertEqual(data["opening"][1]["passages"][0]["id"], "ref-drift")
        self.assertEqual(data["citations"][0]["policy"], "must_cite")
        self.assertIn("method only", data["citations"][0]["authors_note"])
        self.assertEqual(data["counts"]["incomplete"], len(data["citations"]))
        self.template.write_text(self.template.read_text().replace("{Calibration}", "{Other}"))
        data = self.draft_review()
        self.assertFalse(data["opening"])
        problems = " ".join(data["gaps"])
        self.assertIn("Opening changed", problems)
        self.assertIn("Other is outside", problems)
        self.assertIn("Calibration is required", problems)

    def test_replacing_opening_reference_with_same_key_withholds_evidence(self):
        self.replay()
        bib = self.work.library_bib()
        for replacement in ("Unrelated work", "Unrelated work}, doi={10.1234/new"):
            with self.subTest(replacement=replacement):
                self.bib.write_text(bib.replace("Nightly wavelength calibration", replacement))
                data = self.draft_review()
                self.assertFalse(data["opening"])
                self.assertIn("Calibration differs", " ".join(data["gaps"]))
                for row in data["citations"]:
                    if row["key"] == "Calibration":
                        self.assertIsNone(row["authors_note"])
                        self.assertIsNone(row["title"])
                    else:
                        self.assertTrue(row["title"])

    def test_draft_review_does_not_reuse_stale_author_passages(self):
        self.replay()
        Path(self.work.log).write_text("The experiment was repeated.")
        data = self.draft_review()
        self.assertFalse(data["opening"])
        self.assertIn("Opening evidence changed", " ".join(data["gaps"]))

    def test_method_only_and_source_coordinates(self):
        self.assertEqual(self.replay(), 0)
        report = read_json(self.report)
        self.assertTrue(report["ready"])
        lines = self.template.read_text().splitlines()
        self.assertEqual(len(report["claims"]), 7)
        for row in report["claims"]:
            text = lines[row["line"] - 1]
            self.assertTrue(text.startswith(row["text"][:-1]))
            self.assertEqual([x["key"] for x in cite_occurrences(text)], row["keys"])
            for ref in row["evidence_ids"]:
                self.assertTrue(report["passages"][ref]["location"])
        self.assertIn(
            r"\citep{Calibration}", next(line for line in lines if "stable reference" in line)
        )
        for literal in ("+6.2 m/s", "v3.4.1"):
            self.assertNotIn(r"\cite", next(line for line in lines if literal in line))
        review = self.report.with_suffix(".md").read_text()
        self.assertIn("experimental_log.md line 1", review)
        self.assertIn("Methods, paragraph 2", review)
        self.assertIn("Nightly comparisons", review)
        keys = {e["ID"] for e in bibtexparser.loads(self.bib.read_text()).entries}
        self.assertEqual(keys, {r["key"] for r in cite_occurrences(self.template.read_text())})
        self.assertEqual(keys, {"Calibration", "Activity"})

    def test_velocity_and_version_cannot_be_moved_to_method_paper(self):
        self.assertEqual(self.replay(), 0)
        self.template.write_text(self.template.read_text() + "\n% Author edits\n")
        previous = self.template.read_bytes()
        previous_bib = self.bib.read_bytes()
        draft = read_json(EXAMPLE / "claims.json")
        draft["introduction"][1]["text"] = (
            "The calibration measured a shift of +6.2 m/s with DriftTool v3.4.1."
        )
        self.assertEqual(self.replay(draft), 3)
        self.assertEqual(self.template.read_bytes(), previous)
        self.assertEqual(self.bib.read_bytes(), previous_bib)
        review = read_json(self.report)
        self.assertFalse(review["ready"])
        issues = " ".join(review["claims"][1]["issues"])
        for term in ("Calibration", "+6.2m/s", "v3.4.1"):
            self.assertIn(term, issues)
        combined = self.draft_review()
        self.assertFalse(combined["opening"])
        self.assertIn("Withheld proposal", " ".join(combined["gaps"]))
        self.assertIn("v3.4.1", " ".join(combined["gaps"]))
        with self.assertRaisesRegex(WorkspaceError, "current selection"):
            drafting.write(self.work)

    def test_velocity_notation_in_review_and_tex(self):
        draft = read_json(EXAMPLE / "claims.json")
        row = draft["introduction"][3]
        row["text"] = row["text"].replace("6.2 m/s", "6.2 m s⁻¹")
        self.assertEqual(self.replay(draft), 0)
        self.assertEqual(read_json(self.report)["claims"][3]["text"], row["text"])
        self.assertIn("+6.2 m/s", self.template.read_text())
        self.assertNotIn("⁻¹", self.template.read_text())

    def test_reject_untraceable_claims(self):
        for change, reason in [
            ({"evidence_ids": []}, "No passage"),
            ({"evidence_ids": ["ref-imaginary"]}, "ineligible"),
            ({"evidence_ids": ["ref-drift", "ref-drift"]}, "Repeated"),
            ({"kind": "author"}, "Wrong source type"),
            ({"text": r"Instrumental drift \cite{Activity}."}, "plain sentence"),
            ({"text": "We measured instrumental drift."}, "Separate"),
            ({"text": "Galaxies collide."}, "relevance"),
        ]:
            with self.subTest(change=change):
                draft = read_json(EXAMPLE / "claims.json")
                draft["introduction"][1].update(change)
                self.assertEqual(self.replay(draft), 3)
                self.assertIn(reason, " ".join(read_json(self.report)["claims"][1]["issues"]))

    def test_competing_interpretation_limitation_and_gap_are_required(self):
        draft = read_json(EXAMPLE / "claims.json")
        draft["related_work"] = draft["introduction"][1:2]
        self.assertEqual(self.replay(draft), 3)
        for role in ("alternative", "limitation", "gap"):
            self.assertIn(f"Missing {role}", " ".join(read_json(self.report)["issues"]))

    def test_negation_and_uncertainty_are_not_silently_dropped(self):
        draft = read_json(EXAMPLE / "claims.json")
        draft["related_work"][0]["text"] = (
            "The reference spectrum diagnoses changes on the target star."
        )
        draft["related_work"][1]["text"] = "Rotating starspots explain the radial velocity shift."
        self.assertEqual(self.replay(draft), 3)
        report = self.report.with_suffix(".md").read_text()
        self.assertIn("negative statement", report)
        self.assertIn("uncertainty", report)

    def test_each_paper_has_to_support_the_number_independently(self):
        packet = read_json(self.packet)
        packet["passages"][2]["text"] += "The radial velocity simulation used 8 observations."
        self.packet.write_text(json.dumps(packet))
        draft = read_json(EXAMPLE / "claims.json")
        draft["related_work"][1].update(
            text="Instrumental drift and starspots can affect all 8 observations.",
            evidence_ids=["ref-spots", "ref-drift"],
        )
        self.assertEqual(self.replay(draft), 3)
        self.assertIn("Calibration lacks", self.report.with_suffix(".md").read_text())

    def test_model_only_sees_permitted_passages(self):
        packet = read_json(self.packet)
        packet["passages"].append(
            dict(packet["passages"][0], id="ref-hidden", key="Hidden", text="SECRET EXCERPT")
        )
        self.packet.write_text(json.dumps(packet))
        with patch(
            PROPOSE, return_value={"parsed_response": read_json(EXAMPLE / "claims.json")}
        ) as model:
            drafting.literature(self.work, no_compile=True)
        payload = json.loads(model.call_args.kwargs["contents"][1])
        self.assertNotIn("SECRET EXCERPT", json.dumps(payload))
        self.assertEqual(payload["required_keys"], ["Calibration"])
        self.assertEqual(payload["passages"]["ref-drift"]["key"], "Calibration")
        self.assertNotIn("ref-hidden", read_json(self.report)["passages"])
        draft = read_json(EXAMPLE / "claims.json")
        draft["introduction"][1]["evidence_ids"] = ["ref-hidden"]
        self.assertEqual(self.replay(draft), 3)

    def test_reviewed_library_required_and_duplicate_ids_rejected(self):
        packet = read_json(self.packet)
        packet["passages"].append(packet["passages"][0])
        self.packet.write_text(json.dumps(packet))
        original = self.template.read_text()
        with self.assertRaisesRegex(WorkspaceError, "Duplicate passage"):
            drafting.literature(self.work, claims=EXAMPLE / "claims.json", no_compile=True)
        self.assertEqual(original, self.template.read_text())
        (self.output / "reading_list.json").unlink()
        with self.assertRaises(WorkspaceError):
            drafting.literature(self.work, claims=EXAMPLE / "claims.json", no_compile=True)

    def test_rerun_retains_edited_original_and_recovers_generated_and_manual_versions(self):
        original = self.template.read_text().replace("Paper Title", "Our velocity study")
        self.template.write_text(original)
        self.assertEqual(self.replay(), 0)
        generated = self.template.read_text()
        self.template.write_text(generated.replace("Our simulated target", "The observed target"))
        manual = self.template.read_text()
        self.bib.write_text("% Manual bibliography")
        self.assertEqual(self.replay(), 0)
        self.assertEqual(Path(self.work.template_skeleton).read_text(), original)
        self.assertEqual(self.template.read_text(), generated)
        backups = list(Path(self.work.history).glob("literature_*/latex_writeup/template.tex"))
        saved = next(p for p in backups if p.read_text() == manual)
        self.assertEqual(saved.with_name("references.bib").read_text(), "% Manual bibliography")
        old = saved.parents[1] / "literature_agent_output"
        self.assertEqual((old / "updated_template.tex").read_text(), generated)
        self.assertTrue(read_json(old / "literature_claims.json")["ready"])

    def test_appendix_checked_in_every_bundled_template(self):
        from utils.factcheck import check

        for path in (ROOT / "templates").glob("*/template.tex"):
            with self.subTest(template=path.parent.name):
                tex = path.read_text().replace(
                    r"% \appendix", "\\appendix\n" + r"We measured 873.4 m/s \citep{Unapproved}."
                )
                line = next(i for i, s in enumerate(tex.splitlines(), 1) if "873.4" in s)
                self.assertIn(("Unapproved", line), [(c["key"], c["line"]) for c in cite_occurrences(tex)])
                with self.assertRaisesRegex(WorkspaceError, "Unapproved"):
                    check_citations(tex, {})
                self.assertIn(("873.4", line), [(r["number"], r["line"]) for r in check(tex, {})])

    def test_citation_variants_and_document_boundaries(self):
        from utils.factcheck import check

        for command in (r"\citep {Bad}", r"\Citet* [see] [p. 987] {Bad}", r"\citeyearpar{Bad}",
                        r"\nocite{Bad}", r"\citetalias{Bad}", r"\citepalias{Bad}", "\\citeauthor\n{Bad}", r"\parencite{Bad}"):
            with self.subTest(command=command):
                tex = (r"\cite{Preamble}\begin{document}" + "\n% \\end{document}\n"
                       + r"\bibliographystyle{1234}" + "\n" + command
                       + "\n\\end{document}\n" + r"1234 \citep{After}")
                self.assertEqual([c["key"] for c in cite_occurrences(tex, include_nocite=True)], ["Bad"])
                if "nocite" in command:
                    self.assertFalse(cite_occurrences(tex))
                self.assertFalse(check(tex, {}))
                with self.assertRaisesRegex(WorkspaceError, "Bad"):
                    check_citations(tex, {})

    def test_all_bundled_templates_keep_other_sections(self):
        for path in (ROOT / "templates").glob("*/template.tex"):
            with self.subTest(template=path.parent.name):
                original = path.read_text()
                self.template.write_text(original)
                Path(self.work.template_skeleton).write_text(original)
                self.assertEqual(self.replay(), 0)
                filled = self.template.read_text()
                for a, b in reversed(list(section_spans(filled).values())):
                    filled = filled[:a] + filled[b:]
                for a, b in reversed(list(section_spans(original).values())):
                    original = original[:a] + original[b:]
                self.assertEqual(original, filled)

    def test_entire_opening_is_protected_across_templates(self):
        for path in (ROOT / "templates").glob("*/template.tex"):
            self.template.write_text(path.read_text())
            Path(self.work.template_skeleton).write_text(path.read_text())
            self.assertEqual(self.replay(), 0)
            text = self.template.read_text()
            for name, (a, b) in section_spans(text).items():
                heading = "\\section{" + name + "}"
                begin = text.index(heading) + len(heading)
                after = text.index("\n", b + 1)
                edits = (
                    text[:begin] + "\nA new claim." + text[begin:],
                    text[:after] + "\n% \\section{Fake}\nA new claim." + text[after:],
                    text[:a] + "\n" + text[b:after] + text[a:b] + text[after:],
                    text.replace(heading, "% " + heading),
                )
                for index, changed in enumerate(edits):
                    with self.subTest(template=path.parent.name, section=name, edit=index):
                        self.template.write_text(changed)
                        with self.assertRaisesRegex(WorkspaceError, name):
                            drafting.check_opening(self.work, self.template)
            self.template.write_text(text.replace("Our simulated", "Our  \n simulated")
                                      .replace(r"\end{document}", "Body edit.\n" + r"\end{document}"))
            drafting.check_opening(self.work, self.template)

    def test_added_paragraph_blocks_promotion_and_withholds_opening(self):
        self.assertEqual(self.replay(), 0)
        text = self.template.read_text()
        changed = text.replace(r"\section{Related Work}",
                               "We confirmed a second planet.\n" + r"\section{Related Work}")
        self.template.write_text(changed)
        data = self.draft_review()
        self.assertFalse(data["opening"])
        self.assertIn("Opening changed in Introduction", " ".join(data["gaps"]))
        self.template.write_text(text)
        draft = Path(self.work.draft)
        draft.write_text(text)
        with (
            patch("methods.agents.section_writing_agent.call_llm_with_images",
                  return_value={"parsed_response": changed}),
            self.assertRaisesRegex(WorkspaceError, "Introduction"),
        ):
            drafting.write(self.work)
        saved, = Path(self.work.history).glob("rejected_write_*/**/candidate.tex")
        self.assertIn("second planet", saved.read_text())
        with self.assertRaisesRegex(WorkspaceError, "Introduction"):
            self.mock_refine(lambda tex, folder: changed)
        saved, = Path(self.work.refine_dir).glob("candidate_*/final_refined_paper.tex")
        self.assertIn("second planet", saved.read_text())
        self.assertEqual(self.work.latest_draft(), str(draft))
        self.assertEqual(draft.read_text(), text)

    def test_bibliography_checked_before_writing_and_before_replacement(self):
        self.assertEqual(self.replay(), 0)
        original = self.bib.read_text()
        draft = Path(self.work.draft)
        draft.write_text("Earlier draft")
        for edit in ("replace", "remove", "duplicate"):
            with self.subTest(edit=edit):
                if edit == "remove":
                    self.bib.unlink()
                elif edit == "duplicate":
                    self.bib.write_text("@book{Calibration,title={Other}}\n" + original)
                else:
                    self.bib.write_text(original.replace("Nightly wavelength calibration", "Other"))
                with (
                    patch("methods.agents.section_writing_agent.SectionWritingAgent") as writer,
                    self.assertRaisesRegex(WorkspaceError, "Calibration"),
                ):
                    drafting.write(self.work)
                writer.assert_not_called()
                self.assertEqual(draft.read_text(), "Earlier draft")
                self.bib.write_text(original)

        def change_during_write(**kwargs):
            self.bib.write_text(original.replace("Spots in rotating stars", "Other"))
            return {"parsed_response": self.template.read_text()}

        with (
            patch("methods.agents.section_writing_agent.call_llm_with_images", change_during_write),
            patch("pipeline.drafting.compile_tex") as compile_tex,
            self.assertRaisesRegex(WorkspaceError, "Activity"),
        ):
            drafting.write(self.work)
        compile_tex.assert_not_called()
        self.assertEqual(draft.read_text(), "Earlier draft")

    def test_unrelated_bibliography_edit_is_preserved(self):
        self.assertEqual(self.replay(), 0)
        revised = self.bib.read_text() + "\n@book{Other, title={Other work}}\n"
        self.bib.write_text(revised)
        with (
            patch(
                "methods.agents.section_writing_agent.call_llm_with_images",
                return_value={"parsed_response": self.template.read_text()},
            ),
            patch("pipeline.drafting.compile_tex", return_value=self.work.template),
        ):
            drafting.write(self.work)
        self.assertTrue(Path(self.work.draft).is_file())
        self.assertEqual(self.bib.read_text(), revised)

    def test_missing_draft_bibliography_withholds_opening(self):
        self.replay()
        self.bib.unlink()
        data = self.draft_review()
        self.assertFalse(data["opening"])
        self.assertIn("Missing draft bibliography", " ".join(data["gaps"]))

    def mock_refine(self, transform):
        def render(texfile_path):
            src = Path(texfile_path)
            text = transform(src.read_text(), src.parent)
            if text is not None:
                src.with_name("final_refined_paper.tex").write_text(text)
            src.with_name("content_refinement_worklog.json").write_text("{}")
            pdf = src.with_name("final_refined_paper.pdf")
            pdf.touch()
            return str(pdf)

        with patch(
            "methods.agents.content_refinement_agent.ContentRefinementAgent.run", side_effect=render
        ) as render_mock:
            result = refine(self.work, review_model="reviewer")
            render_mock.assert_called_once()
            return result

    def test_failed_refinements_never_become_current(self):
        self.replay()
        shutil.copy(self.template, self.work.draft)
        first = self.mock_refine(lambda tex, folder: tex + "\n% approved")

        def change_bib(tex, folder):
            (folder / "references.bib").write_text("")
            return tex

        for error, transform in (
            ("Opening changed", lambda tex, folder: tex.replace("+6.2", "+16.2")),
            ("Unapproved", lambda tex, folder: tex.replace(r"\end{document}", r"\Citet{Unapproved}")),
            ("Calibration", change_bib),
            ("no manuscript", lambda tex, folder: None),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(WorkspaceError, error):
                self.mock_refine(transform)
            self.assertEqual(self.work.latest_draft(), first)
            self.assertEqual(self.work.refine_rounds(), ["round_1"])
        second = self.mock_refine(lambda tex, folder: tex)
        self.assertIn("% approved", Path(second).read_text())
        self.assertEqual(self.work.latest_draft(), second)

    def test_refinement_checks_round_inputs_and_evidence_changes(self):
        self.replay()
        shutil.copy(self.template, self.work.draft)
        first = self.mock_refine(lambda tex, folder: tex)
        bib = Path(first).with_name("references.bib")
        bib.write_text("% deleted entries")
        with patch("methods.agents.content_refinement_agent.ContentRefinementAgent.run") as run:
            with self.assertRaisesRegex(WorkspaceError, "Calibration"):
                refine(self.work)
            run.assert_not_called()
        shutil.copy(self.bib, bib)

        def change_passage(tex, folder):
            self.packet.write_text(self.packet.read_text() + "\n")
            return tex

        with self.assertRaisesRegex(WorkspaceError, "current selection"):
            self.mock_refine(change_passage)
        self.assertEqual(self.work.latest_draft(), first)

    def test_new_write_starts_new_series_without_deleting_old_rounds(self):
        self.replay()
        shutil.copy(self.template, self.work.draft)
        old = self.mock_refine(lambda tex, folder: tex + "\n% older")
        with (
            patch("methods.agents.section_writing_agent.call_llm_with_images",
                  return_value={"parsed_response": self.template.read_text() + "\n% newer"}),
            patch("pipeline.drafting.compile_tex", return_value=self.work.template),
        ):
            drafting.write(self.work)
        self.assertEqual(self.work.latest_draft(), self.work.draft)
        self.assertIn("% older", Path(old).read_text())
        Path(old).parent.rename(Path(self.work.root) / "saved_round")
        new = self.mock_refine(lambda tex, folder: tex)
        self.assertEqual(Path(new).parent.name, "round_2")
        self.assertIn("% newer", Path(new).read_text())
        self.assertEqual(self.work.latest_draft(), new)

    def test_body_writer_cannot_change_reviewed_opening(self):
        self.assertEqual(self.replay(), 0)
        draft = Path(self.work.draft)
        draft.write_text("Author body")
        text = self.template.read_text()
        with (
            patch(
                "methods.agents.section_writing_agent.call_llm_with_images",
                return_value={"parsed_response": text.replace("+6.2", "+16.2")},
            ),
            self.assertRaisesRegex(WorkspaceError, "Opening changed"),
        ):
            drafting.write(self.work)
        self.assertEqual(draft.read_text(), "Author body")
        self.packet.write_text(self.packet.read_text().replace("Rotating", "Dark rotating"))
        with self.assertRaisesRegex(WorkspaceError, "current selection"):
            drafting.write(self.work)

    def test_edit_claims_and_replay_before_writing(self):
        self.assertEqual(self.replay(), 0)
        path = self.output / "literature_draft.json"
        path.write_text(path.read_text().replace("across nights", "between nights"))
        with self.assertRaisesRegex(WorkspaceError, "claims or review changed"):
            drafting.write(self.work)
        drafting.literature(self.work, claims=path, no_compile=True)
        text = self.template.read_text()
        self.assertIn("drift between nights", text)
        with (
            patch(
                "methods.agents.section_writing_agent.call_llm_with_images",
                return_value={"parsed_response": text},
            ),
            patch("pipeline.drafting.compile_tex", return_value=self.work.template),
        ):
            drafting.write(self.work)
        self.assertIn("drift between nights", Path(self.work.draft).read_text())
