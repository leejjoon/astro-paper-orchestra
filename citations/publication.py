"""Resolve publication fields while retaining the author's record and catalog observation."""

import re
from datetime import date

MONTHS = {
    spelling: index
    for index, name in enumerate((
        "january", "february", "march", "april", "may", "june",
        "july", "august", "september", "october", "november", "december",
    ), 1)
    for spelling in (name, name[:3], str(index), f"{index:02d}")
}
MONTHS["sept"] = 9


def author_year(entry):
    return entry.get("year") or entry.get("date", "")[:4]


def resolve_publication(paper):
    """Refresh effective fields before matching and again before selection."""
    entry = paper.get("entry") or {}
    catalog = paper.get("catalog_publication", {})
    explicit = entry.get("date", "")
    supplied = author_year(entry)
    year = supplied
    fallback = catalog.get("date", "")
    sources = {}
    if year:
        sources["year"] = "entry.year" if entry.get("year") else "entry.date"
    else:
        year = catalog.get("year") or fallback[:4]
        if year:
            sources["year"] = "catalog.year" if catalog.get("year") else "catalog.date"
    # Online publication may precede the print issue. Only borrow a month
    # for a matching author year, never in place of a print month.
    if "month" in entry:
        sources["month"] = "entry.month"
    elif not supplied or (
        (not explicit or explicit == year) and fallback.startswith(year + "-")
    ):
        explicit = fallback
        if explicit:
            sources["date"] = "catalog.date"
    if explicit:
        sources.setdefault("date", "entry.date")
        if len(explicit) >= 7:
            sources.setdefault("month", sources["date"])
    paper.update(year=year, date=explicit, publication_sources=sources)


def publication_issue(paper, cutoff):
    """Check the supplied date components without rewriting the author's BibTeX."""
    year = paper["year"]
    explicit = paper.get("date", "")
    entry = paper.get("entry") or {}
    month = None
    if "month" in entry:
        token = entry["month"].strip().casefold()
        month = MONTHS.get(token.removesuffix(".") if token[:1].isalpha() else token)
        if month is None:
            return "invalid publication month"
    if explicit:
        match = re.fullmatch(r"([0-9]{4})(?:-([0-9]{2})(?:-([0-9]{2}))?)?", explicit)
        if not match:
            return "invalid publication date"
        explicit_year, explicit_month, day = match.groups()
        try:
            parsed = date(int(explicit_year), int(explicit_month or 1), int(day or 1))
        except ValueError:
            return "invalid publication date"
        if explicit_year != year or (explicit_month and month and month != parsed.month):
            return "conflicting publication dates"
        if explicit_month:
            month = parsed.month
    if not year:
        return "missing publication date"
    if not re.fullmatch(r"[0-9]{4}", year) or year == "0000":
        return "invalid publication year"
    if year == cutoff[:4] and month is None:
        return "unknown publication month in cutoff year"
    if year > cutoff[:4] or (month and f"{year}-{month:02d}" >= cutoff):
        return "cutoff conflict"
    return None
