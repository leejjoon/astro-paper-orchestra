"""Opt-in test with the host's isolated K3s fixtures. See the worker README."""

import asyncio
import hashlib
import json
import logging
import os
from collections import Counter
from contextlib import aclosing, asynccontextmanager
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from scicollab.auth import USER, sign
from scicollab.temporal_worker import build_worker
from temporalio.exceptions import ApplicationError

from integrations.scicollab.artifacts import MAX_TEXT, ManuscriptTransport
from integrations.scicollab.outline_schema import valid_outline
from integrations.scicollab.tests.test_outline import example_reply
from integrations.scicollab.worker import (
    Factcheck,
    FactcheckHost,
    MaterialsHost,
    MaterialsReview,
    Outline,
    OutlineHost,
    StagedOutline31Host,
    StagedOutlineHost,
)
from utils.factcheck import format_report

FIXTURE = Path(__file__).resolve().parents[3] / "design/examples/factcheck"


async def upload(user, blobs, path, name, content):
    headers = {"Idempotency-Key": uuid4().hex}
    intent = await user.post(
        path + "/artifacts/upload-intent",
        headers=headers,
        json={
            "name": name,
            "mimeType": "application/json" if name.endswith(".json") else "text/plain",
            "sizeBytes": len(content),
        },
    )
    data = intent.raise_for_status().json()["data"]
    aid = data["artifactId"]
    put = await blobs.put(data["uploadPresignedUrl"], content=content, headers=data["requiredHeaders"])
    assert put.is_success
    finalized = await user.post(
        f"/api/v1/artifacts/{aid}/finalize",
        headers=headers,
        json={"sha256": hashlib.sha256(content).hexdigest()},
    )
    finalized.raise_for_status()
    return aid


async def wait_run(user, rid, timeout=75):
    async with asyncio.timeout(timeout):
        while True:
            run = (await user.get(f"/api/v1/runs/{rid}")).raise_for_status().json()["data"]
            if run["status"] in {"SUCCEEDED", "FAILED", "CANCELLED"}:
                return run
            await asyncio.sleep(0.2)


async def download_artifact(user, blobs, rid, aid):
    response = await user.get(f"/api/v1/artifacts/{aid}")
    meta = response.raise_for_status().json()["data"]
    assert meta["producerRunId"] == rid
    blob = await blobs.get(meta["downloadPresignedUrl"])
    assert blob.is_success and hashlib.sha256(blob.content).hexdigest() == meta["sha256"]
    return blob.content, meta["derivedFromArtifactIds"]


async def verify(user, blobs, rid, inputs, expected):
    async def download(aid):
        return await download_artifact(user, blobs, rid, aid)

    run = await wait_run(user, rid)
    assert run["status"] == "SUCCEEDED"
    (bid,) = run["outputArtifacts"]
    counts = {name: len(expected[name]) for name in ("findings", "leftovers")}
    assert run["resultSummary"] == {"bundleArtifactId": bid, "counts": counts}
    content, parents = await download(bid)
    bundle = json.loads(content)
    assert bundle["implementationRevision"] == os.environ["PAPER_ORCHESTRA_REVISION"]
    reports = bundle["reports"]
    assert parents == [inputs[0], reports["json"], reports["markdown"]]
    assert bundle["snapshotId"] == inputs[0] and bundle["counts"] == counts
    data, json_parents = await download(reports["json"])
    markdown, md_parents = await download(reports["markdown"])
    assert json_parents == md_parents == inputs
    assert json.loads(data) == expected
    assert (
        markdown
        == format_report(
            expected["findings"],
            "draft.tex",
            {"idea.md": "", "experimental_log.md": ""},
            expected["leftovers"],
        ).encode()
    )
    print("Verified", rid, bid, reports, counts)
    return reports


@pytest.fixture
def worker_identity(tmp_path, monkeypatch):
    """Exercise the SDK's own service authentication with an ephemeral identity."""
    workers = tmp_path / "workers"
    workers.mkdir()
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    (workers / "paper.pem").write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    private = tmp_path / "worker-private.pem"
    private.touch(mode=0o600, exist_ok=False)
    try:
        private.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        monkeypatch.setenv("SCICOLLAB_WORKER_ID", "paper")
        monkeypatch.setenv("SCICOLLAB_WORKER_KEY_FILE", str(private))
        yield workers
    finally:
        private.unlink()


@pytest.mark.skipif(os.getenv("SCICOLLAB_TEST_K3S") != "1", reason="requires local K3s fixtures")
@pytest.mark.asyncio
async def test_connected_factcheck(
    identities, workspace, tmp_path, caplog, admin, keys, worker_identity
):
    from test_k3s_single_task import connected_api

    caplog.set_level(logging.WARNING, logger="httpx")
    auth, token, viewer, _ = identities
    auth = replace(auth, workers_dir=worker_identity)
    other = workspace + "_other"
    auth.policy.grants = {
        "alice": {workspace: "EDITOR", other: "EDITOR"},
        "bob": {workspace: "VIEWER"},
        "owner": {workspace: "OWNER"},
    }
    owner = {"Authorization": "Bearer " + sign(keys[0], USER, auth.policy.issuer, "owner")}
    headers = {"X-Workspace-ID": workspace, "Authorization": "Bearer " + token}
    path = f"/api/v1/workspaces/{workspace}"
    approval = "/api/v1/admin/capabilities/" + Factcheck.meta.id
    setting = path + "/capabilities/" + Factcheck.meta.id
    runs = path + "/runs"
    revision = os.environ["PAPER_ORCHESTRA_REVISION"]
    attempts = Counter()

    class Transport(ManuscriptTransport):
        async def authorize_run(self, envelope):
            if envelope.activity_key.endswith("-single"):
                attempts[envelope.run_id] += 1
            await super().authorize_run(envelope)

    # Fail after the API commits the first upload. A fresh worker must recover it.
    saved = asyncio.Event()

    class Interrupted(Transport):
        async def write_artifact_bytes(self, *args, **kwargs):
            meta = await super().write_artifact_bytes(*args, **kwargs)
            self.first_id = meta["artifactId"]
            saved.set()
            raise ApplicationError("Test interrupted after first report")

    @asynccontextmanager
    async def session(*, final=False):
        async with (
            connected_api(auth, workspace) as (services, url),
            httpx.AsyncClient(base_url=url, headers=headers, trust_env=False) as user,
            httpx.AsyncClient(trust_env=False) as blobs,
        ):
            try:
                yield services, user, blobs
            except BaseException:
                final = True
                raise
            finally:
                if final:
                    for ws in (workspace, other):
                        await clean_artifacts(services, ws)
                    await services.redis.delete(f"scicollab:events:{other}")

    def request(ids):
        return {
            "capabilityId": Factcheck.meta.id,
            "inputs": {"snapshotId": ids[0]},
            "contextRefs": {"artifactIds": ids},
        }

    record = tmp_path / "request.json"
    async with session() as (services, user, blobs), aclosing(Interrupted(str(user.base_url))) as first:
        host = FactcheckHost(first, revision, workspace)
        assignment = {"workerId": "paper", "taskQueue": workspace, "minimumRole": "EDITOR"}
        assert (await user.put(approval, headers=owner, json=assignment)).status_code == 403
        (await user.put(approval, headers=admin, json=assignment)).raise_for_status()
        await host.register_all_manifests()
        assert (await user.get(path + "/capabilities")).json()["data"] == []
        assert (await user.put(setting)).status_code == 403
        assert (await user.put(setting, headers=owner)).status_code == 204
        assert (await user.get(path + "/capabilities")).json()["data"][0]["id"] == Factcheck.meta.id
        raw = (FIXTURE / "draft.tex").read_bytes()
        draft, idea, log = [
            await upload(user, blobs, path, name, (FIXTURE / name).read_bytes())
            for name in ("draft.tex", "idea.md", "experimental_log.md")
        ]
        snapshot = {
            "schemaVersion": 1,
            "manuscriptId": "paper",
            "parentSnapshotId": None,
            "draft": draft,
            "materials": {"idea": idea, "experimentalLog": log},
        }
        sid = await upload(user, blobs, path, "snapshot.json", json.dumps(snapshot).encode())
        initial = [sid, draft, idea, log]
        # The isolated schema identifies the same test backend across port changes.
        state = {
            "backend": f"k3s/{workspace}",
            "workspace": workspace,
            "request": request(initial),
            "key": uuid4().hex,
        }
        record.write_text(json.dumps(state))
        created = await user.post(runs, headers={"Idempotency-Key": state["key"]}, json=state["request"])
        assert created.status_code == 201
        async with build_worker(services.temporal, host, first):
            await asyncio.wait_for(saved.wait(), timeout=30)
        # Advance the client's selected revision while the first run is incomplete.
        corrected = raw.replace(b"57", b"42").replace(b"TODO", b"")
        draft2 = await upload(user, blobs, path, "draft.tex", corrected)
        updated = {**snapshot, "draft": draft2, "parentSnapshotId": sid}
        sid2 = await upload(user, blobs, path, "snapshot.json", json.dumps(updated).encode())
        current = [sid2, draft2, idea, log]

    async with (
        session(final=True) as (services, user, blobs),
        aclosing(Transport(str(user.base_url))) as transport,
    ):
        async with httpx.AsyncClient(
            base_url=user.base_url, headers={**headers, "X-Workspace-ID": other}, trust_env=False
        ) as foreign:
            assert (await foreign.get(f"/api/v1/workspaces/{other}/capabilities")).json()["data"] == []
            aid = await upload(foreign, blobs, f"/api/v1/workspaces/{other}", "foreign.txt", b"foreign")

        async with httpx.AsyncClient(
            base_url=user.base_url,
            headers={**headers, "Authorization": "Bearer " + viewer},
            trust_env=False,
        ) as reviewer:
            state = json.loads(record.read_text())
            key = {"Idempotency-Key": state["key"]}
            replay = await user.post(runs, headers=key, json=state["request"])
            assert replay.json() == created.json()
            rid = replay.json()["data"]["runId"]
            record.write_text(json.dumps({**state, "runId": rid}))
            assert (await user.post(runs, headers=key, json=request(current))).status_code == 409

            async def submit(ids):
                response = await user.post(
                    runs, headers={"Idempotency-Key": uuid4().hex}, json=request(ids)
                )
                return response.raise_for_status().json()["data"]["runId"]

            host = FactcheckHost(transport, revision, workspace)
            async with build_worker(services.temporal, host, transport):
                assert (await wait_run(user, rid))["status"] == "SUCCEEDED"
                assert attempts[rid] == 2
                second = await submit(current)
                assert (await wait_run(user, second))["status"] == "SUCCEEDED"
                denied = await user.post(
                    runs, headers={"Idempotency-Key": uuid4().hex}, json=request([*initial, aid])
                )
                assert denied.status_code == 422
                malformed = await upload(user, blobs, path, "invalid.json", b'{"bad":')
                big = await upload(user, blobs, path, "big.tex", b"x" * (MAX_TEXT + 1))
                large = await upload(
                    user, blobs, path, "large.json", json.dumps({**snapshot, "draft": big}).encode()
                )
                for ids in [initial[:-1], [malformed, draft, idea, log], [large, big, idea, log]]:
                    rejected = await wait_run(user, await submit(ids))
                    assert rejected["status"] == "FAILED" and not rejected["outputArtifacts"]
                    assert attempts[rejected["runId"]] == 1

            assert (await user.delete(setting, headers=owner)).status_code == 204
            disabled = await user.post(
                runs, headers={"Idempotency-Key": uuid4().hex}, json=request(initial)
            )
            assert disabled.status_code == 404
            assert (await user.delete(approval, headers=admin)).status_code == 204
            audit = (await user.get("/api/v1/admin/capability-audit", headers=admin)).json()["data"]
            assert [row["action"] for row in audit] == ["approve", "enable", "disable", "revoke"]

            # Previously published results remain readable after revocation.
            expected = json.loads((FIXTURE / "expected-v2.json").read_bytes())
            old = await verify(
                reviewer, blobs, json.loads(record.read_text())["runId"], initial, expected
            )
            assert old["json"] == first.first_id
            await verify(
                reviewer, blobs, second, current, {"schemaVersion": 2, "findings": [], "leftovers": []}
            )
        async with services.records(workspace, "", False) as db:
            artifacts = await db.values("artifacts")
        assert sum(bool(a["producerRunId"]) for a in artifacts) == 6


@pytest.fixture
def outline_provider():
    """Only the temporary control plane loads a provider. Default to an in-process mock."""
    from scicollab.model_providers import (
        ModelConfig,
        OpenAIProvider,
        ProviderConfig,
        load_providers,
    )
    from test_model_gateway import Provider

    directory = os.getenv("SCICOLLAB_TEST_PROVIDER_DIR")
    if directory:
        (provider,) = load_providers(Path(directory))
        (model,) = provider.config.models
        if provider.config.external or model.input_nanos or model.output_nanos:
            pytest.fail("This smoke test requires an internal, zero-price model.")
        return provider, None

    fake = Provider()
    fake.content = json.dumps(example_reply())
    model = ModelConfig(
        alias="synthetic",
        model="test-model-1",
        capabilities={Outline.meta.id},
        max_output_tokens=8192,
        price_version="test",
        input_limit=32768,
        input_nanos=1000,
        output_nanos=2000,
        run_limit_nanos=50_000_000,
    )
    config = ProviderConfig(
        id="local", base_url="https://provider.invalid/v1", external=False, models=[model]
    )
    return OpenAIProvider(config, "synthetic-test-credential", transport=httpx.MockTransport(fake)), fake


@pytest.mark.skipif(os.getenv("SCICOLLAB_TEST_K3S") != "1", reason="requires local K3s fixtures")
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario", ["candidate", "lost", "staged", "staged-lost", "staged-31", "staged-31-lost"]
)
async def test_connected_outline(
    identities, workspace, admin, worker_identity, outline_provider, caplog, scenario, monkeypatch
):
    from cryptography.fernet import Fernet
    from scicollab.model_gateway import Gateway
    from test_k3s_single_task import connected_api

    caplog.set_level(logging.WARNING, logger="httpx")
    auth, owner, _, _ = identities
    auth = replace(auth, workers_dir=worker_identity)
    auth.policy.grants = {"alice": {workspace: "OWNER"}}
    path = f"/api/v1/workspaces/{workspace}"
    headers = {"Authorization": "Bearer " + owner, "X-Workspace-ID": workspace}
    provider, fake = outline_provider
    staged = scenario.startswith("staged")
    count = 2 if staged else 1
    host_type = StagedOutlineHost if staged else OutlineHost
    v31 = scenario.startswith("staged-31")
    if v31:
        host_type = StagedOutline31Host
    cap = host_type.capability.meta.id
    llm = {"structuredOutput": True, "stages": [{"maxTokens": 4096 if staged else 8192}] * count}
    monkeypatch.setenv("SCICOLLAB_WORKER_LLM", json.dumps({cap: llm}))
    if staged:
        if fake is None:
            pytest.skip("Staged live trials require the isolated benchmark.")
        from integrations.scicollab.tests.test_staged_outline import body as body_reply
        from integrations.scicollab.tests.test_staged_outline import research

        (model,) = provider.config.models
        model = model.model_copy(update={"capabilities": {cap}})
        provider.config = provider.config.model_copy(update={"models": (model,)})

        async def respond(request):
            if request.method == "POST":
                reply = research() if fake.calls else body_reply()
                if v31:
                    if fake.calls:
                        del reply["overview"]
                    else:
                        reply["sections"]["s2"]["author_question"] = "How were errors estimated"
                fake.content = json.dumps(reply)
                if fake.calls and scenario.endswith("lost"):
                    fake.mode = "lost"
            return await fake(request)

        provider._transport = httpx.MockTransport(respond)
    if scenario == "lost":
        if fake is None:
            pytest.skip("Only simulate lost responses on the synthetic provider.")
        fake.mode = "lost"
    gateway = Gateway([provider], Fernet.generate_key())
    revision = os.environ["PAPER_ORCHESTRA_REVISION"]

    class Interrupted(ManuscriptTransport):
        attempts = 0

        async def generate(self, envelope, payload):
            self.attempts += 1
            result = await super().generate(envelope, payload)
            if fake and self.attempts == count:
                raise ApplicationError("Simulated interruption after inference")
            return result

    async with (
        connected_api(auth, workspace, gateway) as (services, url),
        httpx.AsyncClient(base_url=url, headers=headers, trust_env=False) as user,
        httpx.AsyncClient(trust_env=False) as blobs,
        aclosing(Interrupted(url)) as transport,
    ):
        host = host_type(transport, revision, workspace)
        assignment = {"workerId": "paper", "taskQueue": workspace, "minimumRole": "EDITOR", "llm": llm}
        (
            await user.put("/api/v1/admin/capabilities/" + cap, headers=admin, json=assignment)
        ).raise_for_status()
        await host.register_all_manifests()
        setting = path + "/capabilities/" + cap
        (await user.put(setting)).raise_for_status()
        auth.policy.grants["alice"][workspace] = "EDITOR"
        (option,) = (await user.get(setting + "/models")).raise_for_status().json()["data"]
        assert option["available"] and not option["external"]
        try:
            fixture = FIXTURE.parent / "outline"
            files = {
                "idea": "idea.md",
                "experimentalLog": "experimental_log.md",
                "template": "template.tex",
                "guidelines": "guidelines.md",
                "figuresInfo": "figures_info.json",
            }
            refs = {
                k: await upload(user, blobs, path, name, (fixture / name).read_bytes())
                for k, name in files.items()
            }
            base = {
                "schemaVersion": 2,
                "manuscriptId": "pilot",
                "parentSnapshotId": None,
                "materials": refs,
            }
            sid = await upload(user, blobs, path, "snapshot.json", json.dumps(base).encode())
            ids = [sid, *refs.values()]
            body = {
                "capabilityId": cap,
                "inputs": {"snapshotId": sid, "researchCutoff": "2026-10"},
                "contextRefs": {"artifactIds": ids},
                "policy": {
                    "maxBudgetUsd": 0.05 if fake else 0,
                    "llm": {"model": option["alias"], "payer": "platform"},
                },
            }
            sent = await user.post(path + "/runs", headers={"Idempotency-Key": uuid4().hex}, json=body)
            rid = sent.raise_for_status().json()["data"]["runId"]
            async with build_worker(services.temporal, host, transport):
                run = await wait_run(user, rid, timeout=75 if fake else 330)
            async with services.records(workspace, "", False) as db:
                calls = await db.values("llm_calls")
                if scenario.endswith("lost"):
                    assert fake.calls == transport.attempts == count
                    assert sorted(r["state"] for r in calls) == ["COMPLETED"] * (count - 1) + ["UNKNOWN"]
                    assert run["status"] == "FAILED" and not run["outputArtifacts"]
                    assert run["costAccounting"]["reservedUsd"] > 0
                    assert run["costAccounting"]["tokenCostUsd"] == 0.000016 * (count - 1)
                    assert not any(a["producerRunId"] for a in await db.values("artifacts"))
                    return
                if [r["state"] for r in calls] != ["COMPLETED"] * count:
                    print("Gateway call", rid, [(r["state"], r["updatedAt"]) for r in calls])
                    pytest.fail(
                        "Outline model call did not complete. Check gateway status before resubmitting."
                    )

                assert not await db.values("llm_responses")
            assert run["status"] == "SUCCEEDED"
            if fake:
                assert transport.attempts == 2 * count and fake.calls == count
            (bid,) = run["outputArtifacts"]
            cid = run["resultSummary"]["candidateId"]
            assert run["resultSummary"] == {"candidateId": cid, "bundleArtifactId": bid}
            manifest, parents = await download_artifact(user, blobs, rid, bid)
            bundle = json.loads(manifest)
            oid = bundle["outlineId"]
            assert parents == [sid, oid, cid] and bundle["candidateId"] == cid
            plan, parents = await download_artifact(user, blobs, rid, oid)
            assert parents == ids and valid_outline(json.loads(plan), bundle["evidence"])
            if fake:
                assert {row["value"] for row in bundle["evidence"].values() if "value" in row} == {
                    "4",
                    "2",
                }
                if v31:
                    assert bundle["stagedVersion"] == "3.1"
                    assert bundle["questionRepairs"] == ["outline-body-1.sections.s2.author_question"]
                if staged:
                    assert [c["callId"] for c in bundle["calls"]] == [
                        "outline-body-1",
                        "outline-research-1",
                    ]
                    assert {c["callId"] for c in calls} == {c["callId"] for c in bundle["calls"]}
                else:
                    assert json.loads(plan) == json.loads((fixture / "outline.json").read_text())
            child, parents = await download_artifact(user, blobs, rid, cid)
            assert parents == [sid, oid]
            assert json.loads(child) == {**base, "parentSnapshotId": sid, "outline": oid}
            usage = bundle["usage"]
            accounting = run["costAccounting"]
            assert accounting["reservedUsd"] == 0
            assert accounting["tokenCostUsd"] == usage["costUsd"] == (0.000016 * count if fake else 0)
            for key in ("provider", "model", "inputTokens", "outputTokens"):
                assert accounting[key] == usage[key]
            history = await services.temporal.get_workflow_handle(rid).fetch_history()
            for marker in ("residuals.pdf", "synthetic spectra", "hook_hypothesis"):
                assert marker not in caplog.text + str(run)
                assert all(marker.encode() not in event.SerializeToString() for event in history.events)
            print(
                "Verified outline",
                rid,
                usage,
                "sections",
                len(json.loads(plan)["section_plan"]),
                "warnings",
                len(bundle["warnings"]),
            )
        finally:
            await clean_artifacts(services, workspace)


async def clean_artifacts(services, workspace):
    async with services.records(workspace, "", False) as db:
        artifacts = await db.values("artifacts")
    for item in artifacts:
        await asyncio.to_thread(
            services.s3.delete_object,
            Bucket=services.bucket,
            Key="artifacts/" + item["artifactId"],
        )


@pytest.mark.skipif(os.getenv("SCICOLLAB_TEST_K3S") != "1", reason="requires local K3s fixtures")
@pytest.mark.asyncio
async def test_connected_materials(identities, workspace, admin, worker_identity, caplog):
    from test_k3s_single_task import connected_api

    caplog.set_level(logging.WARNING, logger="httpx")
    auth, owner, _, _ = identities
    auth = replace(auth, workers_dir=worker_identity)
    auth.policy.grants = {"alice": {workspace: "OWNER"}}
    headers = {"Authorization": "Bearer " + owner, "X-Workspace-ID": workspace}
    path = f"/api/v1/workspaces/{workspace}"
    cap = MaterialsReview.meta.id
    async with (
        connected_api(auth, workspace) as (services, url),
        httpx.AsyncClient(base_url=url, headers=headers, trust_env=False) as user,
        httpx.AsyncClient(trust_env=False) as blobs,
        aclosing(ManuscriptTransport(url)) as transport,
    ):
        host = MaterialsHost(transport, os.environ["PAPER_ORCHESTRA_REVISION"], workspace)
        assignment = {"workerId": "paper", "taskQueue": workspace, "minimumRole": "EDITOR"}
        (
            await user.put("/api/v1/admin/capabilities/" + cap, headers=admin, json=assignment)
        ).raise_for_status()
        await host.register_all_manifests()
        (await user.put(path + "/capabilities/" + cap)).raise_for_status()
        auth.policy.grants["alice"][workspace] = "EDITOR"
        try:
            files = {
                "idea": "idea.md",
                "experimentalLog": "experimental_log.md",
                "figuresInfo": "figures_info.json",
                "template": "template.tex",
                "guidelines": "guidelines.md",
            }
            refs = {
                k: await upload(
                    user, blobs, path, name, (FIXTURE.parent / "outline" / name).read_bytes()
                )
                for k, name in files.items()
            }
            refs["mustCite"] = await upload(
                user, blobs, path, "must_cite.txt", b"requiredkey | body | survey"
            )
            snapshot = {
                "schemaVersion": 2,
                "manuscriptId": "pilot",
                "parentSnapshotId": None,
                "materials": refs,
            }
            sid = await upload(user, blobs, path, "snapshot.json", json.dumps(snapshot).encode())
            ids = [sid, refs["idea"], refs["experimentalLog"], refs["figuresInfo"], refs["mustCite"]]
            body = {
                "capabilityId": cap,
                "inputs": {"snapshotId": sid},
                "contextRefs": {"artifactIds": ids},
            }
            sent = await user.post(path + "/runs", headers={"Idempotency-Key": uuid4().hex}, json=body)
            rid = sent.raise_for_status().json()["data"]["runId"]
            async with build_worker(services.temporal, host, transport):
                run = await wait_run(user, rid)
            assert run["status"] == "SUCCEEDED"
            (bid,) = run["outputArtifacts"]
            manifest, parents = await download_artifact(user, blobs, rid, bid)
            bundle = json.loads(manifest)
            reports = bundle["reports"]
            assert parents == [sid, reports["json"], reports["markdown"]]
            assert bundle["inputArtifactIds"] == ids
            data, data_parents = await download_artifact(user, blobs, rid, reports["json"])
            markdown, md_parents = await download_artifact(user, blobs, rid, reports["markdown"])
            assert data_parents == md_parents == ids
            report = json.loads(data)
            assert report["requiredReferences"][0]["key"] == "requiredkey"
            assert report["passages"][-1]["numbers"] == ["12", "4", "2"]
            assert [row["value"] for row in report["measurements"]] == ["4", "2"]
            for row in report["measurements"]:
                assert row["id"].encode() in markdown
                assert row["passageId"] == report["passages"][-1]["id"]
            assert run["resultSummary"] == {
                "bundleArtifactId": bid,
                "questionCount": len(report["questions"]),
            }
            async with services.records(workspace, "", False) as db:
                assert not await db.values("llm_calls")
            history = await services.temporal.get_workflow_handle(rid).fetch_history()
            for marker in ("residuals.pdf", "synthetic spectra", "requiredkey"):
                assert marker.encode() in markdown
                assert marker not in caplog.text + str(run)
                assert all(marker.encode() not in event.SerializeToString() for event in history.events)
            print("Verified materials", rid, "questions", len(report["questions"]))
        finally:
            await clean_artifacts(services, workspace)
