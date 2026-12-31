"""Offline bibliographic parsing shared by library ingestion and manuscript readers."""

import re
from collections import Counter
from dataclasses import dataclass
from urllib.parse import unquote

from bibtexparser.bibdatabase import COMMON_STRINGS, UndefinedString
from bibtexparser.bparser import BibTexParser


_ARXIV = re.compile(
    r"(?P<work>[0-9]{2}(?:0[1-9]|1[0-2])\.[0-9]{4,5}|[a-z][a-z.-]*/[0-9]{7})"
    r"(?:v[1-9][0-9]*)?", re.I | re.ASCII,
)


def arxiv_doi(doi):
    """Keep the version for a download, even though library matching is work-level."""
    prefix = "10.48550/arxiv."
    if doi.lower().startswith(prefix) and _ARXIV.fullmatch(doi[len(prefix):]):
        return doi[len(prefix):]
    return None


def doi_value(value, *, corpus=False):
    """Retain TeX-escaped underscores only in historical corpus filenames."""
    doi = re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "", value.strip(), flags=re.I)
    original = doi
    doi = doi.replace(r"\_", "_")
    if not re.fullmatch(r"10\.[0-9]{4,9}/[^\s?#\\{}]+", doi):
        return None
    if re.search(r"10\.[0-9]{4,9}/", doi[1:]):
        return None
    if doi.startswith("10.48550/") and not arxiv_doi(doi):
        return None
    return original if corpus else doi


def identifier(value, scheme=None):
    """Canonical library key. Never extract an identifier from unrelated prose."""
    value = value.strip()
    if scheme in (None, "doi") and (doi := doi_value(value)):
        return "doi:" + doi.lower()
    if scheme in (None, "arxiv"):
        raw = re.sub(r"^(?:arxiv:\s*|https?://arxiv\.org/abs/)", "", value, flags=re.I)
        if match := _ARXIV.fullmatch(raw):
            return "arxiv:" + match["work"]
    if scheme in (None, "ads"):
        url = re.fullmatch(
            r"https?://(?:(?:ui\.)?adsabs\.harvard\.edu|cdsads\.u-strasbg\.fr)"
            r"/#?abs/([^/?#]+)(?:/abstract)?/?",
            value, re.I,
        )
        raw = unquote(url[1]) if url else re.sub(r"^ads:\s*", "", value, flags=re.I)
        if re.fullmatch(r"[0-9]{4}[A-Za-z0-9.&+-]{15}", raw):
            return "ads:" + raw
    return None


@dataclass(frozen=True)
class BibEntry:
    fields: dict
    text: str
    ids: tuple[str, ...]


def compatible_ids(left, right=()):
    """One work per scheme, including an arXiv DOI's embedded work ID."""
    ids = {}
    for ref in (*left, *right):
        scheme, value = ref.split(":", 1)
        if ids.setdefault(scheme, value) != value:
            return False
    preprint = arxiv_doi(ids.get("doi", ""))
    return not (preprint and "arxiv" in ids) or (
        identifier(preprint).lower() == "arxiv:" + ids["arxiv"].lower()
    )


def _entry_ids(entry):
    ids = {}
    for field, scheme in (("doi", "doi"), ("bibcode", "ads"), ("adsurl", "ads"), ("eprint", "arxiv")):
        value = entry.get(field)
        if not value:
            continue
        if field == "eprint":
            archive = (entry.get("archiveprefix") or entry.get("eprinttype") or "").strip()
            if archive and archive.lower() != "arxiv":
                continue
            # An untyped eprint can belong to another archive (e.g. HAL).
            # Still validate malformed arXiv IDs, including invalid versions.
            if not archive and not re.match(
                r"(?:arxiv\b|https?://arxiv\.org/|\d{4}\.|[a-z][a-z.-]*/\d)", value.strip(), re.I
            ):
                continue
        ref = identifier(value, scheme)
        if not ref or ids.setdefault(scheme, ref) != ref:
            raise ValueError(f"Invalid or conflicting {field} for {entry['ID']}")
    if not compatible_ids(ids.values()):
        raise ValueError(f"Conflicting arXiv identifiers for {entry['ID']}")
    return tuple(sorted(ids.values()))


def parse_bibtex(raw, *, source="references.bib", strings=None, strict=True):
    """Return unique, unambiguous records. Ingestion reports invalid inputs to the author.

    Manuscript readers omit ambiguous keys instead of picking the last duplicate.
    Keep source slices for legacy export and the hash of identifier-free entries.
    """
    parser = BibTexParser(ignore_nonstandard_types=False, common_strings=True)
    # bibtexparser 1.x exposes values but no source spans. Record top-level
    # boundaries from its grammar, including comments and string definitions.
    expr = parser._expr
    expr.main_expression.parseWithTabs()
    starts, positions = [], []
    expr.entry.addParseAction(lambda s, loc, tokens: positions.append(loc))
    for part in (expr.entry, expr.string_def, expr.preamble_decl, expr.implicit_comment, expr.explicit_comment):
        part.addParseAction(lambda s, loc, tokens: starts.append(loc))
    raw = raw.removeprefix("\ufeff")
    try:
        db = parser.parse(raw)
    except (UndefinedString, expr.ParseException) as exc:
        if not strict:
            return {}
        raise ValueError(f"{source}: invalid BibTeX or undefined BibTeX string {exc}") from exc
    if (not db.entries and "@" in raw) or any(
        comment.lstrip().startswith("@") for comment in db.comments
    ):
        if not strict:
            return {}
        raise ValueError(f"{source}: malformed BibTeX entry")
    if strings is not None:
        strings.update((k, v) for k, v in db.strings.items() if COMMON_STRINGS.get(k) != v)
    counts = Counter(entry["ID"] for entry in db.entries)
    spans = dict(zip(starts, starts[1:] + [len(raw)]))
    result = {}
    for entry, start in zip(db.entries, positions, strict=True):
        key = entry["ID"]
        if counts[key] > 1:
            if strict:
                raise ValueError(f"{source}: duplicate BibTeX key {key}")
            continue
        try:
            ids = _entry_ids(entry)
        except ValueError as exc:
            if strict:
                raise ValueError(f"{source}: {exc}") from exc
            continue
        result[key] = BibEntry(entry, raw[start:spans[start]].strip(), ids)
    return result
