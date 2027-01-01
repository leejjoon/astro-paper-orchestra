"""Keep author-supplied plot inputs outside the manuscript and model prompts."""

import hashlib
import json
import re
import shutil
import tempfile
from decimal import Decimal
from pathlib import Path

from utils.physical import SCALES, Observation

from .workspace import WorkspaceError


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def revision(entry):
    fields = {k: v for k, v in entry.items() if k not in ("revision", "replaces")}
    return digest(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode())


def read_panels(data):
    """Signed decimal strings preserve the precision of the author's plotted values."""
    try:
        panels = json.loads(data)
        if not isinstance(panels, dict) or not panels:
            raise ValueError
        for key, panel in panels.items():
            if not re.fullmatch("[a-z]", key) or panel["unit"] not in SCALES:
                raise ValueError
            if not isinstance(panel["convention"], str) or not panel["convention"].strip():
                raise ValueError
            if not isinstance(panel["points"], list) or not panel["points"]:
                raise ValueError
            for point in panel["points"]:
                if not re.fullmatch(r"[\w][\w -]*", point["sample"]):
                    raise ValueError
                if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", point["value"]):
                    raise ValueError
                if not re.fullmatch(r"\d+(?:\.\d+)?", point["uncertainty"]):
                    raise ValueError
    except (ValueError, TypeError, KeyError) as exc:
        raise WorkspaceError(
            "Check the figure values JSON. Each panel needs a supported unit, convention "
            "and points with sample, signed decimal value and nonnegative uncertainty as strings."
        ) from exc
    return panels


def panel_text(panel):
    return "\n".join(
        f"{p['value']} ± {p['uncertainty']} {panel['unit']} for {p['sample']}"
        for p in panel["points"]
    )


def panel_observations(panel, source):
    """Only the numeric fields supply evidence. A sample name can contain a number."""
    for line, point in enumerate(panel["points"], 1):
        value = point["value"]
        yield Observation(
            source=source,
            line=line,
            original=value,
            literal=value.lstrip("+-"),
            position=0,
            magnitude=Decimal(value).copy_abs(),
            negative=value.startswith("-"),
            unit=panel["unit"],
            method="",
            sample=point["sample"],
            convention=panel["convention"],
            limit="",
            uncertainty=Decimal(point["uncertainty"]),
        )


def register_sources(work, **files):
    """Store immutable copies by content. A replacement cannot alter old source files."""
    entries = {}
    for role, file in files.items():
        if not file:
            continue
        source = Path(file)
        if not source.is_file():
            raise WorkspaceError(f"Missing figure {role} file {source}.")
        folder = Path(work.root, "figure_sources")
        folder.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as staging:
            # A data input can be much larger than the figure itself.
            snapshot = Path(staging, role)
            shutil.copyfile(source, snapshot)
            if role == "values":
                read_panels(snapshot.read_bytes())
            key = file_digest(snapshot)
            path = folder / key
            if not path.exists():
                snapshot.replace(path)
            elif file_digest(path) != key:
                raise WorkspaceError(f"Restore the damaged figure source at {path}.")
        entries[role] = {"name": source.name, "sha256": key}
        if source.parent.resolve() == Path(work.materials).resolve():
            entries[role]["material"] = True
    return entries


def checked_panels(work, entry, image, warnings):
    """A changed draft image or source invalidates its associated values."""
    if image.name != entry["name"]:
        raise WorkspaceError("Use plain filenames in the figure index.")
    if "inputs" in entry and not (entry.get("revision") and entry.get("sha256")):
        warnings.append("Missing figure revision or image hash. Register the figure again.")
    if not image.is_file():
        warnings.append(f"Missing figure file {image}.")
    elif entry.get("sha256") and file_digest(image) != entry["sha256"]:
        warnings.append("The draft image differs from the registered plot.")
    if entry.get("revision") and revision(entry) != entry["revision"]:
        warnings.append("Figure metadata changed outside add-figure. Register the revision again.")
    panels = {}
    for role, source in entry.get("inputs", {}).items():
        key = source["sha256"]
        if not re.fullmatch("[0-9a-f]{64}", key):
            raise WorkspaceError(f"Invalid source digest for {entry['name']}.")
        if source.get("material"):
            live = Path(work.materials, Path(source["name"]).name)
            if not live.is_file() or file_digest(live) != key:
                warnings.append(f"Workspace material {live.name} changed. Recheck the plot.")
        path = Path(work.root, "figure_sources", key)
        if not path.is_file() or file_digest(path) != key:
            warnings.append(f"Missing or changed {role} input {source['name']}.")
        elif role == "values":
            panels = read_panels(path.read_bytes())
    return {} if warnings else panels
