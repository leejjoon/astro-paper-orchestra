"""Generated date and identity checks using the offline research workflow."""

import json
import shutil
import tempfile
import unittest
from contextlib import ExitStack, contextmanager, redirect_stdout
from datetime import date
from pathlib import Path
from unittest.mock import patch

from hypothesis import given, settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, precondition, rule

from methods.literature_inputs import identifier
from pipeline import Workspace, drafting
from pipeline.research import read_json, reading_list, research, selection

EXAMPLE = Path(__file__).resolve().parents[1] / "design/examples/literature"
MONTHS = "January February March April May June July August September October November December".split()


@contextmanager
def workspace(cutoff, candidates):
    with tempfile.TemporaryDirectory() as root, redirect_stdout(None), patch(
        "requests.sessions.Session.request", side_effect=AssertionError("network")
    ):
        work = Workspace(root)
        drafting.init(work, materials=EXAMPLE / "raw_materials", cutoff=cutoff)
        shutil.copy(EXAMPLE / "outline.json", work.outline)
        catalog = Path(root) / "catalog.json"
        pages = {"instrumental drift": candidates, "stellar variability": []}
        catalog.write_text(json.dumps({"search": pages}))
        yield work, catalog


def decisions(work):
    papers = read_json(reading_list(work))["papers"]
    fields = ("eligible", "policy", "decision_reason", "issues", "ids", "aliases", "year", "date")
    return (
        {key: {field: p[field] for field in fields} for key, p in papers.items()},
        selection(work),
        work.library_bib(),
    )


def check_reviews(work):
    before = decisions(work)
    for _ in range(2):
        research(work, review=True)
        assert decisions(work) == before


class LiteratureProperties(unittest.TestCase):
    @settings(max_examples=30, deadline=None, print_blob=True)
    @given(
        year=st.integers(2000, 2030),
        month=st.integers(1, 12),
        offset=st.sampled_from([0, -1, 1]),
        cutoff_month=st.integers(1, 12),
        spelling=st.sampled_from(["numeric", "short", "long"]),
    )
    def test_exclusive_cutoff(self, year, month, offset, cutoff_month, spelling):
        # Compare calendar dates independently of the application's string parser.
        cutoff = date(year + offset, cutoff_month, 1)
        published = date(year, month, 1)
        name = MONTHS[month - 1]
        token = {"numeric": f"{month:02}", "short": name[:3], "long": name}[spelling]
        earlier = published < cutoff
        other = month % 12 + 1
        # BibTeX fields, catalog year and date, expected eligibility.
        cases = {
            "Month": (f"year={year}, month={{{token}}}", year, f"{year}-{other:02}", earlier),
            "Date": (f"date={{{published}}}", year + 1, f"{year + 1}-01", earlier),
            "Fallback": (f"year={year}", year, str(published), earlier),
            "Catalog": ("", year, str(published), earlier),
            "YearOnly": (f"year={year}", year + 1, f"{year + 1}-01", year < cutoff.year),
            "Boundary": (f"date={{{cutoff}}}", year, str(published), False),
            "MonthConflict": (f"month={other}, date={{{published}}}", year, str(published), False),
            "YearConflict": (f"year={year + 1}, date={{{published}}}", year, str(published), False),
            "CatalogConflict": ("", year + 1, str(published), False),
            "BadMonth": (f"year={year}, month=13", year, str(published), False),
            "BadDate": (f"date={{{year}-02-30}}", year, str(published), False),
        }
        candidates, entries = [], []
        for key, (fields, catalog_year, catalog_date, _) in cases.items():
            doi = f"10.0000/{key.lower()}"
            candidates.append({
                "title": f"Study {key}", "doi": doi, "year": catalog_year,
                "publicationDate": catalog_date,
            })
            entries.append(f"@article{{{key}, title={{Study {key}}}, doi={{{doi}}}, {fields}}}\n")
        with workspace(cutoff.strftime("%Y-%m"), candidates) as (work, catalog):
            bib = Path(work.materials) / "references.bib"
            bib.write_text(bib.read_text() + "".join(entries))
            research(work, frozen=catalog)
            expected = {key for key, (_, _, _, eligible) in cases.items() if eligible}
            self.assertEqual(selection(work).keys() & cases.keys(), expected)
            papers = read_json(reading_list(work))["papers"]
            self.assertLessEqual(cases.keys(), papers.keys())
            for key in ("MonthConflict", "YearConflict", "CatalogConflict"):
                self.assertIn("conflicting publication dates", papers[key]["issues"])
            self.assertIn("cutoff conflict", papers["Boundary"]["issues"])
            check_reviews(work)

    @given(
        number=st.integers(10000, 99999),
        version=st.integers(1, 20),
        prefix=st.booleans(),
    )
    def test_identifier_normalization(self, number, version, prefix):
        doi = f"10.1234/Ab.C-{number}"
        ads = f"2020ApJ...900{number}A"
        for raw, canonical in [
            (("https://doi.org/" if prefix else "DOI: ") + doi, "doi:" + doi.lower()),
            (("ADS: " if prefix else "") + ads, "ads:" + ads),
            (f"https://arxiv.org/abs/2401.{number}v{version}", f"arxiv:2401.{number}"),
            (f"arXiv:astro-ph/99{number}v{version}", f"arxiv:astro-ph/99{number}"),
        ]:
            normalized = identifier(f" {raw} ")
            self.assertEqual(normalized, canonical)
            self.assertEqual(identifier(normalized), normalized)


class TitleMatchHistory(RuleBasedStateMachine):
    """A title-only author entry may gain a DOI only from a compatible year."""

    def __init__(self):
        super().__init__()
        self.stack = ExitStack()

    def teardown(self):
        self.stack.close()

    def edit(self, year):
        self.year = year
        field = "" if year is None else f", year={year}"
        self.bib.write_text(f"@article{{Control, title={{Drift study}}{field}}}\n")

    @initialize(candidate=st.integers(2000, 2024), original=st.sampled_from([0, 1, None]))
    def start(self, candidate, original):
        self.candidate = candidate
        self.doi = f"10.0000/drift-{candidate}"
        page = [{"title": "Drift study", "year": candidate, "doi": self.doi}]
        self.work, self.catalog = self.stack.enter_context(workspace("2026-01", page))
        self.bib = Path(self.work.materials) / "references.bib"
        self.edit(None if original is None else candidate + original)
        research(self.work, mode="library-only", frozen=self.catalog)
        self.bound = False

    @precondition(lambda self: not self.bound)
    @rule(change=st.sampled_from(["different", "correct", "remove"]))
    def edit_and_discover(self, change):
        if change == "different":
            self.edit(self.candidate + 1)
        elif change == "correct":
            self.edit(self.candidate)
        else:
            self.edit(None)
        self.rediscover()

    @precondition(lambda self: self.bound and self.year is None)
    @rule()
    def confirm_inferred_year(self):
        self.edit(self.candidate)
        research(self.work, review=True)
        self.check_binding()

    @rule()
    def rediscover(self):
        research(self.work, mode="assisted", frozen=self.catalog)
        self.bound = self.year in (None, self.candidate)
        self.check_binding()

    def check_binding(self):
        paper = read_json(reading_list(self.work))["papers"]["Control"]
        expected = ["doi:" + self.doi] if self.bound else []
        assert paper["ids"] == expected, (paper["ids"], expected)
        assert ("ambiguous identity" in paper["issues"]) == (not self.bound)
        allowed = selection(self.work)
        assert ("Control" in allowed) == self.bound
        if self.bound:
            assert allowed["Control"]["year"] == self.candidate
        check_reviews(self.work)

    @rule()
    def review(self):
        check_reviews(self.work)


TestTitleMatches = TitleMatchHistory.TestCase
TestTitleMatches.settings = settings(
    max_examples=20, stateful_step_count=5, deadline=None, print_blob=True
)


class MinimizedHistories(unittest.TestCase):
    def test_edited_year_before_discovery(self):
        state = TitleMatchHistory()
        self.addCleanup(state.teardown)
        state.start(candidate=2000, original=0)
        state.edit_and_discover(change="different")

    def test_remove_then_confirm_year(self):
        state = TitleMatchHistory()
        self.addCleanup(state.teardown)
        state.start(candidate=2000, original=0)
        state.edit_and_discover(change="remove")
        state.confirm_inferred_year()
