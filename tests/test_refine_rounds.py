"""A new refine round takes its build files from its input's folder, not from latex_writeup/.

Run from the repository root:  python -m unittest tests.test_refine_rounds
"""

import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import run_steps  # noqa: E402
from utils import step_problems  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def read(path):
    with open(path) as f:
        return f.read()


class BuildFiles(unittest.TestCase):
    def setUp(self):
        step_problems.clear()
        self.root = tempfile.mkdtemp()
        write(os.path.join(self.root, "config.json"), json.dumps({}))
        self.work = run_steps.Work(self.root)
        lw = self.work.latex
        for name, text in [("openjournal.cls", "cls"), ("references.bib", "bib v1"),
                           ("figures/a.pdf", "a v1"), ("raw_draft_paper.tex", "draft"),
                           ("raw_draft_paper.aux", "aux"), ("x_citecheck.md", "report")]:
            write(os.path.join(lw, name), text)
        # Round 1, as refine left it, then fixed by hand: a bib fix and a new figure.
        self.r1 = os.path.join(self.work.refine_dir, "round_1")
        for name, text in [("openjournal.cls", "cls"), ("references.bib", "bib v1 + Anderson1986"),
                           ("figures/a.pdf", "a v1"), ("figures/b.pdf", "b new"),
                           ("final_refined_paper.tex", "refined"), ("final_refined_paperNotes.bib", "gen"),
                           ("final_refined_paper_citecheck.json", "{}")]:
            write(os.path.join(self.r1, name), text)
        self.r2 = os.path.join(self.work.refine_dir, "round_2")

    def test_fixes_in_the_previous_round_carry_over(self):
        run_steps.copy_build_files(self.work, self.r1, self.r2)
        self.assertEqual(read(os.path.join(self.r2, "references.bib")), "bib v1 + Anderson1986")
        self.assertTrue(os.path.exists(os.path.join(self.r2, "figures", "b.pdf")))
        self.assertEqual(step_problems.problems(), [])

    def test_only_build_files_are_copied(self):
        run_steps.copy_build_files(self.work, self.r1, self.r2)
        self.assertEqual(sorted(os.listdir(self.r2)), ["figures", "openjournal.cls", "references.bib"])

    def test_first_round_builds_from_latex_writeup(self):
        run_steps.copy_build_files(self.work, self.work.latex, os.path.join(self.work.refine_dir, "round_x"))
        got = sorted(os.listdir(os.path.join(self.work.refine_dir, "round_x")))
        self.assertEqual(got, ["figures", "openjournal.cls", "references.bib"])
        self.assertEqual(step_problems.problems(), [])

    def test_missing_file_falls_back_to_latex_writeup_with_a_warning(self):
        os.remove(os.path.join(self.r1, "openjournal.cls"))
        run_steps.copy_build_files(self.work, self.r1, self.r2)
        self.assertEqual(read(os.path.join(self.r2, "openjournal.cls")), "cls")
        (p,) = step_problems.problems()
        self.assertEqual(p["level"], "warning")
        self.assertIn("openjournal.cls", p["message"])

    def test_newer_fix_in_latex_writeup_is_flagged(self):
        later = time.time() + 10
        lw_fig = os.path.join(self.work.latex, "figures", "a.pdf")
        write(lw_fig, "a v2, fixed in the wrong place")
        os.utime(lw_fig, (later, later))
        run_steps.copy_build_files(self.work, self.r1, self.r2)
        self.assertEqual(read(os.path.join(self.r2, "figures", "a.pdf")), "a v1")
        (p,) = step_problems.problems()
        self.assertIn("latex_writeup/figures/a.pdf is newer", p["message"])


if __name__ == "__main__":
    unittest.main()
