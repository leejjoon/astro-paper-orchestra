"""Read-only review of explicitly authorized manuscript sources."""

from scicollab.worker_sdk import (
    BaseCapability,
    CapabilityContext,
    CapabilityMeta,
    UIHints,
)

from methods.materials import inventory, render_inventory

from ..artifacts import artifact_errors, read_materials
from ..schemas import MaterialsOutput, SnapshotInput


class MaterialsReview(BaseCapability[SnapshotInput, MaterialsOutput]):
    meta = CapabilityMeta(
        id="sci.paper-orchestra.materials@v1",
        display_name="Paper Orchestra materials review",
        description="Index sources, figures and required references for review before outlining.",
        category="REVIEW",
        execution_pattern="SINGLE_TASK",
        required_role="EDITOR",
        ui_hints=UIHints(primary_renderer="GENERIC_LOG"),
    )
    input_model = SnapshotInput
    output_model = MaterialsOutput

    def __init__(self, revision: str):
        self.revision = revision

    async def execute(self, ctx: CapabilityContext[SnapshotInput]) -> MaterialsOutput:
        async with artifact_errors():
            _, inputs, figures, materials = await read_materials(ctx, for_outline=False)
            report = inventory(**materials, user_figures=figures)
            data = await ctx.artifacts.put_json(name="materials.json", data=report, derived_from=inputs)
            human = await ctx.artifacts.put_bytes(
                name="materials.md",
                content=render_inventory(report).encode(),
                mime_type="text/markdown",
                derived_from=inputs,
            )
            count = len(report["questions"])
            sid = ctx.inputs.snapshot_id
            bundle = await ctx.artifacts.put_json(
                name="manifest.json",
                data={
                    "schemaVersion": 1,
                    "capabilityId": self.meta.id,
                    "implementationRevision": self.revision,
                    "snapshotId": sid,
                    "inputArtifactIds": inputs,
                    "reports": {"json": data.id, "markdown": human.id},
                    "questionCount": count,
                },
                derived_from=[sid, data.id, human.id],
            )
            return MaterialsOutput(bundleArtifactId=bundle.id, questionCount=count)
