"""Generate a review candidate through the host's run-scoped model gateway."""

import hashlib

from scicollab.worker_sdk import (
    BaseCapability,
    CapabilityContext,
    CapabilityMeta,
    UIHints,
)
from temporalio.exceptions import ApplicationError

from methods.evidence import evidence_index
from methods.materials import inventory
from methods.outline import outline_parts, review_warnings

from ..artifacts import artifact_errors, invalid, read_materials
from ..outline_schema import generation_issue, generation_schema, outline_issue
from ..schemas import OutlineInput, OutlineOutput

CALL_ID = "outline-1"
MAX_TOKENS = 8192


class OutlineValidation(ApplicationError):
    """Only controlled field names and rule identifiers enter error details."""

    def __init__(self, message, field, rule):
        super().__init__(message, field, rule, type="OutlineValidation", non_retryable=True)


def unpack_outline(reply):
    """Project each validated bullet into the two arrays expected by existing readers."""
    if issue := generation_issue(reply):
        raise OutlineValidation("Invalid outline response.", *issue)

    def link(bullet):
        primary = bullet["primary_evidence_id"]
        extra = bullet["additional_evidence_ids"]
        if primary == "none":
            if bullet["kind"] != "question" or extra:
                raise OutlineValidation("Invalid outline plan.", "primary_evidence_id", "invalid_ids")
            ids = []
        else:
            ids = [primary, *extra]
        return {"kind": bullet["kind"], "evidence_ids": ids}

    def unpack(sub):
        bullets = sub["content_bullets"]
        return {
            **sub,
            "content_bullets": [b["text"] for b in bullets],
            "claim_links": [link(b) for b in bullets],
        }

    return {
        **reply,
        "section_plan": [
            {**section, "subsections": [unpack(sub) for sub in section["subsections"]]}
            for section in reply["section_plan"]
        ],
    }


async def sources(ctx):
    snapshot, ids, figures, materials = await read_materials(ctx, for_outline=True)
    records = inventory(
        idea=materials["idea"], experimental_log=materials["experimental_log"], user_figures=figures
    )
    return snapshot, ids, figures, materials, records


async def prepare(ctx):
    snapshot, ids, figures, materials, records = await sources(ctx)
    instructions, *parts = outline_parts(
        records=records,
        **materials,
        cutoff_date=ctx.inputs.research_cutoff,
        user_figures=figures,
        structured=True,
    )
    source = "\n\n".join(parts)
    if len(source) > 65536:
        raise invalid("Outline materials exceed the gateway message limit.")
    messages = [{"role": "system", "content": instructions}, {"role": "user", "content": source}]
    return snapshot, ids, figures, materials, records, messages


class Outline(BaseCapability[OutlineInput, OutlineOutput]):
    meta = CapabilityMeta(
        id="sci.paper-orchestra.outline@v2",
        display_name="Paper Orchestra outline candidate",
        description="Plan figures, literature research and sections for author review.",
        category="AUTHORING",
        execution_pattern="SINGLE_TASK",
        required_role="EDITOR",
        ui_hints=UIHints(primary_renderer="GENERIC_LOG"),
    )
    input_model = OutlineInput
    output_model = OutlineOutput

    def __init__(self, revision: str):
        self.revision = revision

    async def execute(self, ctx: CapabilityContext[OutlineInput]) -> OutlineOutput:
        async with artifact_errors():
            return await self._run(ctx)

    async def _run(self, ctx):
        snapshot, inputs, figures, materials, records, messages = await prepare(ctx)
        result = await ctx.llm.generate(
            call_id=CALL_ID,
            messages=messages,
            max_tokens=MAX_TOKENS,
            response_schema=generation_schema(evidence_index(records)),
        )
        return await self.publish(
            ctx,
            snapshot,
            inputs,
            figures,
            materials,
            records,
            unpack_outline(result.structured),
            {
                "schemaVersion": 1,
                "systemPromptSha256": hashlib.sha256(messages[0]["content"].encode()).hexdigest(),
                "callId": CALL_ID,
                "maxTokens": MAX_TOKENS,
                "usage": result.model_dump(
                    by_alias=True, exclude={"text", "structured", "function_call"}
                ),
            },
        )

    async def publish(self, ctx, snapshot, inputs, figures, materials, records, outline, generation):
        index = evidence_index(records)
        if issue := outline_issue(outline, index):
            raise OutlineValidation("Invalid outline plan.", *issue)

        plan = await ctx.artifacts.put_json(name="outline.json", data=outline, derived_from=inputs)
        sid = ctx.inputs.snapshot_id
        child = snapshot.model_dump(by_alias=True, exclude_unset=True)
        child.update(parentSnapshotId=sid, outline=plan.id)
        candidate = await ctx.artifacts.put_json(
            name="candidate.json", data=child, derived_from=[sid, plan.id]
        )
        manifest = await ctx.artifacts.put_json(
            name="manifest.json",
            data={
                **generation,
                "capabilityId": self.meta.id,
                "implementationRevision": self.revision,
                "snapshotId": sid,
                "candidateId": candidate.id,
                "outlineId": plan.id,
                "inputArtifactIds": inputs,
                "researchCutoff": ctx.inputs.research_cutoff,
                "evidence": index,
                "warnings": [
                    {"where": where, "message": message}
                    for where, message in review_warnings(
                        outline,
                        figures,
                        records=records,
                        template=materials["template"],
                        idea=materials["idea"],
                        experimental_log=materials["experimental_log"],
                    )
                ],
            },
            derived_from=[sid, plan.id, candidate.id],
        )
        return OutlineOutput(bundleArtifactId=manifest.id, candidateId=candidate.id)
