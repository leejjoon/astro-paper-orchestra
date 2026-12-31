"""Read the author's library without modifying the original files."""

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from citations.publication import author_year
from citations.records import identifier, parse_bibtex

Decision = Literal["must_cite", "may_cite", "pending_review", "excluded"]
KEY = re.compile(r"[A-Za-z0-9_:.+/&-]+")
INPUTS = (
    "references.bib",
    "references.txt",
    "must_cite.bib",
    "must_cite.txt",
    "citation_policy.yaml",
)


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy: Decision | None = None
    sections: list[str] = Field(default_factory=list)
    note: str = ""


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    default: Decision = "may_cite"
    papers: dict[str, Rule] = Field(default_factory=dict)


class PolicyLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep)
        if len(mapping) != len(node.value):
            raise ValueError("Duplicate citation policy key. Resolve it before review.")
        return mapping


def load_policy(folder):
    path = folder / "citation_policy.yaml"
    data = yaml.load(path.read_text(), Loader=PolicyLoader) if path.exists() else {}
    return Policy.model_validate({} if data is None else data)


def input_files(folder):
    yield from (folder / name for name in INPUTS if (folder / name).is_file())
    yield from sorted((folder / "papers").glob("*.[pP][dD][fF]"))


def bib_entries(path, problems, *, strings=None, parsed=None):
    if parsed is None:
        parsed = parse_bibtex(path.read_text(), source=path.name, strings=strings)
    for key, item in parsed.items():
        entry = item.fields
        if not KEY.fullmatch(key):
            raise ValueError(f"{path.name}: unsupported citation key {key!r}")
        title = entry.get("title", "").strip()
        if not title:
            problems.append(f"{path.name}: unresolved title for {key}")
            continue
        yield {
            "key": key,
            "entry": entry,
            "title": title,
            "ids": list(item.ids),
            "year": author_year(entry),
            "date": entry.get("date", ""),
            "authors": [a.strip() for a in entry.get("author", "").split(" and ") if a.strip()],
            "venue": entry.get("journal") or entry.get("booktitle", ""),
            "abstract": entry.get("abstract", ""),
            "note": entry.get("note", ""),
            "required": path.name == "must_cite.bib",
            "placement": ("intro" if "intro" in entry.get("keywords", "").lower() else "body")
            if path.name == "must_cite.bib"
            else "",
            "source": path.name,
        }


def author_records(folder: Path, lookup, problems):
    """Identifiers require an exact lookup. Never send PDF content to a provider."""
    records = []
    for name in ("must_cite.bib", "references.bib"):
        if (folder / name).exists():
            records.extend(bib_entries(folder / name, problems))
    seen = set()
    for record in records:
        if record["key"] in seen:
            raise ValueError(f"Duplicate BibTeX key {record['key']} across author files.")
        seen.add(record["key"])
    for name in ("must_cite.txt", "references.txt"):
        path = folder / name
        if not path.exists():
            continue
        for line, raw in enumerate(path.read_text().splitlines(), 1):
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            value, where, note = (raw.split("|", 2) + ["", ""])[:3]
            ref = identifier(value)
            if not ref:
                problems.append(f"{name}:{line}: unresolved identifier {value.strip()}")
                continue
            record = next((r for r in records if ref in r["ids"]), None) or lookup(ref)
            if record:
                required = name == "must_cite.txt"
                placement = where.strip() or ("intro" if required else "")
                records.append(
                    dict(
                        record,
                        required=required,
                        placement=placement,
                        source=f"{name}:{line}",
                        note=note.strip(),
                    )
                )
    for path in input_files(folder):
        if path.suffix.lower() != ".pdf":
            continue
        try:
            pdf = PdfReader(path)
            if pdf.is_encrypted or not len(pdf.pages):
                raise ValueError("Unreadable PDF")
            metadata = pdf.metadata or {}
            doi = identifier(str(metadata.get("/doi", metadata.get("/DOI", ""))), "doi")
        except (PdfReadError, ValueError, OSError, KeyError):
            problems.append(f"{path.name}: unreadable or encrypted PDF")
            continue
        matches = [r for r in records if r.get("key") == path.stem or (doi and doi in r["ids"])]
        if len({r["title"] for r in matches}) > 1:
            problems.append(f"{path.name}: ambiguous PDF identity")
            continue
        record = matches[0] if matches else lookup(doi) if doi else None
        if not record or (doi and any(v.startswith("doi:") and v != doi for v in record["ids"])):
            problems.append(f"{path.name}: unresolved PDF. Supply a matching BibTeX key or DOI.")
            continue
        pdf_ids = sorted(set(record["ids"] + ([doi] if doi else [])))
        records.append(dict(record, ids=pdf_ids, source="papers/" + path.name, pdf=path.name))
    return records
