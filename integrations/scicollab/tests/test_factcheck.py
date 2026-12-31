import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
from scicollab.worker_sdk import InMemoryMockTransport, RunExecutionEnvelope
from temporalio.exceptions import ApplicationError

from integrations.scicollab.artifacts import MAX_SNAPSHOT, MAX_TEXT, ManuscriptTransport
from integrations.scicollab.worker import Factcheck, FactcheckHost
from utils.factcheck import check, format_report

FIXTURE = Path(__file__).resolve().parents[3] / "design/examples/factcheck"


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.transport = t = InMemoryMockTransport()
        self.host = FactcheckHost(t, "test-revision")
        self.snapshot = {
            "schemaVersion": 1,
            "manuscriptId": "paper-01",
            "parentSnapshotId": "previous",
            "draft": "draft",
            "materials": {"idea": "idea", "experimentalLog": "log"},
        }
        t.artifacts = {
            "snapshot": json.dumps(self.snapshot).encode(),
            "draft": (FIXTURE / "draft.tex").read_bytes(),
            "idea": (FIXTURE / "idea.md").read_bytes(),
            "log": (FIXTURE / "experimental_log.md").read_bytes(),
        }
        self.inputs = list(t.artifacts)
        self.env = RunExecutionEnvelope(
            capability_id=Factcheck.meta.id,
            workspace_id="ws",
            run_id="run",
            inputs={"snapshotId": "snapshot"},
            context_refs={"artifactIds": self.inputs},
        )
        t.read_artifact_bytes = AsyncMock(wraps=t.read_artifact_bytes)
        t.write_artifact_bytes = AsyncMock(wraps=t.write_artifact_bytes)

    async def execute(self):
        cap, ctx = self.host.context_for(self.env)
        return (await cap.execute(ctx)).model_dump(by_alias=True)

    async def rejected(self):
        with self.assertRaises(ApplicationError) as caught:
            await self.execute()
        self.assertTrue(caught.exception.non_retryable)
        self.transport.write_artifact_bytes.assert_not_awaited()
        return str(caught.exception)

    async def test_fixture_and_lineage(self):
        (manifest,) = self.host.export_manifests()
        self.assertEqual(manifest.input_schema["required"], ["snapshotId"])
        self.assertIn("bundleArtifactId", manifest.output_schema["required"])
        t = self.transport
        result = await self.execute()
        calls = [call.kwargs for call in t.write_artifact_bytes.await_args_list]
        self.assertEqual(
            [c["name"] for c in calls], ["factcheck.json", "factcheck.md", "manifest.json"]
        )
        bundle = json.loads(t.artifacts[result["bundleArtifactId"]])
        self.assertEqual(bundle["snapshotId"], "snapshot")
        self.assertEqual(bundle["implementationRevision"], "test-revision")
        self.assertEqual(result["counts"], {"findings": 1, "leftovers": 1})
        self.assertEqual(set(result), {"bundleArtifactId", "counts"})
        reports = bundle["reports"]
        self.assertEqual(calls[0]["derived_from"], self.inputs)
        self.assertEqual(calls[1]["derived_from"], self.inputs)
        self.assertEqual(calls[2]["derived_from"], ["snapshot", reports["json"], reports["markdown"]])
        expected = json.loads((FIXTURE / "expected-v2.json").read_bytes())
        self.assertEqual(json.loads(t.artifacts[reports["json"]]), expected)
        self.assertEqual(
            t.artifacts[reports["markdown"]].decode(),
            format_report(
                expected["findings"],
                "draft.tex",
                {"idea.md": "", "experimental_log.md": ""},
                expected["leftovers"],
            ),
        )

    async def test_paired_physical_quantities_match_local_results(self):
        t = self.transport
        for log, draft, reason in json.loads((FIXTURE / "quantities.json").read_text()):
            with self.subTest(log=log, draft=draft):
                cited = draft + r" \citep{Atlas}."
                t.artifacts["log"] = log.encode()
                t.artifacts["draft"] = cited.encode()
                result = await self.execute()
                manifest = json.loads(t.artifacts[result["bundleArtifactId"]])
                data = json.loads(t.artifacts[manifest["reports"]["json"]])
                self.assertEqual(data["schemaVersion"], 2)
                self.assertEqual(data["findings"], check(cited, {"log": log}, detailed=True))
                self.assertEqual(len(data["findings"]), int(bool(reason)))
                if reason:
                    row = data["findings"][0]
                    self.assertTrue(row["issue"].startswith(reason))
                    self.assertNotIn("citecheck", row["issue"])
                    self.assertIn("citecheck", row["review"])

    async def test_numerical_reasons_match_local_checker_and_keep_citation_advice_separate(self):
        t = self.transport
        log = "The velocity was +7.3 m/s."
        t.artifacts["log"] = log.encode()
        for value, reason in (
            ("-9.5 m/s", "Value absent from supplied materials"),
            ("-7.3 m/s", "Sign differs from supplied materials"),
            ("7.3 km/s", "Unit differs from m/s"),
            ("7.3 m/s", None),
        ):
            with self.subTest(value=value):
                draft = "\\begin{document}\n" + rf"Velocity {value} \citep{{Atlas}}." + "\n\\end{document}"
                t.artifacts["draft"] = draft.encode()
                result = await self.execute()
                bundle = json.loads(t.artifacts[result["bundleArtifactId"]])
                self.assertEqual(bundle["schemaVersion"], 1)
                self.assertEqual(bundle["counts"], {"findings": int(bool(reason)), "leftovers": 0})
                data = json.loads(t.artifacts[bundle["reports"]["json"]])
                report = t.artifacts[bundle["reports"]["markdown"]].decode()
                self.assertEqual(data["schemaVersion"], 2)
                self.assertEqual(data["findings"], check(draft, {"log": log}, detailed=True))
                if reason:
                    (row,) = data["findings"]
                    self.assertEqual(row["issue"], reason)
                    self.assertEqual(row["line"], 2)
                    self.assertEqual(row["number"], value.split()[0])
                    self.assertIn("Velocity", row["context"])
                    self.assertIn("run citecheck", row["review"])
                    self.assertIn(row["review"], report)
                    self.assertIn("1 number to review", report)
                    self.assertIn(f"| 2 | {row['number']} |", report)
                else:
                    self.assertEqual(data["findings"], [])
                    self.assertIn("0 numbers to review", report)

    async def test_invalid_operation_is_sanitized(self):
        for bad in ["../path", "", "a" * 129, "secret?token", 1]:
            self.env.inputs = {"snapshotId": bad}
            self.assertNotIn("secret", await self.rejected())
        self.transport.read_artifact_bytes.assert_not_awaited()

    async def test_unrelated_grants_are_ignored(self):
        self.env.context_refs["artifactIds"] = [*self.inputs, "previous", "extra"]
        await self.execute()
        reads = self.transport.read_artifact_bytes.await_args_list
        self.assertEqual([call.args[1] for call in reads], self.inputs)

    async def test_blob_stream_enforces_size_and_keeps_run_token_on_api(self):
        async def respond(request):
            if request.url.host == "api.test":
                self.assertEqual(request.headers["Authorization"], "Bearer test-run")
                return httpx.Response(
                    200,
                    json={"data": {"sizeBytes": 3, "downloadPresignedUrl": "https://blob.test/file"}},
                )
            self.assertNotIn("Authorization", request.headers)
            return httpx.Response(200, stream=httpx.ByteStream(b"longer"))

        transport = ManuscriptTransport("https://api.test")
        await transport.aclose()
        self.env.run_jwt = "test-run"
        async with httpx.AsyncClient(
            base_url=transport.base_url, transport=httpx.MockTransport(respond)
        ) as client:
            transport._http = client
            with self.assertRaises(ApplicationError) as caught:
                await transport.read_artifact_bytes(self.env, "draft")
            self.assertTrue(caught.exception.non_retryable)

    async def test_grants_checked_before_any_manuscript_read(self):
        read = self.transport.read_artifact_bytes
        self.env.context_refs = {}
        await self.rejected()
        read.assert_not_awaited()
        for omitted in self.inputs[1:]:
            self.env.context_refs = {"artifactIds": [x for x in self.inputs if x != omitted]}
            await self.rejected()
            read.assert_awaited_once_with(self.env, "snapshot")
            read.reset_mock()

    async def test_invalid_snapshots(self):
        snapshot = self.transport.artifacts["snapshot"]
        for bad in [
            b"{",
            b"\xff",
            b" " * (MAX_SNAPSHOT + 1),
            snapshot.replace(b'"idea":', b'"idea": "other", "idea":'),
            snapshot.replace(b'"parentSnapshotId": "previous", ', b""),
            *[
                json.dumps({**self.snapshot, **change}).encode()
                for change in [
                    {"schemaVersion": True},
                    {"schemaVersion": 2},
                    {"draft": "snapshot"},
                    {"materials": {"idea": "idea"}},
                    {"private": "secret"},
                    {"draft": "../draft"},
                ]
            ],
        ]:
            self.transport.artifacts["snapshot"] = bad
            self.assertNotIn("secret", await self.rejected())

    async def test_input_limits_and_decoding(self):
        files = self.transport.artifacts
        for bad in [b"\xff", b"a\x00b", b" " * (MAX_TEXT + 1)]:
            files["draft"] = bad
            await self.rejected()
        files["draft"] = files["idea"] = b" " * MAX_TEXT
        await self.rejected()

    async def test_transport_failure_hides_url(self):
        self.transport.read_artifact_bytes.side_effect = httpx.ReadError("secret-url")
        with self.assertRaises(ApplicationError) as caught:
            await self.execute()
        self.assertFalse(caught.exception.non_retryable)
        self.assertNotIn("secret-url", str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)
