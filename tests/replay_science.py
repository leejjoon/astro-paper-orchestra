"""Compare the local numerical checker with fixed, privately saved citation verdicts."""

import argparse
import json
import sys
from pathlib import Path

from utils.factcheck import check


def check_units():
    """Optional cross-check. Astropy is only used by this evaluation."""
    import astropy
    import astropy.units as u
    from math import isclose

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("benchmarks", type=Path)
    parser.add_argument("run", type=Path, nargs="?")
    parser.add_argument("--astropy", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, str(args.benchmarks.resolve()))
    check_outlines(args.benchmarks)
    if args.astropy:
        check_units()
    if args.run is None:
        return
    from benchmarks.verification.suite import CONTROLS, TRIALS, VerificationSuite, compare

    suite = VerificationSuite()
    results = {}
    for case in suite.cases():
        files = suite.inputs(case)
        study = CONTROLS[case][0] if case in CONTROLS else TRIALS[case].study
        report = json.loads((args.run / study / f"{case}.json").read_text())
        sources = {key: files[key] for key in ("idea.md", "experimental_log.md")}
        report["factcheck"] = check(files["draft.tex"], sources)
        results[case] = suite.evaluate(case, report)
    summary = compare(results)
    print("Strict passes", sum(r["strict"] for r in results.values()), "/", len(results))
    print("Paired counts", dict(summary["counts"]))
    for kind in ("fact", "cite", "either"):
        print(kind, [k for k, v in summary["pairs"].items() if v[kind]])
    print("Missed by both", [k for k, v in summary["pairs"].items() if not v["either"]])
    print("Controls", {k: results[k]["checks"]["decision"] for k in CONTROLS})


if __name__ == "__main__":
    main()
