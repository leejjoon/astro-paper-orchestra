import json
import unittest
from unittest.mock import AsyncMock

from scicollab.worker_sdk import (
    GenerationResult,
    InMemoryMockTransport,
    RunExecutionEnvelope,
)
from temporalio.exceptions import ApplicationError

from integrations.scicollab.capabilities.staged_outline import (
    BODY_ID,
    RESEARCH_ID,
    StagedOutline,
    assemble_research,
)
from integrations.scicollab.outline_schema import valid_outline
from integrations.scicollab.tests.test_outline import FILES, FIXTURE
from integrations.scicollab.worker import StagedOutline31Host, StagedOutlineHost


def body():
    return {
        "sections": {
            "s1": {"subheading": "Sky subtraction", "author_question": ""},
            "s2": {"subheading": "Residuals", "author_question": "How were errors estimated?"},
        },
        "placement": {"e1": "s2", "f1": "s2"},
    }


def research():
    def topic(name):
        return {
            "topic": name,
            "method": name,
            "limitation_question": "What limits sensitivity?",
            "query": name + " residuals",
            "relevance": "Compare sky models.",
        }

    return {
        "motivation_question": "How can we reduce sky residuals?",
        "gap_question": "Which methods generalize?",
        "query_a": "sky subtraction",
        "query_b": "simulated spectra",
        "query_c": "sky residuals",
        "overview": "Compare sky models.",
        "first": topic("Constant subtraction"),
        "second": topic("Linear fit"),
    }


def generation(value, model="pilot"):
    return GenerationResult(
        json=value, provider="internal", model=model, inputTokens=8, outputTokens=20, costUsd=0.01
    )


class StagedTests(unittest.IsolatedAsyncioTestCase):
    def test_topic_sentences_stay_intact_in_the_original_field(self):
        reply = research()
        reply["first"]["topic"] = "Sky subtraction."
        reply["second"]["topic"] = "How reliable are the fits?"
        related = assemble_research(reply, cutoff="2026-10")["related_work_strategy"]
        self.assertIn("“Sky subtraction” and “How reliable are the fits?”", related["overview"])
        first = related["subsections"][0]
        self.assertEqual(first["subsection_title"], "Sky subtraction.")
        self.assertEqual(
            first["sota_investigation_mission"], "Investigate prior work on “Sky subtraction”."
        )
        reply["first"]["topic"] = "x" * 512
        related = assemble_research(reply, cutoff="2026-10")["related_work_strategy"]
        self.assertIn("two topics below", related["overview"])
        self.assertEqual(related["subsections"][0]["subsection_title"], "x" * 512)

    def setUp(self):
        t = self.t = InMemoryMockTransport()
        self.host = StagedOutlineHost(t, "test")
        self.base = {
            "schemaVersion": 2,
            "manuscriptId": "paper",
            "parentSnapshotId": None,
            "materials": {k: k for k in FILES},
            "draft": "draft",
            "outline": "prior",
        }
        t.artifacts = {k: (FIXTURE / name).read_bytes() for k, name in FILES.items()}
        t.artifacts["base"] = json.dumps(self.base).encode()
        self.env = RunExecutionEnvelope(
            capability_id=StagedOutline.meta.id,
            workspace_id="ws",
            run_id="run",
            inputs={"snapshotId": "base", "researchCutoff": "2026-10"},
            context_refs={"artifactIds": ["base", *FILES, "draft", "prior"]},
        )
        t.generate = AsyncMock(side_effect=[generation(body()), generation(research())])
        t.write_artifact_bytes = AsyncMock(wraps=t.write_artifact_bytes)

    async def execute(self):
        cap, ctx = self.host.context_for(self.env)
        result = (await cap.execute(ctx)).model_dump(by_alias=True)
        bundle = json.loads(self.t.artifacts[result["bundleArtifactId"]])
        return bundle, json.loads(self.t.artifacts[bundle["outlineId"]])

    async def test_assembled_candidate(self):
        bundle, plan = await self.execute()
        t = self.t
        requests = [c.args[1] for c in t.generate.await_args_list]
        self.assertEqual([r["callId"] for r in requests], [BODY_ID, RESEARCH_ID])
        self.assertEqual([r["maxTokens"] for r in requests], [4096, 4096])
        self.assertEqual(requests[0]["messages"][1], requests[1]["messages"][1])
        self.assertIn("2026-10", requests[1]["messages"][0]["content"])
        self.assertTrue(valid_outline(plan, bundle["evidence"]))
        self.assertEqual(
            json.loads(t.artifacts[bundle["candidateId"]]),
            {**self.base, "parentSnapshotId": "base", "outline": bundle["outlineId"]},
        )
        self.assertEqual(bundle["schemaVersion"], 2)
        self.assertEqual(
            bundle["usage"],
            {
                "inputTokens": 16,
                "outputTokens": 40,
                "costUsd": 0.02,
                "model": "pilot",
                "provider": "internal",
            },
        )
        self.assertEqual(bundle["maxTokens"], 8192)
        self.assertEqual([c["callId"] for c in bundle["calls"]], [BODY_ID, RESEARCH_ID])
        self.assertNotIn("subheading", json.dumps(bundle["calls"]))
        methods, results = [s["subsections"][0] for s in plan["section_plan"]]
        self.assertEqual(methods["claim_links"], [{"kind": "question", "evidence_ids": []}])
        self.assertIn("4 counts for constant subtraction", results["content_bullets"][0])
        self.assertIn("residuals.pdf", results["content_bullets"][0])
        ids = results["claim_links"][0]["evidence_ids"]
        self.assertEqual([i[:2] for i in ids], ["p-", "m-", "m-", "f-"])
        self.assertEqual(results["claim_links"][1]["kind"], "question")
        self.assertEqual(plan["plotting_plan"], [])

    async def test_astronomy_terms_are_preserved_only_in_search_fields(self):
        self.t.artifacts["experimentalLog"] = b"Compared sky subtraction methods."
        for host in (StagedOutlineHost, StagedOutline31Host):
            with self.subTest(host=host):
                self.host = host(self.t, "test")
                reply = research()
                if host is StagedOutline31Host:
                    del reply["overview"]
                reply.update(
                    query_a="2MASS photometric calibration",
                    query_b="21 cm neutral hydrogen surveys through 2026-10",
                    query_c="6dFGS catalog",
                )
                reply["first"].update(topic="H I 21 cm", query="21-cm line emission")
                reply["second"].update(topic="2dFGRS", query="4MOST spectra")
                self.t.generate.side_effect = [generation(body()), generation(reply)]
                _, outline = await self.execute()
                prompt = self.t.generate.await_args_list[-1].args[1]["messages"][0]["content"]
                self.assertIn("2MASS", prompt)
                self.assertIn("power spectrum", prompt)
                self.assertIn("2026-10", prompt)
                plan = outline["intro_related_work_plan"]
                self.assertEqual(
                    plan["introduction_strategy"]["search_directions"],
                    [reply[key] for key in ("query_a", "query_b", "query_c")],
                )
                for source, topic in zip(("first", "second"), plan["related_work_strategy"]["subsections"]):
                    self.assertEqual(topic["subsection_title"], reply[source]["topic"])
                    self.assertEqual(topic["limitation_search_queries"], [reply[source]["query"]])

    async def test_log_numbers_never_authorize_unlinked_claims_or_search_results(self):
        self.t.artifacts["experimentalLog"] = b"2 groups of 21 targets in 2026 and 11 controls."
        for host in (StagedOutlineHost, StagedOutline31Host):
            self.host = host(self.t, "test")
            reply = research()
            if host is StagedOutline31Host:
                del reply["overview"]
            for concept in (
                "2MASS sample of 21 stars", "2MASS 2. Sources", "2MASS through 2026-11",
                "21 cm emission appeared toward the target", "2MASS yielded a detection",
                "21 cm emission from 2 stars", "The target exhibits emission",
            ):
                with self.subTest(host=host, concept=concept):
                    self.t.generate.side_effect = [generation(body()), generation(dict(reply, query_a=concept))]
                    with self.assertRaises(ApplicationError):
                        await self.execute()
                    self.t.write_artifact_bytes.assert_not_awaited()
            reply["query_a"] = "2MASS source detection completeness"
            reply["query_b"] = "Direct detection of exoplanets"
            reply["query_c"] = "Observed scaling relations"
            self.t.generate.side_effect = [generation(body()), generation(reply)]
            _, outline = await self.execute()
            intro = outline["intro_related_work_plan"]["introduction_strategy"]
            self.assertEqual(intro["search_directions"], [reply[k] for k in ("query_a", "query_b", "query_c")])
            self.t.write_artifact_bytes.reset_mock()

    async def test_search_term_at_start_cannot_hide_a_number_or_assert_a_result(self):
        # Coincidental log values are not evidence for a detection or a survey result.
        self.t.artifacts["experimentalLog"] = b"Compared 2 methods on 21 records."
        for host in (StagedOutlineHost, StagedOutline31Host):
            self.host = host(self.t, "test")
            for text in (
                "2MASS 999. Photometric sample",
                "2MASS 999) sources",
                "2MASS\n999) sources",
                "2MASS.999 sample",
                "The target shows 21 cm emission",
                "21 cm emission observed toward the target",
                "This study detects 21 cm absorption",
                "Detection of 21 cm emission",
                "Our 2MASS results",
            ):
                with self.subTest(host=host, text=text):
                    reply = research()
                    if host is StagedOutline31Host:
                        del reply["overview"]
                    reply["query_a"] = text
                    self.t.generate.side_effect = [generation(body()), generation(reply)]
                    with self.assertRaises(ApplicationError) as caught:
                        await self.execute()
                    self.assertEqual(tuple(caught.exception.details), ("query_a", "unexpected_number"))
                    self.assertNotIn(text, str(caught.exception))
                    self.t.write_artifact_bytes.assert_not_awaited()

    async def test_search_terms_cannot_hide_numbers_or_escape_into_claims(self):
        self.t.artifacts["experimentalLog"] = b"Compared sky subtraction methods."
        for host in (StagedOutlineHost, StagedOutline31Host):
            self.host = host(self.t, "test")
            for path, text in (
                ("query_a", "2MASS sample 999"),
                ("query_b", "21 cm neutral hydrogen surveys through 2026-11"),
                ("first.query", "21 cm line with velocity -999 km/s"),
                ("second.query", "21 cm aperture"),
                ("second.topic", "999MASS survey"),
                ("first.topic", "We measured 21 cm"),
                ("second.topic", "We detected 21 cm emission"),
                ("query_c", "Our 2MASS results"),
                ("first.method", "2MASS calibration"),
                ("second.relevance", "A detection of 21 cm emission"),
                ("gap_question", "What limits 2MASS?"),
                ("sections.s2.subheading", "2MASS calibration"),
            ):
                with self.subTest(host=host, path=path):
                    first, second = body(), research()
                    if host is StagedOutline31Host:
                        del second["overview"]
                    fields = first if path.startswith("sections.") else second
                    *parents, field = path.split(".")
                    for name in parents:
                        fields = fields[name]
                    fields[field] = "Private " + text
                    self.t.generate.side_effect = [generation(first), generation(second)]
                    with self.assertRaises(ApplicationError) as caught:
                        await self.execute()
                    self.assertEqual(tuple(caught.exception.details), (path, "unexpected_number"))
                    self.assertNotIn("Private", str(caught.exception))
                    self.t.write_artifact_bytes.assert_not_awaited()

    async def test_literature_cutoff_is_preserved_only_as_a_whole_month(self):
        plan = research()
        plan["first"]["query"] += " through 2026-10."
        plan["overview"] += " (2026-10)"
        self.t.generate.side_effect = [generation(body()), generation(plan)]
        _, outline = await self.execute()
        self.assertIn("through 2026-10.", json.dumps(outline))
        for text in ("2026-11", "2026", "10", "2026-10-01", "2026-10.5", "2026-10 and 999"):
            plan["first"]["query"] = "Private data " + text
            self.t.generate.side_effect = [generation(body()), generation(plan)]
            with self.assertRaises(ApplicationError) as caught:
                await self.execute()
            self.assertEqual(tuple(caught.exception.details), ("first.query", "unexpected_number"))
            self.assertNotIn("Private", str(caught.exception))

    async def test_body_cutoff_and_unknown_keys_stay_private(self):
        for extra in (False, True):
            reply = body()
            if extra:
                reply["sections"]["s2"]["sensitive"] = "secret"
            else:
                reply["sections"]["s2"]["subheading"] = "Private data 2026-10"
            self.t.generate.side_effect = [generation(reply)]
            with self.assertRaises(ApplicationError) as caught:
                await self.execute()
            expected = (
                ("sections.s2", "schema_additionalProperties")
                if extra
                else ("sections.s2.subheading", "unexpected_number")
            )
            self.assertEqual(tuple(caught.exception.details), expected)
            self.t.write_artifact_bytes.assert_not_awaited()

    async def test_31_separates_literature_and_audits_punctuation(self):
        self.host = StagedOutline31Host(self.t, "test-31")
        first, second = body(), research()
        first["sections"]["s2"]["author_question"] = "How were errors estimated."
        del second["overview"]
        second["first"]["limitation_question"] = "What limits sensitivity? ?"
        self.t.generate.side_effect = [generation(first), generation(second)]
        bundle, plan = await self.execute()
        self.assertEqual(bundle["stagedVersion"], "3.1")
        self.assertEqual(
            bundle["questionRepairs"],
            [
                "outline-body-1.sections.s2.author_question",
                "outline-research-1.first.limitation_question",
            ],
        )
        self.assertEqual(self.t.generate.await_count, 2)
        a, b = [c.args[1] for c in self.t.generate.await_args_list]
        self.assertEqual(a["maxTokens"], b["maxTokens"])
        self.assertNotIn("overview", b["responseSchema"]["properties"])
        self.assertIn("residuals.pdf", a["messages"][1]["content"])
        self.assertNotIn("residuals.pdf", b["messages"][1]["content"])
        self.assertNotIn("placement", b["responseSchema"]["properties"])
        self.assertTrue(valid_outline(plan, bundle["evidence"]))
        self.assertIn("How were errors estimated?", json.dumps(plan))
        related = plan["intro_related_work_plan"]["related_work_strategy"]
        self.assertEqual(related["subsections"][0]["limitation_hypothesis"], "What limits sensitivity?")
        self.assertEqual(
            related["overview"],
            "Proposed literature search through 2026-10 covering Constant subtraction and Linear fit.",
        )
        self.assertEqual(first["sections"]["s2"]["author_question"], "How were errors estimated.")
        self.assertEqual(second["first"]["limitation_question"], "What limits sensitivity? ?")

    async def test_31_rejects_statements_numbers_filenames_and_overlong_text(self):
        self.host = StagedOutline31Host(self.t, "test-31")
        for text, rule in [
            ("The method is optimal.", "question_mark"),
            ("What is the method. We found planets.", "question_mark"),
            ("What is the result for 999 stars", "unexpected_number"),
            ("What about injected.pdf", "filename"),
            ("What " + "x" * 508, "too_long"),
            ("What " + "x" * 507, "too_long"),
        ]:
            first = body()
            first["sections"]["s2"]["author_question"] = text
            self.t.generate.side_effect = [generation(first)]
            with self.assertRaises(ApplicationError) as caught:
                await self.execute()
            self.assertEqual(caught.exception.details[1], rule)
            self.t.write_artifact_bytes.assert_not_awaited()

    async def test_31_research_schema_and_number_checks_are_still_enforced(self):
        self.host = StagedOutline31Host(self.t, "test-31")
        for changes, rule in [
            ({"overview": "private"}, "schema_additionalProperties"),
            ({"query_a": "sample 999 through 2026-10"}, "unexpected_number"),
            ({"query_a": "simulated spectra"}, "duplicate_query"),
            ({"gap_question": "An unsupported conclusion"}, "question_mark"),
        ]:
            second = research()
            del second["overview"]
            self.t.generate.side_effect = [generation(body()), generation({**second, **changes})]
            with self.assertRaises(ApplicationError) as caught:
                await self.execute()
            self.assertEqual(caught.exception.details[1], rule)
            self.t.write_artifact_bytes.assert_not_awaited()

    async def test_legacy_question_and_overview_contract_is_unchanged(self):
        first = body()
        first["sections"]["s2"]["author_question"] = "How were errors estimated"
        self.t.generate.side_effect = [generation(first)]
        with self.assertRaises(ApplicationError) as caught:
            await self.execute()
        self.assertEqual(caught.exception.details[1], "question_mark")
        second = research()
        del second["overview"]
        self.t.generate.side_effect = [generation(body()), generation(second)]
        with self.assertRaises(ApplicationError) as caught:
            await self.execute()
        self.assertEqual(tuple(caught.exception.details), ("overview", "schema_required"))

    async def test_signed_table_preserves_precision(self):
        self.t.artifacts["experimentalLog"] = (
            b"| Quantity | Method | Value | Unit |\n| --- | --- | --- | --- |\n| Velocity offset | Cross correlation | -2.40 | km/s |"
        )
        _, plan = await self.execute()
        self.assertIn("Velocity offset for Cross correlation = -2.40 km/s.", json.dumps(plan))

    async def test_unresolved_table_passages_are_flagged_in_plan_and_manifest(self):
        cases = [
            (
                "Quantity|Method|Value|Unit|Sample|Uncertainty",
                "Shift|Fixed|+7.30|m/s|Target|0.20",
                "measurement header at experimental_log.md line 1",
            ),
            (
                "Quantity|Method|Value|Unit",
                "Shift|Fixed|+7.30|m/s or km/s",
                "unit at experimental_log.md line 2",
            ),
        ]
        for host in (StagedOutlineHost, StagedOutline31Host):
            for header, row, expected in cases:
                with self.subTest(host=host, header=header):
                    self.host = host(self.t, "test")
                    self.t.artifacts["experimentalLog"] = f"{header}\n{row}".encode()
                    reply = research()
                    if host is StagedOutline31Host:
                        del reply["overview"]
                    self.t.generate.side_effect = [generation(body()), generation(reply)]
                    bundle, plan = await self.execute()
                    results = plan["section_plan"][1]["subsections"][0]
                    text = results["content_bullets"][0]
                    self.assertIn(f"Unresolved measurement. {row}", text)
                    self.assertNotIn(header, text)
                    self.assertTrue(valid_outline(plan, bundle["evidence"]))
                    self.assertFalse(any(key.startswith("m-") for key in bundle["evidence"]))
                    passage, figure = results["claim_links"][0]["evidence_ids"]
                    self.assertEqual(bundle["evidence"][passage]["line"], 2)
                    self.assertEqual(bundle["evidence"][figure]["figure"], "residuals.pdf")
                    (warning,) = [w for w in bundle["warnings"] if expected in w["message"]]
                    self.assertEqual(warning["where"], "outline: section 2, subsection 1, bullet 1")
                    self.assertNotIn(row, warning["message"])

    async def test_sample_and_uncertainty_follow_the_measurement(self):
        self.t.artifacts["experimentalLog"] = (
            b"| Quantity | Method | Value | Unit | Sample | Uncertainty | Convention | Status |\n"
            b"| Shift | Fixed | +7.30 | m/s | Target | 0.20 | standard error | provisional |"
        )
        bundle, plan = await self.execute()
        results = plan["section_plan"][1]["subsections"][0]
        self.assertEqual(
            results["content_bullets"][0],
            "Shift for Fixed = +7.30 m/s. Sample Target. Uncertainty 0.20 m/s "
            "(standard error). Status provisional. Discuss residuals.pdf.",
        )
        passage, measurement, figure = results["claim_links"][0]["evidence_ids"]
        self.assertEqual(bundle["evidence"][figure]["figure"], "residuals.pdf")
        row = bundle["evidence"][measurement]
        self.assertEqual(row["passageId"], passage)
        self.assertEqual(row["convention"], "standard error")

    async def test_revised_result_replaces_value_and_link(self):
        ids = []
        for value in ("9", "3"):
            self.t.artifacts["experimentalLog"] = (
                "| Quantity | Method | Value | Unit |\n| --- | --- | --- | --- |\n"
                f"| Flux error | Mean stacking | {value} | counts |"
            ).encode()
            self.t.generate.side_effect = [generation(body()), generation(research())]
            bundle, plan = await self.execute()
            (mid,) = [key for key in bundle["evidence"] if key.startswith("m-")]
            ids.append(mid)
            results = plan["section_plan"][1]["subsections"][0]
            self.assertIn(f"Mean stacking = {value} counts", results["content_bullets"][0])
            self.assertIn(mid, results["claim_links"][0]["evidence_ids"])
        self.assertNotEqual(*ids)
        self.assertNotIn(ids[0], json.dumps(plan))

    async def test_oversized_schema_stops_before_inference(self):
        self.t.artifacts["experimentalLog"] = b"A short line.\n" * 500
        with self.assertRaisesRegex(ApplicationError, "schema limits"):
            await self.execute()
        self.t.generate.assert_not_awaited()

    async def test_invalid_placement_stops_before_research(self):
        bad = body()
        del bad["placement"]["f1"]
        self.t.generate.side_effect = [generation(bad)]
        with self.assertRaises(ApplicationError):
            await self.execute()
        self.assertEqual(self.t.generate.await_count, 1)
        self.t.write_artifact_bytes.assert_not_awaited()

    async def test_bad_second_call_never_writes_candidate(self):
        for second in (
            generation(research(), "other"),
            generation({**research(), "query_b": "sky subtraction"}),
            generation({**research(), "gap_question": "Did we find 999 planets?"}),
            generation({**research(), "overview": "Discuss victory.pdf."}),
            ApplicationError("lost"),
        ):
            self.t.generate.side_effect = [generation(body()), second]
            with self.assertRaises(ApplicationError):
                await self.execute()
            self.t.write_artifact_bytes.assert_not_awaited()

    async def test_duplicate_sections_rejected_before_generation(self):
        self.t.artifacts["template"] = b"\\section{Data}\n\\section{Data}"
        with self.assertRaises(ApplicationError):
            await self.execute()
        self.t.generate.assert_not_awaited()
