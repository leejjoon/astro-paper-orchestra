"""Numerical checks on inert text. No model, compiler or local workspace."""

import asyncio

from scicollab.worker_sdk import (
    BaseCapability,
    CapabilityContext,
    CapabilityMeta,
    UIHints,
)

from utils.factcheck import artifact_check, check, format_report

from ..artifacts import artifact_errors, read_inputs
from ..schemas import Counts, FactcheckInput, FactcheckOutput


def reports(draft: str, sources: dict[str, str]):
    findings = check(draft, sources, detailed=True)
    leftovers = artifact_check(draft)
    data = {"schemaVersion": 2, "findings": findings, "leftovers": leftovers}
    markdown = format_report(findings, "draft.tex", sources, leftovers)
    return data, markdown.encode("utf-8"), Counts(findings=len(findings), leftovers=len(leftovers))


class Factcheck(BaseCapability[FactcheckInput, FactcheckOutput]):
    meta = CapabilityMeta(
        id="sci.paper-orchestra.factcheck@v1",
        display_name="Paper Orchestra numerical factcheck",
        description="Flag unsupported numbers and possible placeholders for author review.",
        category="REVIEW",
        execution_pattern="SINGLE_TASK",
        required_role="EDITOR",
        ui_hints=UIHints(primary_renderer="GENERIC_LOG"),
    )
    input_model = FactcheckInput
    output_model = FactcheckOutput

    def __init__(self, revision: str):
        self.revision = revision

    async def execute(self, ctx: CapabilityContext[FactcheckInput]) -> FactcheckOutput:
        async with artifact_errors():
            return await self._run(ctx)

    async def _run(self, ctx):
        draft, sources, inputs = await read_inputs(ctx)
        data, markdown, counts = await asyncio.to_thread(reports, draft, sources)
        findings = await ctx.artifacts.put_json(name="factcheck.json", data=data, derived_from=inputs)
        report = await ctx.artifacts.put_bytes(
            name="factcheck.md", content=markdown, mime_type="text/markdown", derived_from=inputs
        )
        snapshot_id = ctx.inputs.snapshot_id
        manifest = await ctx.artifacts.put_json(
            name="manifest.json",
            data={
                "schemaVersion": 1,
                "snapshotId": snapshot_id,
                "capabilityId": self.meta.id,
                "implementationRevision": self.revision,
                "reports": {"json": findings.id, "markdown": report.id},
                "counts": counts.model_dump(),
            },
            derived_from=[snapshot_id, findings.id, report.id],
        )
        return FactcheckOutput(bundleArtifactId=manifest.id, counts=counts)
