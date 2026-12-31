"""Compare separate and combined numerical review with the same saved citation verdicts."""

import argparse
import json
import sys
from pathlib import Path

from utils.factcheck import check


def check_units():
    """Optional cross-check. Astropy is only used by this evaluation."""
    from math import isclose

    import astropy
    import astropy.units as u

    from utils.factcheck import observations
    from utils.physical import SCALES, scaled

    units = {name: u.Unit(name) for name in SCALES if name != "ppm"}
    units["ppm"] = u.Unit(1e-6 * u.one)
    compatible = incompatible = 0
    for name, unit in units.items():
        obs, = observations({"log": f"-2.40 ± 0.08 {name}"})
        assert obs.unit == name and obs.negative
        for dest, target in units.items():
            if not unit.is_equivalent(target):
                assert SCALES[name][0] != SCALES[dest][0]
                incompatible += 1
                continue
            for value in (-obs.magnitude, obs.uncertainty):
                dimension, base = scaled(value, name)
                assert dimension == SCALES[dest][0]
                actual = float(base.scaleb(-SCALES[dest][1]))
                assert isclose(actual, unit.to(target, float(value)), rel_tol=1e-14)
            compatible += 1
    print("Astropy", astropy.__version__, "compatible", compatible, "incompatible", incompatible)


def check_outlines(benchmarks):
    from benchmarks.outline.cases import CASES

    from methods.plan_validation import search_concepts, text_issue

    fields = 0
    for name in ("outline", "band", "kinematics", "continuum", "timing", "variability"):
        plan = json.loads((benchmarks / "tests/fixtures" / f"{name}.json").read_text())
        for term in search_concepts(plan):
            assert not text_issue(term, search=True, cutoff="2026-10"), name
            fields += 1
    print("Accepted saved search fields", fields)
    for case, draft, expected in (
        ("velocity", "-2400 m/s for Cross correlation", None),
        ("velocity", "-2400 m/s for Line centroid", "Method"),
        ("velocity", "+2400 m/s for Cross correlation", "Sign"),
        ("velocity", "Velocity offset for Line centroid = +1.20 km/s.", None),
        ("limit", "Flux density upper limit for Aperture photometry = 0.35 mJy.", None),
        ("limit", "<350 uJy", None),
        ("limit", "350 uJy", "Limit"),
        ("limit", "<350 m/s", "Value"),
    ):
        findings = check(draft, {"experimental_log.md": CASES[case].log}, detailed=True)
        if expected:
            assert len(findings) == 1 and findings[0]["issue"].startswith(expected), (draft, findings)
        else:
            assert not findings, (draft, findings)
    print("Velocity and upper-limit controls passed")


def review_values(files, report):
    from benchmarks.__main__ import fingerprint

    from citations.bibliography import bib_identities, corpus_doc_id
    from citations.evidence import annotate_verbatim
    from citations.manuscript import cite_occurrences
    from pipeline.draft_review import match_citations, review_measurements

    if report["inputs_sha256"] != fingerprint(files):
        raise ValueError("Saved verification inputs changed")
    sources = {key: files[key] for key in ("idea.md", "experimental_log.md")}
    text = files["draft.tex"]
    numbers = check(text, sources, detailed=True)
    identities = bib_identities(files["references.bib"])
    citations = match_citations(cite_occurrences(text), report["citecheck"], identities, [])
    # Recreate the adapter's p1, p2, ... nodes for each synthetic paper.
    # Refresh only the local quote comparison, leaving saved verdicts intact.
    nodes = {
        (corpus_doc_id(identities[key].bibcode), f"p{i}"): body
        for key, sections in json.loads(files["papers.json"]).items()
        for i, (_, body) in enumerate(sections, 1)
    }
    for row in citations:
        row["evidence"] = [dict(q) for q in row["evidence"]]
        for quote in row["evidence"]:
            annotate_verbatim(quote, nodes.get((row["doc_id"], quote["node_id"])))
    warnings, literature = review_measurements(text, numbers, citations)
    return check(text, sources), warnings, literature


def check_synthesis(run, synthesis):
    """Count evidence pointers on separately generated openings without applying fixed-case labels."""
    from adapters.verification import jobs

    drafts = total = warnings = pointers = 0
    for topic, cases in jobs(synthesis).items():
        if not topic.endswith("-synthesis"):
            continue
        for name, files in cases.items():
            report = json.loads((run / topic / f"{name}.json").read_text())
            numbers, pending, _ = review_values(files, report)
            drafts += 1
            total += len(numbers)
            warnings += len(pending)
            pointers += sum(bool(row.get("matching_nodes")) for row in pending)
    print("Synthesis drafts", drafts, "findings", total, "warnings", warnings, "with pointers", pointers)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("benchmarks", type=Path)
    parser.add_argument("run", type=Path, nargs="?")
    parser.add_argument("--synthesis", type=Path, help="Saved synthesis directory for the optional pilot")
    parser.add_argument("--astropy", action="store_true")
    args = parser.parse_args()
    if args.synthesis and not args.run:
        parser.error("--synthesis requires the saved verification run")
    sys.path.insert(0, str(args.benchmarks.resolve()))
    check_outlines(args.benchmarks)
    if args.astropy:
        check_units()
    if args.run is None:
        return
    from benchmarks.verification.suite import CONTROLS, TRIALS, VerificationSuite

    suite = VerificationSuite()
    baseline, combined = {}, {}
    quoted = 0
    for case in suite.cases():
        files = suite.inputs(case)
        study = CONTROLS[case][0] if case in CONTROLS else TRIALS[case].study
        report = json.loads((args.run / study / f"{case}.json").read_text())
        # Never replace a saved verdict or use the scorer's target for routing.
        numbers, warnings, literature = review_values(files, report)
        baseline[case] = suite.evaluate(case, {**report, "factcheck": numbers})
        combined[case] = suite.evaluate(case, {**report, "factcheck": warnings})
        quoted += len(literature)
    print("Independent checks")
    summarize(baseline)
    print("Combined review, quoted literature values", quoted)
    summarize(combined)
    print("Regressions", [k for k in baseline if baseline[k]["strict"] and not combined[k]["strict"]])
    if args.synthesis:
        check_synthesis(args.run, args.synthesis)


def summarize(results):
    from benchmarks.verification.suite import CONTROLS, compare

    summary = compare(results)
    print("Strict passes", sum(r["strict"] for r in results.values()), "/", len(results))
    print("Strict failures", {k: [c for c, ok in v["checks"].items() if not ok]
                              for k, v in results.items() if not v["strict"]})
    print("Paired counts", dict(summary["counts"]))
    for kind in ("fact", "cite", "either"):
        print(kind, [k for k, v in summary["pairs"].items() if v[kind]])
    print("Missed by both", [k for k, v in summary["pairs"].items() if not v["either"]])
    print("Controls", {k: results[k]["checks"]["decision"] for k in CONTROLS})


if __name__ == "__main__":
    main()
