"""Offline compatibility tests using the CLI and a small Papertrail index."""

import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils import citecheck

ROOT = Path(__file__).resolve().parents[1]
BIB = "@article{A, doi = {10.1234/atlas}}"
DOC = "doi-10.1234_atlas"
QUOTE = "Our spectra cover the entire visible range."
TEX = r"We use the visible spectra \citep{A}."


def model(prompt):
    ids = re.findall(r"^claim_id: (\w+)", prompt, re.M)
    return {
        "results": [
            {
                "claim_id": cid,
                "verdict": "supported",
                "explanation": str(i),
                "evidence": [{"node_id": "n", "quote": QUOTE}],
            }
            for i, cid in enumerate(ids)
        ]
    }


class OfflineWorkflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / "work"
        self.cache = self.root / "cache.json"
        (self.root / "data").mkdir()
        db = sqlite3.connect(self.root / "data/kb.sqlite")
        db.executescript("""
            CREATE TABLE docs(doc_id, has_fulltext);
            CREATE TABLE nodes(id INTEGER PRIMARY KEY, doc_id, node_id, kind, block_type,
                               parent_title, page, text);
        """)
        db.execute("INSERT INTO docs VALUES (?, 1)", (DOC,))
        db.execute("INSERT INTO nodes VALUES (1, ?, 'n', 'leaf', 'paragraph', 'Results', 0, ?)", (DOC, QUOTE))
        db.commit()
        db.close()

    def cli(self, command, *args):
        return subprocess.run(
            [sys.executable, "-B", ROOT / "run_steps.py", command, "--workdir", self.work, *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def init(self):
        src = self.root / "materials"
        src.mkdir()
        (src / "idea.md").write_text("Atlas")
        (src / "experimental_log.md").write_text("Measured 42 spectra")
        self.cli("init", "--materials", src, "--cutoff", "2026-01")

    def test_workspace_and_cli(self):
        self.init()
        self.assertEqual(json.loads((self.work / "config.json").read_text())["research_cutoff"], "2026-01")
        self.assertIn("init", json.loads((self.work / "state.json").read_text()))
        self.assertIn("[x] init", self.cli("status"))
        latex = self.work / "latex_writeup"
        self.assertEqual(
            (latex / "template.tex").read_bytes(), (latex / "template_skeleton.tex").read_bytes()
        )
        (latex / "raw_draft_paper.tex").write_text("Measured 52 spectra")
        self.cli("factcheck")
        self.assertIn("52", (latex / "raw_draft_paper_factcheck.md").read_text())

    def check_draft(self, tex=TEX, llm=model, **opts):
        return citecheck.run(tex, BIB, str(self.root), "test", str(self.cache), llm, **opts)

    def review_inputs(self, tex, *, bib=BIB + "\n@article{B, doi={10.1234/other}}", llm=model, **opts):
        from citations import CitationChecker, Corpus

        self.init()
        draft = self.work / "latex_writeup/raw_draft_paper.tex"
        draft.write_text(tex)
        draft.with_name("references.bib").write_text(bib)
        with Corpus(self.root) as corpus:
            checker = CitationChecker(corpus, llm, "test", self.cache)
            result = checker.check(tex, draft.with_name("references.bib").read_text(), **opts)
        report = draft.with_name("raw_draft_paper_citecheck.md")
        result.write_report(report, tex_path=draft)
        return draft, report.with_suffix(".json")

    def review_output(self, *args):
        self.cli("review-draft", *args)
        path = self.work / "latex_writeup/raw_draft_paper_review.json"
        return json.loads(path.read_text()), path.with_suffix(".md").read_text()

    def test_papertrail_manuscript(self):
        tex = "Context.\n\n% private\n" + TEX + r" Again \citep[see]{A,B}. \nocite{C}"
        draft, _ = self.review_inputs(tex)
        export = draft.with_name("raw_draft_paper_papertrail.json")
        self.review_output()
        self.assertFalse(export.exists())
        self.review_output("--papertrail")
        data = json.loads(export.read_text())
        self.assertEqual(data["format"], "papertrail.manuscript.v1")
        self.assertEqual(data["blocks"][0], ["Context."])
        self.assertNotIn("private", export.read_text())
        self.assertNotIn("authors_note", export.read_text())
        rows = data["citations"]
        self.assertEqual([r["key"] for r in rows], ["A", "A", "B"])
        self.assertEqual([p for p in data["blocks"][1] if isinstance(p, dict)],
                         [{"claim_id": r["claim_id"]} for r in rows])
        self.assertNotEqual(rows[0]["claim_id"], rows[1]["claim_id"])
        self.assertEqual(rows[0]["doc_id"], DOC)
        self.assertEqual(rows[0]["evidence"][0]["quote"], QUOTE)
        self.assertFalse(rows[2]["evidence"])
        draft.write_text(tex.replace("use", "saw"))
        self.review_output("--papertrail")
        changed = json.loads(export.read_text())["citations"][0]
        self.assertEqual(changed["verdict"], "unchecked")
        self.assertFalse(changed["evidence"])

    def test_export_explains_missing_checks_and_omits_confirmation_notes(self):
        note = "Private library correspondence"
        draft, report = self.review_inputs(r"Atlas \citep{B}.", author_checked={"B": note})
        (self.work / "citecheck_author_checked.json").write_text(json.dumps({"B": note}))
        export = draft.with_name("raw_draft_paper_papertrail.json")
        _, md = self.review_output("--papertrail")
        self.assertIn(note, md)
        self.assertNotIn(note, export.read_text())
        self.assertEqual(json.loads(export.read_text())["citations"][0]["verdict"], "author_checked")
        report.rename(report.with_suffix(".old"))
        self.review_output("--papertrail")
        row, = json.loads(export.read_text())["citations"]
        self.assertEqual(row["verdict"], "unchecked")
        self.assertIn("citecheck", row["explanation"])

    def test_export_withholds_partial_or_normalized_only_quotes(self):
        def normalized(prompt):
            reply = model(prompt)
            reply["results"][0]["evidence"][0]["quote"] = QUOTE.upper()
            return reply

        draft, report = self.review_inputs(TEX, llm=normalized)
        data = json.loads(report.read_text())
        row, = data["rows"]
        self.assertTrue(row["evidence"][0]["quote_ok"])
        for kind in ("normalized", "partial", "invalid node"):
            with self.subTest(kind=kind):
                row["explanation"] = "Original positive assessment"
                if kind != "normalized":
                    row["evidence"] = [
                        {"node_id": "n", "quote_ok": True, "quote": QUOTE, "literal_quote": QUOTE},
                        {"node_id": 123, "quote_ok": kind != "partial", "quote": QUOTE, "literal_quote": QUOTE},
                    ]
                report.write_text(json.dumps(data))
                self.review_output("--papertrail")
                export = draft.with_name("raw_draft_paper_papertrail.json")
                result, = json.loads(export.read_text())["citations"]
                self.assertEqual(result["verdict"], "unchecked")
                self.assertFalse(result["evidence"])
                self.assertIn("literal passage", result["explanation"])
                self.assertNotIn(row["explanation"], export.read_text())

    def test_review_combines_measurements_and_evidence_offline(self):
        text = "We measured 52 spectra. " + TEX + "\n" + r"More spectra \citep{A,B}."
        draft, report = self.review_inputs(text)
        original = report.read_bytes()
        data, md = self.review_output()
        self.assertEqual(data["measurements"][0]["citation_keys"], ["A"])
        self.assertEqual(data["counts"]["incomplete"], 1)
        self.assertEqual([r["verdict"] for r in data["citations"]], ["supported"] * 2 + ["no_fulltext"])
        self.assertIn(QUOTE, md)
        self.assertIn("confirm ownership", md)
        self.assertEqual(report.read_bytes(), original)
        self.assertEqual(draft.read_text(), text)
        extra = self.root / "more.md"
        extra.write_text("52 spectra")
        self.assertFalse(self.review_output("--sources", extra)[0]["measurements"])

    def test_review_partial_and_stale_reports(self):
        text = TEX + r" Other spectra \citep{B}."
        draft, report = self.review_inputs(text, keys=["A"])
        saved = self.root / "subset.json"
        report.rename(saved)
        self.assertEqual(self.review_output()[0]["counts"]["incomplete"], 2)
        data, _ = self.review_output("--cite-report", saved)
        self.assertEqual(data["counts"]["supported"], 1)
        self.assertEqual(data["counts"]["incomplete"], 1)
        saved.rename(report)
        draft.write_text(text.replace("visible", "infrared"))
        data, md = self.review_output()
        self.assertEqual(data["counts"]["incomplete"], 2)
        self.assertNotIn(QUOTE, md)
        draft.write_text(text)
        draft.with_name("references.bib").write_text(BIB.replace("/atlas", "/new"))
        self.assertEqual(self.review_output()[0]["counts"]["incomplete"], 2)

    def test_review_separates_exact_quoted_values_and_falls_back_after_edits(self):
        sentence = "The survey measured a depth of 134 ppm in the inner ring"
        quote = sentence + ". Additional exposures were omitted."
        with sqlite3.connect(self.root / "data/kb.sqlite") as db:
            db.execute("UPDATE nodes SET text=?", (quote,))
        with patch(f"{__name__}.QUOTE", quote):
            draft, report = self.review_inputs(sentence + r" \citep{A}.", mode="full")
        original = report.read_bytes()
        data, md = self.review_output()
        self.assertEqual(data["counts"]["measurements"], 0)
        self.assertEqual(data["counts"]["literature_measurements"], 1)
        value, = data["literature_measurements"]
        self.assertEqual((value["number"], value["citation_keys"], value["node_id"]), ("134", ["A"], "n"))
        self.assertEqual(value["claim_id"], data["citations"][0]["claim_id"])
        self.assertIn("Quoted literature values", md)
        self.assertIn("134 · A · n", md)
        self.assertIn("134", self.cli("factcheck"))
        self.assertEqual(report.read_bytes(), original)

        draft.write_text(draft.read_text().replace("inner", "outer"))
        data, _ = self.review_output()
        self.assertEqual(data["measurements"][0]["number"], "134")
        self.assertFalse(data["literature_measurements"])
        self.assertEqual(data["counts"]["incomplete"], 1)

    def test_numerical_review_requires_a_complete_sentence_in_the_paper(self):
        sentence = "The survey measured a signal of 134 Jy in the inner ring"
        with sqlite3.connect(self.root / "data/kb.sqlite") as db:
            db.execute("UPDATE nodes SET text=?", ("Results follow. " + sentence + ".",))
        with patch(f"{__name__}.QUOTE", sentence):
            _, report = self.review_inputs(sentence + r" \citep{A}.", mode="full")
        data, _ = self.review_output()
        self.assertEqual(data["counts"]["literature_measurements"], 1)
        for actual in (
            sentence.replace("Jy", r"$\mu$Jy") + ".",
            sentence.replace("Jy", "jy") + ".",
            sentence + " only in simulations.",
            "The following claim was rejected: " + sentence + ".",
        ):
            with self.subTest(actual=actual):
                with sqlite3.connect(self.root / "data/kb.sqlite") as db:
                    db.execute("UPDATE nodes SET text=?", (actual,))
                # Refresh the original report to exercise removal of a stale match.
                self.cli("citecheck", "--corpus", self.root, "--report-only")
                evidence = json.loads(report.read_text())["rows"][0]["evidence"][0]
                self.assertTrue(evidence["quote_ok"])
                self.assertNotIn("verbatim_sentence", evidence)
                data, _ = self.review_output()
                self.assertEqual(data["measurements"][0]["number"], "134")
                self.assertFalse(data["literature_measurements"])

    def test_full_read_cannot_clear_a_case_sensitive_unit_difference(self):
        sentence = "The survey measured a signal of 134 mJy in the inner ring"
        with sqlite3.connect(self.root / "data/kb.sqlite") as db:
            db.execute("UPDATE nodes SET text=?", (sentence.replace("mJy", "MJy") + ".",))
        with patch(f"{__name__}.QUOTE", sentence):
            _, report = self.review_inputs(sentence + r" \citep{A}.", mode="full")
        row, = json.loads(report.read_text())["rows"]
        self.assertTrue(row["evidence"][0]["quote_ok"])
        self.assertEqual(row["verdict"], "supported")
        data, _ = self.review_output()
        self.assertEqual(data["measurements"][0]["number"], "134")
        self.assertFalse(data["literature_measurements"])

    def test_unverified_selection_keeps_the_warning(self):
        from pipeline import Workspace

        sentence = "The survey measured a depth of 134 ppm in the inner ring"
        with sqlite3.connect(self.root / "data/kb.sqlite") as db:
            db.execute("UPDATE nodes SET text=?", (sentence + ".",))
        with patch(f"{__name__}.QUOTE", sentence):
            self.review_inputs(sentence + r" \citep{A}.", mode="full")
        self.assertTrue(self.review_output()[0]["literature_measurements"])
        policy = Path(Workspace(str(self.work)).materials) / "citation_policy.yaml"
        policy.write_text("papers:\n  A:\n    policy: excluded\n")
        data, _ = self.review_output()
        self.assertIn("Cannot verify the paper selection", " ".join(data["gaps"]))
        self.assertEqual(data["measurements"][0]["number"], "134")
        self.assertFalse(data["literature_measurements"])

    def test_review_points_to_a_paraphrased_value_but_keeps_the_warning(self):
        quote = "The depth measured through the smaller mask was 134 ppm."
        with sqlite3.connect(self.root / "data/kb.sqlite") as db:
            db.execute("UPDATE nodes SET text=?", (quote,))
        with patch(f"{__name__}.QUOTE", quote):
            self.review_inputs(r"The small aperture gave a depth of 134 ppm \citep{A}.", mode="full")
        data, md = self.review_output()
        warning, = data["measurements"]
        self.assertEqual(warning["matching_nodes"], ["n"])
        self.assertFalse(data["literature_measurements"])
        self.assertIn("Matching quantity in A · n", md)

    def test_author_result_attributed_to_a_paper(self):
        def verdicts(prompt):
            result = model(prompt)
            # A deliberately overconfident model accepts the misattribution.
            # Give the unrelated last claim a negative verdict.
            result["results"][-1]["verdict"] = "not_supported"
            return result

        self.review_inputs(
            "We measured +7.30 m/s. " + TEX + "\n\n"
            r"The atlas measured +7.30 m/s \citep{A}." + "\n\n"
            r"The other atlas measured +7.30 m/s \citep{B}." + "\n\n"
            r"The atlas covered the infrared \citep{A}.",
            llm=verdicts, mode="full",
        )
        (self.work / "raw_materials/experimental_log.md").write_text("Velocity +7.30 m/s")
        data, _ = self.review_output()
        self.assertFalse(data["measurements"])
        good, misattributed, missing, unsupported = data["citations"]
        self.assertEqual(good["status"], "supported")
        self.assertEqual(misattributed["status"], "review")
        self.assertEqual(misattributed["numbers_not_in_paper"], ["7.30"])
        self.assertEqual((missing["verdict"], missing["status"]), ("no_fulltext", "incomplete"))
        self.assertEqual((unsupported["verdict"], unsupported["status"]), ("not_supported", "review"))

    def test_review_separates_paper_hints_and_missing_quotes(self):
        _, report = self.review_inputs(r"The atlas has 42 spectra \citep{A}.")
        data, md = self.review_output()
        self.assertFalse(data["measurements"])
        self.assertEqual(data["counts"]["review"], 1)
        self.assertIn("Numbers absent from the paper", md)
        content = json.loads(report.read_text())
        content["rows"][0]["evidence"][0]["quote_ok"] = False
        report.write_text(json.dumps(content))
        data, md = self.review_output()
        self.assertEqual(data["counts"]["incomplete"], 1)
        self.assertNotIn(QUOTE, md)

    def test_review_keeps_author_confirmation_separate(self):
        notes = {"B": "Checked the printed atlas."}
        self.review_inputs(r"The atlas \citep{B}.", author_checked=notes)
        path = self.work / "citecheck_author_checked.json"
        path.write_text(json.dumps(notes))
        data, md = self.review_output()
        self.assertEqual(data["counts"]["author_checked"], 1)
        self.assertEqual(data["counts"]["supported"], 0)
        self.assertIn(notes["B"], md)
        path.write_text("{}")
        self.assertEqual(self.review_output()[0]["counts"]["incomplete"], 1)

    def test_author_confirmation_requires_same_unidentified_entry(self):
        notes = {"B": "Checked the printed atlas."}
        bib = BIB + "\n@book{B, title={Printed atlas}, year={2018}}"
        draft, report = self.review_inputs(r"The atlas \citep{B}.", bib=bib, author_checked=notes)
        (self.work / "citecheck_author_checked.json").write_text(json.dumps(notes))
        refs = draft.with_name("references.bib")
        refs.write_text(bib.replace("/atlas", "/new"))
        self.assertEqual(self.review_output()[0]["counts"]["author_checked"], 1)
        refs.write_text(bib.replace("Printed atlas", "Another book"))
        data, md = self.review_output()
        self.assertEqual(data["counts"]["incomplete"], 1)
        self.assertNotIn(notes["B"], md)
        refs.write_text(bib)
        legacy = json.loads(report.read_text())
        legacy["rows"][0].pop("entry_hash", None)
        report.write_text(json.dumps(legacy))
        self.assertEqual(self.review_output()[0]["counts"]["incomplete"], 1)

    def test_review_does_not_upgrade_old_verdict_on_report_rewrite(self):
        _, report = self.review_inputs(TEX)
        content = json.loads(report.read_text())
        content["prompt_version"] = "old-prompt"
        report.write_text(json.dumps(content))
        self.cli("citecheck", "--corpus", self.root, "--report-only")
        data, md = self.review_output()
        self.assertEqual(data["counts"]["incomplete"], 1)
        self.assertIn("prompt changed", md)
        self.assertNotIn(QUOTE, md)

    def test_full_read_cache_and_report(self):
        rows = self.check_draft(mode="full")
        self.assertEqual(rows[0]["verdict"], "supported")
        self.assertTrue(self.check_draft(llm=self.fail, mode="full")[0]["cached"])
        citecheck.annotate_evidence(rows, citecheck.Corpus(str(self.root)), TEX)
        md, js = self.root / "out.md", self.root / "out.json"
        citecheck.write_report(
            rows, {}, "d.tex", md, js, "test", "http://localhost", "full", citecheck.Stats()
        )
        self.assertIn(QUOTE, md.read_text())
        self.assertEqual(json.loads(js.read_text())["rows"], rows)

    def test_cache_tracks_paragraph_and_section_context(self):
        tex = ("\\section{Methods}\n\nThe survey used visible spectra. "
               r"The measurements were calibrated independently. This range was covered \citep{A}.")
        for version in (tex, tex.replace("visible", "infrared"), tex.replace("Methods", "Results")):
            with self.subTest(tex=version):
                self.assertFalse(self.check_draft(version, mode="full")[0].get("cached"))
                self.assertTrue(self.check_draft(version, llm=self.fail, mode="full")[0]["cached"])

    def test_comment_lines_do_not_hide_claim_context(self):
        tex = ("The survey used visible spectra.\n  % \\end{document}\n"
               "This range was\n% author note\n" + r"covered \citep{A}.")
        row, = self.check_draft(tex, mode="full")
        self.assertEqual(row["line"], 5)
        self.assertEqual(row["prev_sentence"], "The survey used visible spectra.")
        self.assertIn("This range was covered", row["sentence"])
        self.assertNotIn("author note", row["paragraph"])
        revised = tex.replace("visible", "infrared")
        self.assertFalse(self.check_draft(revised, mode="full")[0].get("cached"))
        self.assertTrue(self.check_draft(revised, mode="full", llm=self.fail)[0]["cached"])

    def test_grouped_citations_and_missing_fulltext(self):
        rows = self.check_draft(r"\citep{A,B} % \citep{C}")
        self.assertEqual({r["key"]: r["verdict"] for r in rows}, {"A": "supported", "B": "no_fulltext"})

    def test_same_line_claims_have_separate_verdicts_and_cache_entries(self):
        tex = TEX + r" They also cover the infrared \citep{A}."
        rows = self.check_draft(tex)
        self.assertEqual(len({row["claim_id"] for row in rows}), 2)
        self.assertEqual([row["explanation"] for row in rows], ["0", "1"])
        cached = self.check_draft(tex, llm=self.fail)
        self.assertEqual([row["explanation"] for row in cached], ["0", "1"])
        # Simulate a cache written by the previous version.
        old = json.loads(self.cache.read_text())
        for entry in old.values():
            entry.pop("distinct_occurrences", None)
            entry["explanation"] = "ambiguous"
        self.cache.write_text(json.dumps(old))
        self.assertEqual([r["explanation"] for r in self.check_draft(tex)], ["0", "1"])

    def test_repeated_paper_has_distinct_sentence_targets(self):
        prompts = []

        def capture(prompt):
            prompts.append(prompt)
            return model(prompt)

        second = r"They also cover the infrared \citep{A}."
        self.check_draft(TEX + "\n" + second, llm=capture, mode="full")
        (prompt,) = prompts
        self.assertEqual(
            re.findall(r"^target sentence: (.*)$", prompt, re.M),
            [s.replace(r"\citep{A}", r"⟦\citep{A}⟧") for s in (TEX, second)],
        )

    def test_citation_targets_include_claims_on_both_sides_of_colons(self):
        prompts = []

        def capture(prompt):
            prompts.append(prompt)
            return model(prompt)

        tex = (
            r"\citet{A} identified two limitations: the solution drifts by 3 m/s "
            "and the atlas ends at 900 nm. An unrelated observation follows. "
            r"The atlas covers the visible range (see: \citealt{A})."
        )
        self.check_draft(tex, llm=capture, mode="full")
        (prompt,) = prompts
        self.assertEqual(
            re.findall(r"^target sentence: (.*)$", prompt, re.M),
            [
                r"⟦\citet{A}⟧ identified two limitations: the solution drifts by 3 m/s "
                "and the atlas ends at 900 nm.",
                r"The atlas covers the visible range (see: ⟦\citealt{A}⟧).",
            ],
        )

    def test_wrapped_group_cannot_drop_negation_from_citation_target(self):
        prompts = []

        def capture(prompt):
            prompts.append(prompt)
            return model(prompt)

        tex = "Prior sentence.\n\\citet{A,\n        B} did not detect drift. Other work follows."
        rows = self.check_draft(tex, llm=capture, mode="full")
        target = r"⟦\citet{A, B}⟧ did not detect drift."
        self.assertEqual(re.findall(r"^target sentence: (.*)$", prompts[0], re.M), [target])
        self.assertEqual({row["sentence"] for row in rows}, {target})
        self.assertEqual({row["line"] for row in rows}, {2})
        self.assertEqual({row["cite"] for row in rows}, {"\\citet{A,\n        B}"})

    def test_standalone_checker_upgrades_routed_cache_to_full(self):
        from citations import CitationChecker, Corpus

        with Corpus(self.root) as corpus:
            corpus.save_summary(DOC, {"scope": []}, "test")
            checker = CitationChecker(corpus, model, "test", self.cache)
            routed = checker.check(TEX, BIB, mode="routed")
            self.assertEqual(routed.rows[0]["read"], "routed")
            result = checker.check(TEX, BIB)
            self.assertEqual(result.stats.calls["full"], 1)
            self.assertEqual(result.rows[0]["evidence"][0]["page"], 1)
            self.assertEqual(checker.check(TEX, BIB).stats.calls["full"], 0)
            self.assertEqual(checker.check(TEX, BIB, fresh=True).stats.calls["full"], 1)
        result.write_report(self.root / "check.md")
        self.assertEqual(json.loads((self.root / "check.json").read_text())["rows"], result.rows)

    def test_doi_url_resolves_same_document_for_fetch_notes_and_check(self):
        from utils import fulltext_fetch, paper_notes

        bib = BIB.replace("10.1234", "https://doi.org/10.1234")
        self.assertEqual(fulltext_fetch.bib_papers(["A"], bib)[0]["bibcode"], DOC)
        self.assertEqual(citecheck.bib_bibcodes(bib)["A"], DOC)
        self.assertEqual(paper_notes.library_docs(["A"], bib)["A"], DOC)

    def test_preserve_evidence_across_doi_wrappers_but_not_changed_ids(self):
        from citations import CitationChecker, Corpus

        draft, report = self.review_inputs(TEX, bib=BIB)
        # Saved reports and verdict caches from before paper_binding remain readable.
        for path in (report, self.cache):
            saved = json.loads(path.read_text())
            rows = saved["rows"] if path == report else saved.values()
            for row in rows:
                row.pop("paper_binding")
            path.write_text(json.dumps(saved))
        original = report.read_bytes()
        refs = draft.with_name("references.bib")
        alias = '@string{work = "https://doi.org/10.1234/atlas"}\n@article{A, doi=work}'
        refs.write_text(alias)
        data, _ = self.review_output()
        self.assertEqual(data["counts"]["supported"], 1)
        with Corpus(self.root) as corpus:
            checker = CitationChecker(corpus, model, "test", self.cache)
            self.assertTrue(checker.check(TEX, alias).rows[0]["cached"])
            checker.check(TEX, alias, fresh=True)
            # Same legacy corpus path, different additional identifier.
            revised = alias.replace("doi=work", "doi=work, eprint={2507.06357}")
            self.assertEqual(checker.check(TEX, revised).stats.calls["full"], 1)
        self.assertEqual(report.read_bytes(), original)
        # A new report includes the additional guard even without a reading list.
        with Corpus(self.root) as corpus:
            checker = CitationChecker(corpus, model, "test", self.cache)
            checker.check(TEX, alias).write_report(report.with_suffix(".md"), tex_path=draft)
        refs.write_text(revised)
        self.assertEqual(self.review_output()[0]["counts"]["incomplete"], 1)

    def test_author_checked_macro_cannot_be_rebound(self):
        notes = {"B": "Checked the printed atlas."}
        bib = '@string{booktitle="Atlas"}\n@book{B,title=booktitle,year=2018}'
        draft, _ = self.review_inputs(r"Atlas \citep{B}.", bib=bib, author_checked=notes)
        (self.work / "citecheck_author_checked.json").write_text(json.dumps(notes))
        self.assertEqual(self.review_output()[0]["counts"]["author_checked"], 1)
        draft.with_name("references.bib").write_text(bib.replace("Atlas", "Another book"))
        self.assertEqual(self.review_output()[0]["counts"]["incomplete"], 1)

    def test_missing_full_text_cannot_validate_a_proposed_fix(self):
        row = self.check_draft()[0]
        row["verdict"] = "not_supported"
        edit = {"kind": "narrow", "old": TEX, "new": r"We use spectra \citep{A}."}

        def recheck(*args):
            return [{"verdict": "no_fulltext", "key": "A", "explanation": ""}]

        (fix,) = citecheck.propose_fixes([row], TEX, lambda _: edit, recheck)
        self.assertEqual(fix["status"], "does not pass the re-check")

    def test_template_and_bibliography_edits_survive_literature_rerun(self):
        from unittest.mock import patch

        from pipeline import Workspace, drafting

        self.init()
        work = Workspace.open(self.work)
        Path(work.template).write_text("author metadata")
        Path(work.outline).write_text("{}")
        bib = Path(work.latex) / "references.bib"
        out = Path(work.lit_dir)
        out.mkdir()
        (out / "updated_template.tex").write_text("generated introduction")
        (out / "references.bib").write_text(BIB)
        (out / "citation_map.json").write_text("{}")
        with (
            patch("methods.agents.outline_agent.OutlineAgent") as outline,
            patch("methods.agents.literature_review_agent.HybridLiteratureAgent") as literature,
            patch("pipeline.drafting.compile_tex", return_value=work.template),
        ):
            drafting.outline(work)
            self.assertEqual(
                Path(outline.return_value.run.call_args.kwargs["latex_template_file"]).read_text(),
                "author metadata",
            )
            drafting.literature(work)
            bib.write_text("manual bibliography")
            Path(work.template).write_text("manual introduction")
            drafting.literature(work)
            source = Path(literature.call_args.kwargs["latex_template_path"])
            self.assertEqual(source.read_text(), "author metadata")
        backups = list(Path(work.history).glob("literature_*/latex_writeup/references.bib"))
        self.assertIn("manual bibliography", [p.read_text() for p in backups])
        self.assertIn("manual introduction", [p.with_name("template.tex").read_text() for p in backups])

    def test_missing_search_configuration_stops_the_literature_agent(self):
        from unittest.mock import Mock

        from methods.agents.literature_review_agent import HybridLiteratureAgent
        from utils.llm_gateway import SearchNotConfigured

        agent = object.__new__(HybridLiteratureAgent)
        agent._safe_print = Mock()
        agent._discover_candidates = Mock(side_effect=SearchNotConfigured("missing search"))
        with self.assertRaises(SearchNotConfigured):
            agent._execute_tasks_in_parallel([{"section": "Intro", "focus": "atlas"}], {}, {}, set(), None)
        agent._discover_candidates.assert_called_once()

    def test_failed_summaries_record_status_and_return_three(self):
        from unittest.mock import patch

        from pipeline.cli import main
        from utils import step_problems

        self.addCleanup(step_problems.clear)
        self.init()
        lit = self.work / "literature_agent_output"
        lit.mkdir()
        (lit / "references.bib").write_text(BIB)
        (lit / "citation_map.json").write_text('{"A": {}}')
        args = ["summaries", "--workdir", str(self.work), "--corpus", str(self.root)]
        with patch("utils.llm_backend_utils.call_llm_with_text_prompt", return_value={"parsed_response": {}}):
            self.assertEqual(main(args), 3)
        (status,) = (self.work / "logs").glob("*_summaries.status.json")
        self.assertEqual(json.loads(status.read_text())["status"], "failed")
        good = {"parsed_response": {"summary": {"scope": [{"text": "visible", "node_ids": ["n"]}]}}}
        with patch("utils.llm_backend_utils.call_llm_with_text_prompt", return_value=good):
            self.assertEqual(main(args), 0)
        self.assertEqual(len(list((self.work / "logs").glob("*_summaries.status.json"))), 2)

    def citation_workspace(self):
        self.init()
        folder = self.work / "latex_writeup"
        (folder / "raw_draft_paper.tex").write_text(TEX + r" Other spectra \citep{B}.")
        (folder / "references.bib").write_text(BIB + "\n@article{B, doi={10.1234/other}}")
        return folder / "raw_draft_paper_citecheck.json"

    def check_cli(self, *flags):
        from pipeline.cli import main

        def mock_llm(prompt, *args, **kwargs):
            return {"parsed_response": model(prompt)}

        with patch("utils.llm_backend_utils.call_llm_with_text_prompt", side_effect=mock_llm):
            return main(["citecheck", "--workdir", str(self.work), "--corpus", str(self.root), *flags])

    def test_unconfigured_publisher_warns_and_keeps_complete_report_on_retry(self):
        from utils import step_problems

        report = self.citation_workspace()
        with patch("pipeline.verification.publish_results") as publish:
            self.assertEqual(self.check_cli(), 0)
            self.assertTrue(any("--no-publish" in p["message"] for p in step_problems.problems()))
            publish.assert_not_called()
        self.assertCountEqual([r["key"] for r in json.loads(report.read_text())["rows"]], ["A", "B"])
        before = {p: p.read_bytes() for p in (report, report.with_suffix(".md"))}
        self.assertEqual(self.check_cli("--no-publish", "--keys", "A"), 0)
        partial = report.with_name("raw_draft_paper_partial_citecheck.json")
        self.assertEqual([r["key"] for r in json.loads(partial.read_text())["rows"]], ["A"])
        self.assertTrue(partial.with_suffix(".md").exists())
        self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_report_only_requires_an_existing_partial_report(self):
        report = self.citation_workspace()
        self.assertEqual(self.check_cli("--no-publish"), 0)
        original = report.read_bytes()
        with self.assertRaisesRegex(SystemExit, "omit --keys"):
            self.check_cli("--report-only", "--keys", "A")
        self.assertEqual(self.check_cli("--no-publish", "--keys", "A"), 0)
        partial = report.with_name("raw_draft_paper_partial_citecheck.json")
        partial.with_suffix(".md").unlink()
        self.assertEqual(self.check_cli("--report-only", "--keys", "A"), 0)
        self.assertTrue(partial.with_suffix(".md").is_file())
        self.assertEqual(report.read_bytes(), original)

    def test_publication_failure_keeps_verdicts_and_fixes(self):
        report = self.citation_workspace()
        fixes = [{"id": "f1", "key": "A", "old": TEX, "new": "Revised.", "status": "passes",
                  "line": 1, "kind": "edit"}]

        def fail(*args, **kwargs):
            self.assertEqual(json.loads(report.read_text())["fixes"], fixes)
            self.assertIn("Revised.", report.with_suffix(".md").read_text())
            return subprocess.CompletedProcess([], 1, stderr="failed")

        with (
            patch("pipeline.verification.propose_edits", return_value=fixes),
            patch("citations.publish.subprocess.run", side_effect=fail) as publisher,
        ):
            self.assertEqual(self.check_cli("--papertrail-python", sys.executable, "--propose-fixes"), 3)
            publisher.assert_called_once()
        data = json.loads(report.read_text())
        self.assertEqual(data["fixes"], fixes)
        self.assertEqual({r["key"]: r["verdict"] for r in data["rows"]},
                         {"A": "supported", "B": "no_fulltext"})
        self.assertFalse(data["published"])

    def test_answer_links_survive_summary_failure(self):
        report = self.citation_workspace()
        receipt = {DOC: {"id": "answer-id"}}
        for failed in (False, True):
            with (
                self.subTest(failed=failed),
                patch("citations.publish.subprocess.run",
                      return_value=subprocess.CompletedProcess([], 0, stdout=json.dumps(receipt))),
                patch("pipeline.verification.publish_summaries",
                      side_effect=RuntimeError("summary failure") if failed else None),
            ):
                self.assertEqual(self.check_cli("--papertrail-python", sys.executable), 3 if failed else 0)
                self.assertEqual(json.loads(report.read_text())["published"], receipt)
                self.assertIn("#answer=answer-id", report.with_suffix(".md").read_text())

    def test_citecheck_report_only_and_citefix(self):
        from unittest.mock import patch

        from pipeline.cli import main

        self.init()
        latex = self.work / "latex_writeup"
        draft = latex / "raw_draft_paper.tex"
        draft.write_text(TEX)
        (latex / "references.bib").write_text(BIB)

        def mock_llm(prompt, *args, **kwargs):
            return {"parsed_response": model(prompt)}

        with patch("utils.llm_backend_utils.call_llm_with_text_prompt", side_effect=mock_llm):
            status = main(
                ["citecheck", "--workdir", str(self.work), "--corpus", str(self.root), "--no-publish"]
            )
            self.assertEqual(status, 0)
        self.cli("citecheck", "--corpus", self.root, "--report-only")
        report = latex / "raw_draft_paper_citecheck.json"
        data = json.loads(report.read_text())
        self.assertEqual(data["rows"][0]["verdict"], "supported")
        data["fixes"] = [
            {"id": "fix", "old": "We use", "new": "We analyze"},
            {"id": "skip", "old": "visible", "new": "other"},
        ]
        report.write_text(json.dumps(data))
        saved = report.read_bytes()
        self.cli("citefix", "--apply", "fix")
        corrected = latex / "raw_draft_paper_corrected.tex"
        self.assertEqual(corrected.read_text(), TEX.replace("We use", "We analyze"))
        pending = json.loads((latex / "raw_draft_paper_corrected_review.json").read_text())
        self.assertEqual(pending["citations"][0]["verdict"], "unchecked")
        # A proposal can already have populated the full-read cache for the
        # revised sentence. Explicit rechecking must ask again after selection.
        with patch("utils.llm_backend_utils.call_llm_with_text_prompt", side_effect=mock_llm):
            self.assertEqual(main([
                "citecheck", "--workdir", str(self.work), "--tex", str(corrected),
                "--corpus", str(self.root), "--mode", "full", "--no-publish",
            ]), 0)
        with (
            patch("utils.llm_backend_utils.call_llm_with_text_prompt", side_effect=mock_llm) as llm,
            patch("pipeline.verification.publish_results") as publish,
        ):
            status = main(["citefix", "--workdir", str(self.work), "--apply", "fix",
                           "--recheck", "--corpus", str(self.root)])
            self.assertEqual(status, 0)
            llm.assert_called_once()
            self.assertIn("We analyze", llm.call_args.args[0])
            publish.assert_not_called()
        reviewed = json.loads((latex / "raw_draft_paper_corrected_2_review.json").read_text())
        self.assertEqual(reviewed["citations"][0]["status"], "supported")
        self.assertEqual(corrected.read_text(), TEX.replace("We use", "We analyze"))
        self.assertEqual(report.read_bytes(), saved)
        self.assertEqual(draft.read_text(), TEX)
        previous = latex / "raw_draft_paper_corrected_3_partial_citecheck.json"
        previous.write_text("{}")
        with patch("pipeline.verification.citecheck", side_effect=RuntimeError("read failed")):
            with self.assertRaisesRegex(RuntimeError, "read failed"):
                main(["citefix", "--workdir", str(self.work), "--apply", "fix",
                      "--recheck", "--corpus", str(self.root)])
        fallback = json.loads((latex / "raw_draft_paper_corrected_4_review.json").read_text())
        self.assertEqual(fallback["citations"][0]["verdict"], "unchecked")
        self.assertEqual(previous.read_text(), "{}")

    def test_fulltexts_retry_failed_normalized_arxiv_doi(self):
        from methods.literature_inputs import identifier
        from pipeline.cli import main
        from utils import fulltext_fetch as ff

        self.init()
        doi = identifier("10.48550/arXiv.2507.06357").removeprefix("doi:")
        bib = "@article{Li, doi={" + doi + "}}"
        (self.work / "latex_writeup/references.bib").write_text(bib)
        lit = self.work / "literature_agent_output"
        lit.mkdir()
        (lit / "citation_map.json").write_text('{"Li": {}}')
        args = ["fulltexts", "--workdir", str(self.work), "--corpus", str(self.root)]
        with patch.object(ff, "time"), patch.object(ff, "_get", return_value=None) as get:
            main(args)
            main(args)
            self.assertEqual(get.call_count, 1)
            get.return_value = unittest.mock.Mock(status_code=200, content=b"%PDF-" + b"x" * ff.MIN_BYTES)
            main([*args, "--retry-failed"])
            self.assertEqual(get.call_count, 2)
            self.assertEqual(get.call_args.args[1], "https://arxiv.org/pdf/2507.06357")
        (paper,) = json.loads((self.work / "wanted_fulltexts.json").read_text())["papers"]
        self.assertEqual(paper["links"], {"arxiv": "https://arxiv.org/abs/2507.06357"})
        self.assertTrue((self.root / "sources" / paper["file"]).is_file())

    def test_fulltexts_uses_same_index_as_standalone_checker(self):
        self.init()
        lit = self.work / "literature_agent_output"
        lit.mkdir()
        (lit / "citation_map.json").write_text('{"A": {"title": "Atlas"}}')
        (self.work / "latex_writeup/references.bib").write_text(BIB)
        self.cli("fulltexts", "--corpus", self.root, "--no-fetch")
        self.assertEqual(json.loads((self.work / "wanted_fulltexts.json").read_text())["papers"], [])

    def test_routed_check_escalates_and_full_reuses_it(self):
        with citecheck.Corpus(self.root) as corpus:
            corpus.save_summary(DOC, {"scope": []}, "test")

        def escalate(prompt):
            return model(prompt) if "=== THE CITED PAPER (" in prompt else {}

        (row,) = self.check_draft(llm=escalate, mode="routed")
        self.assertEqual(row["read"], "routed→full")
        self.assertTrue(self.check_draft(llm=self.fail, mode="full")[0]["cached"])

    def test_cli_figure_registration_and_removal(self):
        self.init()
        source = self.root / "plot.png"
        source.write_bytes(b"fixture")
        self.cli("add-figure", "--file", source, "--caption", "Caption", "--verification", "42")
        images = self.work / "latex_writeup/figures"
        self.assertEqual(json.loads((images / "info.json").read_text())[0]["verification"], "42")
        self.cli("remove-figure", "--name", source.name)
        self.assertEqual(json.loads((images / "info.json").read_text()), [])
        self.assertTrue((images / source.name).is_file())
