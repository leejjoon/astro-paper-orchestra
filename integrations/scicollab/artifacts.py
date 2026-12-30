"""Read explicitly granted text artifacts with bounded memory."""

import hashlib
import re
from contextlib import asynccontextmanager

import httpx
from scicollab.worker_sdk import HttpControlPlaneTransport
from temporalio.exceptions import ApplicationError

from .schemas import OutlineSnapshot, Snapshot, parse_json

MAX_SNAPSHOT = 16 * 1024
MAX_TEXT = 512 * 1024
MAX_TOTAL = 1024 * 1024


def invalid(message: str) -> ApplicationError:
    return ApplicationError(message, type="InvalidManuscriptInput", non_retryable=True)


@asynccontextmanager
async def artifact_errors():
    """Keep signed URLs out of activity failures."""
    try:
        yield
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        raise ApplicationError(
            f"Artifact request failed (HTTP {status}).",
            non_retryable=status in {400, 403, 404, 409, 413, 422},
        ) from None
    except httpx.HTTPError:
        raise ApplicationError("Artifact transfer failed.") from None


class ManuscriptTransport(HttpControlPlaneTransport):
    """The SDK's default reader buffers the entire blob before returning."""

    async def read_artifact_bytes(self, envelope, artifact_id: str) -> bytes:
        response = await self._http.get(
            f"/api/v1/artifacts/{artifact_id}", headers=self._headers(envelope)
        )
        response.raise_for_status()
        meta = response.json()["data"]
        limit = MAX_SNAPSHOT if artifact_id == envelope.inputs["snapshotId"] else MAX_TEXT
        size = meta["sizeBytes"]
        if not 0 <= size <= limit:
            raise invalid("Artifact exceeds the file size limit.")

        # A signed blob request must never carry the run credential.
        data = bytearray()
        async with self._http.stream("GET", meta["downloadPresignedUrl"]) as blob:
            blob.raise_for_status()
            async for chunk in blob.aiter_raw(chunk_size=65536):
                if len(data) + len(chunk) > size:
                    raise invalid("Download exceeds the finalized artifact size.")
                data.extend(chunk)
        if len(data) != size or hashlib.sha256(data).hexdigest() != meta["sha256"]:
            raise ApplicationError("Artifact integrity check failed.")
        return bytes(data)


async def read_snapshot(ctx, schema, *, max_total=MAX_TOTAL):
    snapshot_id = ctx.inputs.snapshot_id
    grants = ctx.context_refs.get("artifactIds")
    if not isinstance(grants, list) or snapshot_id not in grants:
        raise invalid("Missing snapshot grant.")

    remaining = max_total

    async def read(artifact_id, limit):
        nonlocal remaining
        raw = await ctx.artifacts.read_bytes(artifact_id)
        if len(raw) > limit or len(raw) > remaining:
            raise invalid("Manuscript input exceeds the byte limit.")
        remaining -= len(raw)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise invalid("Expected UTF-8 text.") from None
        if "\x00" in text:
            raise invalid("NUL bytes are not allowed in text.")
        return text

    text = await read(snapshot_id, MAX_SNAPSHOT)
    try:
        snapshot = schema.model_validate(parse_json(text))
    except (ValueError, RecursionError):
        raise invalid("Invalid manuscript snapshot.") from None
    if snapshot_id == snapshot.parent_snapshot_id:
        raise invalid("Snapshot cannot reference itself.")
    return snapshot, read


async def read_inputs(ctx) -> tuple[str, dict[str, str], list[str]]:
    snapshot, read = await read_snapshot(ctx, Snapshot)
    snapshot_id = ctx.inputs.snapshot_id
    grants = ctx.context_refs["artifactIds"]
    files = [snapshot.draft, snapshot.materials.idea, snapshot.materials.experimental_log]
    if snapshot_id in files:
        raise invalid("Snapshot cannot reference itself.")
    if any(aid not in grants for aid in files):
        raise invalid("Missing draft, idea or experimental log grant.")

    # Never follow the parent, interpret paths or read unrelated grants.
    draft, idea, log = [await read(aid, MAX_TEXT) for aid in files]
    inputs = list(dict.fromkeys([snapshot_id, *files]))
    return draft, {"idea.md": idea, "experimental_log.md": log}, inputs


MAX_MATERIAL = 64 * 1024


def author_figures(text):
    """Project the CLI figures index down to model-visible fields only."""
    rows = parse_json(text)
    if not isinstance(rows, list):
        raise TypeError
    figures = []
    for row in rows:
        if not isinstance(row, dict) or row.get("source") not in ("user", "plotting_agent"):
            raise ValueError
        if row["source"] == "plotting_agent":
            continue
        name, caption = row.get("name"), row.get("caption", "")
        if not isinstance(name, str) or not re.fullmatch(r"[^/\\\x00-\x1f]{1,240}\.(pdf|png|jpg)", name):
            raise ValueError
        if not isinstance(caption, str) or "\x00" in caption:
            raise ValueError
        figures.append({"name": name, "caption": caption})
    return figures


async def read_materials(ctx, *, for_outline: bool):
    """Check all grants before reading any file. Never follow prior revisions."""
    snapshot, read = await read_snapshot(ctx, OutlineSnapshot, max_total=128 * 1024)
    sid = ctx.inputs.snapshot_id
    refs = snapshot.materials.model_dump(exclude_none=True)
    if sid in refs.values() or sid in (snapshot.draft, snapshot.outline):
        raise invalid("Snapshot cannot reference itself.")
    # Required references are private to the inventory and literature steps.
    roles = (
        ("idea", "experimental_log", "template", "guidelines", "figures_info")
        if for_outline
        else ("idea", "experimental_log", "figures_info", "must_cite", "must_cite_bib")
    )
    selected = {k: refs[k] for k in roles if k in refs}
    ids = list(dict.fromkeys(selected.values()))
    if not set(ids).issubset(ctx.context_refs["artifactIds"]):
        raise invalid("Missing manuscript material grant.")
    contents = {aid: await read(aid, MAX_MATERIAL) for aid in ids}
    materials = {role: contents[aid] for role, aid in selected.items()}
    if for_outline and any(not value.strip() for value in materials.values()):
        raise invalid("Expected nonempty outline materials.")
    try:
        figures = author_figures(materials.pop("figures_info", "[]"))
        for figure in figures:
            (figure["name"] + figure["caption"]).encode("utf-8")
    except (TypeError, ValueError, RecursionError):
        raise invalid("Invalid figure metadata.") from None
    return snapshot, [sid, *ids], figures, materials
