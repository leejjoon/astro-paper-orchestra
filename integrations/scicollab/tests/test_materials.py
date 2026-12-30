import json
import unittest
from unittest.mock import AsyncMock

from scicollab.worker_sdk import InMemoryMockTransport, RunExecutionEnvelope
from temporalio.exceptions import ApplicationError

from integrations.scicollab.worker import MaterialsHost, MaterialsReview


class MaterialsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.transport = t = InMemoryMockTransport()
        self.host = MaterialsHost(t, "test-revision")
        t.artifacts = {
            "idea": b"Compare sky subtraction methods.",
            "experimentalLog": b"TODO\n12 synthetic spectra.",
            "figuresInfo": b'[{"source":"user","name":"sky.jpg","verification":"private"},'
            b'{"source":"plotting_agent","name":"private.png"}]',
            "mustCite": b"paper | body | required",
            "mustCiteBib": b"@article{astro,\n title={Example}}",
        }
        self.ids = ["snapshot", *t.artifacts]
        self.snapshot = {
            "schemaVersion": 2,
            "manuscriptId": "paper",
            "parentSnapshotId": "previous",
            "materials": {k: k for k in [*t.artifacts, "template", "guidelines"]},
            "draft": "draft",
            "outline": "prior",
        }
        t.artifacts["snapshot"] = json.dumps(self.snapshot).encode()
        self.env = RunExecutionEnvelope(
            capability_id=MaterialsReview.meta.id,
            workspace_id="ws",
            run_id="run",
            inputs={"snapshotId": "snapshot"},
            context_refs={"artifactIds": self.ids},
        )
        t.generate = AsyncMock()
        t.read_artifact_bytes = AsyncMock(wraps=t.read_artifact_bytes)
        t.write_artifact_bytes = AsyncMock(wraps=t.write_artifact_bytes)

    async def execute(self):
        cap, ctx = self.host.context_for(self.env)
        return (await cap.execute(ctx)).model_dump(by_alias=True)

    async def test_reports_use_only_granted_sources(self):
        t = self.transport
        summary = await self.execute()
        self.assertEqual(set(summary), {"bundleArtifactId", "questionCount"})
        self.assertEqual([c.args[1] for c in t.read_artifact_bytes.await_args_list], self.ids)
        bundle = json.loads(t.artifacts[summary["bundleArtifactId"]])
        self.assertEqual(bundle["inputArtifactIds"], self.ids)
        self.assertEqual(bundle["implementationRevision"], "test-revision")
        data, markdown = bundle["reports"]["json"], bundle["reports"]["markdown"]
        report = json.loads(t.artifacts[data])
        self.assertEqual(report["passages"][-1]["line"], 2)
        self.assertEqual(report["passages"][-1]["numbers"], ["12"])
        self.assertEqual([r["key"] for r in report["requiredReferences"]], ["paper", "astro"])
        self.assertEqual(summary["questionCount"], len(report["questions"]))
        self.assertEqual(bundle["questionCount"], summary["questionCount"])
        self.assertIn(b"sky.jpg", t.artifacts[markdown])
        self.assertNotIn(b"private", t.artifacts[data] + t.artifacts[markdown])
        writes = [c.kwargs for c in t.write_artifact_bytes.await_args_list]
        self.assertEqual(
            [c["name"] for c in writes], ["materials.json", "materials.md", "manifest.json"]
        )
        self.assertEqual(
            [c["derived_from"] for c in writes], [self.ids, self.ids, ["snapshot", data, markdown]]
        )
        t.generate.assert_not_awaited()

    async def test_all_material_grants_checked_before_source_access(self):
        for omitted in self.ids:
            self.env.context_refs = {"artifactIds": [k for k in self.ids if k != omitted]}
            self.transport.read_artifact_bytes.reset_mock()
            with self.assertRaises(ApplicationError) as err:
                await self.execute()
            self.assertTrue(err.exception.non_retryable)
            self.assertEqual(self.transport.read_artifact_bytes.await_count, int(omitted != "snapshot"))
        self.transport.write_artifact_bytes.assert_not_awaited()
        self.transport.generate.assert_not_awaited()

    async def test_invalid_index_and_oversized_reference_publish_nothing(self):
        t = self.transport
        for key, bad in (
            ("mustCite", b"x" * 65537),
            ("figuresInfo", b'[{"source":"user","name":"../private.jpg"}]'),
        ):
            old = t.artifacts[key]
            t.artifacts[key] = bad
            with self.assertRaises(ApplicationError) as err:
                await self.execute()
            self.assertTrue(err.exception.non_retryable)
            self.assertNotIn("private", str(err.exception))
            t.artifacts[key] = old
        t.write_artifact_bytes.assert_not_awaited()
        t.generate.assert_not_awaited()
