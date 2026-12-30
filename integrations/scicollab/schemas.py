"""Versioned contracts for manuscript operations."""

import json
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,128}$")]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class SnapshotInput(Contract):
    snapshot_id: Identifier = Field(alias="snapshotId")


class FactcheckInput(SnapshotInput):
    pass


class Materials(Contract):
    idea: Identifier
    experimental_log: Identifier = Field(alias="experimentalLog")


class Manuscript(Contract):
    manuscript_id: Identifier = Field(alias="manuscriptId")
    parent_snapshot_id: Identifier | None = Field(alias="parentSnapshotId")


class Snapshot(Manuscript):
    schema_version: StrictInt = Field(alias="schemaVersion", ge=1, le=1)
    draft: Identifier
    materials: Materials


class Counts(Contract):
    findings: int = Field(ge=0)
    leftovers: int = Field(ge=0)


class FactcheckOutput(Contract):
    bundle_artifact_id: Identifier = Field(alias="bundleArtifactId")
    counts: Counts


def parse_json(text: str):
    def unique_keys(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError("Duplicate field")
            obj[key] = value
        return obj

    return json.loads(text, object_pairs_hook=unique_keys)


class OutlineInput(Contract):
    snapshot_id: Identifier = Field(alias="snapshotId")
    research_cutoff: str = Field(alias="researchCutoff", pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")


class OutlineMaterials(Materials):
    template: Identifier
    guidelines: Identifier
    figures_info: Identifier | None = Field(default=None, alias="figuresInfo")
    must_cite: Identifier | None = Field(default=None, alias="mustCite")
    must_cite_bib: Identifier | None = Field(default=None, alias="mustCiteBib")


class OutlineSnapshot(Manuscript):
    schema_version: StrictInt = Field(alias="schemaVersion", ge=2, le=2)
    materials: OutlineMaterials
    draft: Identifier | None = None
    outline: Identifier | None = None


class OutlineOutput(Contract):
    bundle_artifact_id: Identifier = Field(alias="bundleArtifactId")
    candidate_id: Identifier = Field(alias="candidateId")


class MaterialsOutput(Contract):
    bundle_artifact_id: Identifier = Field(alias="bundleArtifactId")
    question_count: int = Field(alias="questionCount", ge=0)
