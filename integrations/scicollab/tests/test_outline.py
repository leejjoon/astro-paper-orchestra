import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from jsonschema import Draft202012Validator
from scicollab.worker_sdk import (
    GenerationResult,
    InMemoryMockTransport,
    RunExecutionEnvelope,
    SciCollabSdkError,
)
from temporalio.exceptions import ApplicationError

from integrations.scicollab.outline_schema import (
    generation_schema,
    outline_issue,
    valid_outline,
)
from integrations.scicollab.worker import Outline, OutlineHost

FIXTURE = Path(__file__).resolve().parents[3] / "design/examples/outline"
FILES = {
    "idea": "idea.md",
    "experimentalLog": "experimental_log.md",
    "template": "template.tex",
    "guidelines": "guidelines.md",
    "figuresInfo": "figures_info.json",
}


def example_reply():
    plan = json.loads((FIXTURE / "outline.json").read_text())
    for section in plan["section_plan"]:
        for sub in section["subsections"]:
            sub["content_bullets"] = [
                {
                    "text": text,
                    "kind": link["kind"],
                    "primary_evidence_id": link["evidence_ids"][0],
                    "additional_evidence_ids": link["evidence_ids"][1:],
                }
                for text, link in zip(sub["content_bullets"], sub.pop("claim_links"), strict=True)
            ]
    return plan


class OutlineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.transport = t = InMemoryMockTransport()
        self.host = OutlineHost(t, "test-revision")
        self.base = {
            "schemaVersion": 2,
            "manuscriptId": "paper",
            "parentSnapshotId": "previous",
            "materials": {k: k for k in FILES},
            "draft": "draft",
            "outline": "prior",
        }
        t.artifacts = {k: (FIXTURE / name).read_bytes() for k, name in FILES.items()}
        t.artifacts["base"] = json.dumps(self.base).encode()
        self.ids = ["base", *FILES]
        self.env = RunExecutionEnvelope(
            capability_id=Outline.meta.id,
            workspace_id="ws",
            run_id="run",
            inputs={"snapshotId": "base", "researchCutoff": "2026-10"},
            context_refs={"artifactIds": [*self.ids, "previous", "draft", "prior", "unrelated"]},
        )
        self.result = GenerationResult(
            json=example_reply(),
            provider="test",
            model="test-1",
            inputTokens=8,
            outputTokens=20,
            costUsd=0.01,
        )
        t.generate = AsyncMock(return_value=self.result)
        t.read_artifact_bytes = AsyncMock(wraps=t.read_artifact_bytes)
        t.write_artifact_bytes = AsyncMock(wraps=t.write_artifact_bytes)

    async def execute(self):
        cap, ctx = self.host.context_for(self.env)
        return (await cap.execute(ctx)).model_dump(by_alias=True)

    def test_gateway_schema_selects_only_supplied_ids_and_fits_large_indexes(self):
        reply = example_reply()
        ids = {
            key: {}
            for section in reply["section_plan"]
            for sub in section["subsections"]
            for b in sub["content_bullets"]
            for key in [b["primary_evidence_id"], *b["additional_evidence_ids"]]
        }
        validator = Draft202012Validator(generation_schema(ids))
        self.assertTrue(validator.is_valid(reply))
        bullet = reply["section_plan"][0]["subsections"][0]["content_bullets"][0]
        bullet["primary_evidence_id"] = "unknown"
        self.assertFalse(validator.is_valid(reply))
        bullet["primary_evidence_id"] = next(iter(ids))
        bullet["additional_evidence_ids"] = ["unknown"]
        self.assertFalse(validator.is_valid(reply))
        large = {f"p-{i:012x}": {} for i in range(1000)}
        self.assertEqual(generation_schema(large), generation_schema({}))
        self.assertLessEqual(len(json.dumps(generation_schema(large))), 16384)

    async def test_validation_issue_never_exposes_reply_values(self):
        plan = json.loads((FIXTURE / "outline.json").read_text())
        self.assertEqual(
            outline_issue({**plan, "secret": "text"}), ("root", "schema_additionalProperties")
        )
        link = plan["section_plan"][0]["subsections"][0]["claim_links"][0]
        link["evidence_ids"] = ["secret"]
        self.assertEqual(outline_issue(plan, {}), ("claim_links.evidence_ids", "unknown_evidence"))
        bullet = self.result.structured["section_plan"][0]["subsections"][0]["content_bullets"][0]
        bullet["additional_evidence_ids"] = [bullet["primary_evidence_id"]]
        with self.assertRaises(ApplicationError) as caught:
            await self.execute()
        self.assertEqual(
            tuple(caught.exception.details),
            ("section_plan.0.subsections.0.claim_links.0.evidence_ids", "invalid_ids"),
        )
        self.transport.write_artifact_bytes.assert_not_awaited()

    async def test_candidate_preserves_base_and_only_consumes_declared_materials(self):
        t = self.transport
        result = await self.execute()
        self.assertEqual(set(result), {"bundleArtifactId", "candidateId"})
        self.assertEqual([c.args[1] for c in t.read_artifact_bytes.await_args_list], self.ids)
        t.generate.assert_awaited_once()
        _, payload = t.generate.await_args.args
        self.assertEqual(payload["callId"], "outline-1")
        self.assertIsNone(payload["model"])
        self.assertEqual(payload["maxTokens"], 8192)
        system, user = payload["messages"]
        self.assertIn("2026-10", system["content"])
        self.assertNotIn("Example Output:", system["content"])
        self.assertIn("primary_evidence_id", system["content"])
        self.assertNotIn("claim_links", system["content"])
        self.assertIn("Strict Knowledge Isolation", system["content"])
        self.assertIn("residuals.pdf", user["content"])
        for role in list(FILES)[:-1]:
            self.assertIn(t.artifacts[role].decode(), user["content"])
        self.assertEqual(json.loads(t.artifacts["base"]), self.base)
        bid, cid = result["bundleArtifactId"], result["candidateId"]
        bundle = json.loads(t.artifacts[bid])
        self.assertEqual(payload["responseSchema"], generation_schema(bundle["evidence"]))
        oid = bundle["outlineId"]
        self.assertEqual(
            json.loads(t.artifacts[oid]), json.loads((FIXTURE / "outline.json").read_text())
        )
        self.assertEqual(self.result.structured, example_reply())
        self.assertEqual(
            json.loads(t.artifacts[cid]), {**self.base, "parentSnapshotId": "base", "outline": oid}
        )
        self.assertEqual(bundle["warnings"], [])
        self.assertEqual(
            bundle["usage"],
            {
                "provider": "test",
                "model": "test-1",
                "inputTokens": 8,
                "outputTokens": 20,
                "costUsd": 0.01,
            },
        )
        self.assertEqual(bundle["inputArtifactIds"], self.ids)
        self.assertEqual(bundle["candidateId"], cid)
        self.assertEqual(bundle["implementationRevision"], "test-revision")
        calls = [c.kwargs for c in t.write_artifact_bytes.await_args_list]
        self.assertEqual([c["name"] for c in calls], ["outline.json", "candidate.json", "manifest.json"])
        self.assertEqual(
            [c["derived_from"] for c in calls], [self.ids, ["base", oid], ["base", oid, cid]]
        )

    async def test_figure_projection_and_review_warnings(self):
        t = self.transport
        t.artifacts["figuresInfo"] = json.dumps(
            [
                {
                    "source": "user",
                    "name": "other.jpg",
                    "caption": "Sky.",
                    "verification": "secret note",
                },
                {"source": "plotting_agent", "name": "secret.png"},
            ]
        ).encode()
        self.remove_figure_link()
        result = await self.execute()
        self.assertNotIn("secret", str(t.generate.await_args.args[1]))
        warnings = json.loads(t.artifacts[result["bundleArtifactId"]])["warnings"]
        self.assertIn("other.jpg", warnings[0]["message"])
        self.assertNotIn("other.jpg", str(result))

    async def test_missing_template_section_is_flagged_for_review(self):
        t = self.transport
        t.artifacts["template"] += b"\n% \\section{Ignored}\n\\section{Related Work}\n"
        self.result.structured["section_plan"].pop(0)
        self.result.structured["section_plan"][0]["section_title"] = "2. Results"
        result = await self.execute()
        (warning,) = json.loads(t.artifacts[result["bundleArtifactId"]])["warnings"]
        self.assertEqual(warning["message"], "Check missing or renamed template sections: Methods")
        self.assertIn("2 body sections", t.generate.await_args.args[1]["messages"][0]["content"])

    def remove_figure_link(self):
        results = self.result.structured["section_plan"][1]["subsections"][0]
        ids = results["content_bullets"][0]["additional_evidence_ids"]
        ids[:] = [key for key in ids if not key.startswith("f-")]

    async def test_optional_figures_and_deterministic_request(self):
        self.remove_figure_link()
        del self.base["materials"]["figuresInfo"]
        self.transport.artifacts["base"] = json.dumps(self.base).encode()
        await self.execute()
        await self.execute()
        first, second = self.transport.generate.await_args_list
        self.assertEqual(first, second)
        self.assertNotIn("existing_figures", str(first.args[1]))

    async def test_grants_checked_before_reading_files(self):
        for omitted in self.ids:
            self.env.context_refs = {"artifactIds": [k for k in self.ids if k != omitted]}
            read = self.transport.read_artifact_bytes
            read.reset_mock()
            await self.rejected()
            self.assertEqual(read.await_count, int(omitted != "base"))

    async def rejected(self):
        with self.assertRaises(ApplicationError) as err:
            await self.execute()
        self.assertTrue(err.exception.non_retryable)
        self.assertNotIn("secret", str(err.exception))
        self.transport.generate.assert_not_awaited()
        self.transport.write_artifact_bytes.assert_not_awaited()

    async def test_invalid_input_rejected_before_inference(self):
        for change in [{"researchCutoff": "2026-13"}, {"model": "secret"}, {"snapshotId": "../secret"}]:
            self.env.inputs = {"snapshotId": "base", "researchCutoff": "2026-10", **change}
            await self.rejected()
        self.env.inputs = {"snapshotId": "base", "researchCutoff": "2026-10"}
        t = self.transport
        for key, bad in [
            ("base", b'{"schemaVersion":2,"schemaVersion":2}'),
            ("base", json.dumps({**self.base, "parentSnapshotId": "base"}).encode()),
            ("figuresInfo", b'[{"source":"user","name":"../secret.pdf"}]'),
            ("idea", b" "),
            ("idea", b"\xff"),
            ("idea", b"x" * 65536),
            ("template", b"x" * 65537),
            ("guidelines", b"\x00"),
        ]:
            original = t.artifacts[key]
            t.artifacts[key] = bad
            await self.rejected()
            t.artifacts[key] = original

    async def test_reject_partial_or_unsafe_plans_without_publishing(self):
        plan = json.loads((FIXTURE / "outline.json").read_text())
        plot = {
            "figure_id": "fig_sky",
            "title": "Sky",
            "plot_type": "plot",
            "data_source": "both",
            "objective": "Compare",
            "aspect_ratio": "4:3",
        }
        self.assertTrue(valid_outline({**plan, "plotting_plan": [plot]}))
        plan = example_reply()
        for value in [
            None,
            {"sections": ["secret"]},
            {**plan, "section_plan": []},
            {**plan, "plotting_plan": [plot, plot]},
            {**plan, "plotting_plan": [{**plot, "figure_id": "../secret"}]},
        ]:
            self.result.structured = value
            with self.assertRaises(ApplicationError) as err:
                await self.execute()
            self.assertTrue(err.exception.non_retryable)
            self.assertNotIn("secret", str(err.exception))
        self.transport.write_artifact_bytes.assert_not_awaited()

    async def test_gateway_failure_has_no_local_retry_or_fallback(self):
        self.transport.generate.side_effect = SciCollabSdkError("MODEL_UNKNOWN", "Unresolved")
        with self.assertRaises(SciCollabSdkError):
            await self.execute()
        self.transport.generate.assert_awaited_once()
        self.transport.write_artifact_bytes.assert_not_awaited()

    async def test_journal_prompt_and_private_references(self):
        t = self.transport
        self.base["materials"].update(mustCite="private", mustCiteBib="private_bib")
        t.artifacts["base"] = json.dumps(self.base).encode()
        t.artifacts["template"] = b"\\documentclass{aastex701}\n" + t.artifacts["template"]
        bullets = self.result.structured["section_plan"][0]["subsections"][0]["content_bullets"]
        bullets.append({**bullets[0], "text": "First detection in 37 fields. See Equation 7."})
        result = await self.execute()
        payload = t.generate.await_args.args[1]
        self.assertIn("telescope", payload["messages"][0]["content"])
        self.assertNotIn("private", str(payload))
        bundle = json.loads(t.artifacts[result["bundleArtifactId"]])
        self.assertEqual(bundle["inputArtifactIds"], self.ids)
        self.assertEqual(
            json.loads(t.artifacts[result["candidateId"]])["materials"], self.base["materials"]
        )
        for term in ("37", "equation 7", "novelty"):
            self.assertIn(term, str(bundle["warnings"]))
        self.assertNotIn("warnings", result)

    async def test_missing_unknown_and_stale_links_reject_before_publication(self):
        t = self.transport
        sub = self.result.structured["section_plan"][1]["subsections"][0]
        original = sub["content_bullets"]
        for bullets in (
            [],
            ["secret"],
            [{"text": "secret", "kind": "source"}],
            [{**original[0], "primary_evidence_id": "none", "additional_evidence_ids": []}],
            [
                {
                    **original[0],
                    "kind": "derived",
                    "primary_evidence_id": "none",
                    "additional_evidence_ids": [],
                }
            ],
            [{**original[0], "kind": "question", "primary_evidence_id": "none"}],
            [{**original[0], "kind": "question"}],
            [{**original[0], "primary_evidence_id": "secret"}],
            [{**original[0], "additional_evidence_ids": ["secret"]}],
        ):
            sub["content_bullets"] = bullets
            with self.assertRaises(ApplicationError) as err:
                await self.execute()
            self.assertTrue(err.exception.non_retryable)
            self.assertNotIn("secret", str(err.exception.details))
        sub["content_bullets"] = original
        t.artifacts["experimentalLog"] = t.artifacts["experimentalLog"].replace(b"4 counts", b"6 counts")
        with self.assertRaises(ApplicationError):
            await self.execute()
        t.write_artifact_bytes.assert_not_awaited()

    async def test_swapped_measurements_are_visible_only_in_manifest(self):
        t = self.transport
        sub = self.result.structured["section_plan"][1]["subsections"][0]
        sub["content_bullets"][0]["text"] = (
            "Use residuals.pdf for 12 spectra. Constant subtraction: 2 counts. Linear fit: 4 counts."
        )
        summary = await self.execute()
        bundle = json.loads(t.artifacts[summary["bundleArtifactId"]])
        index = bundle["evidence"]
        self.assertEqual(len(bundle["warnings"]), 2)
        bullet = sub["content_bullets"][0]
        for key in [bullet["primary_evidence_id"], *bullet["additional_evidence_ids"]]:
            self.assertIn(key, index)
            self.assertIn(key, t.generate.await_args.args[1]["messages"][1]["content"])
            self.assertNotIn(key, str(summary))
            if key.startswith("m-"):
                self.assertEqual(index[key]["line"], 1)
                self.assertIn(key, str(bundle["warnings"]))
                self.assertIn(index[key]["method"], str(bundle["warnings"]))

    async def test_unanswered_question_is_a_review_item(self):
        sub = self.result.structured["section_plan"][0]["subsections"][0]
        sub["content_bullets"].append(
            {
                "text": "What is the wavelength range?",
                "kind": "question",
                "primary_evidence_id": "none",
                "additional_evidence_ids": [],
            }
        )
        summary = await self.execute()
        bundle = json.loads(self.transport.artifacts[summary["bundleArtifactId"]])
        self.assertIn("Open question", str(bundle["warnings"]))
        plan = json.loads(self.transport.artifacts[bundle["outlineId"]])
        block = plan["section_plan"][0]["subsections"][0]
        self.assertEqual(block["content_bullets"][-1], "What is the wavelength range?")
        self.assertEqual(block["claim_links"][-1], {"kind": "question", "evidence_ids": []})

    async def test_derived_bullet_preserves_primary_and_additional_ids_in_order(self):
        bullet = self.result.structured["section_plan"][1]["subsections"][0]["content_bullets"][0]
        bullet["kind"] = "derived"
        bullet["text"] = "The difference is 4 counts minus 2 counts, or 2 counts."
        summary = await self.execute()
        files = self.transport.artifacts
        bundle = json.loads(files[summary["bundleArtifactId"]])
        plan = json.loads(files[bundle["outlineId"]])
        block = plan["section_plan"][1]["subsections"][0]
        self.assertEqual(block["content_bullets"][0], bullet["text"])
        self.assertEqual(
            block["claim_links"][0],
            {
                "kind": "derived",
                "evidence_ids": [bullet["primary_evidence_id"], *bullet["additional_evidence_ids"]],
            },
        )

    async def test_legacy_reply_with_parallel_arrays_is_rejected_before_writes(self):
        plan = json.loads((FIXTURE / "outline.json").read_text())
        sub = plan["section_plan"][1]["subsections"][0]
        original = sub["claim_links"]
        self.result.structured = plan
        for links in (original[:1], []):
            sub["claim_links"] = links
            self.assertFalse(valid_outline(plan))
            with self.assertRaises(ApplicationError) as caught:
                await self.execute()
            self.assertTrue(caught.exception.non_retryable)
        self.transport.write_artifact_bytes.assert_not_awaited()
