"""Build a first draft from fresh auxiliary files and check the final pass."""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from utils import step_problems

UNRESOLVED = re.compile(
    r"(?:undefined (?:references|citations)|multiply.defined|"
    r"(?:Reference|Citation) .* undefined|Label\(s\) may have changed)",
    re.IGNORECASE,
)


def build_draft(tex_path):
    tex = Path(tex_path).absolute()
    log = tex.with_suffix(".build.log")
    pdf = tex.with_suffix(".pdf")
    pdf.unlink(missing_ok=True)
    env = os.environ.copy()
    for var in ("TEXINPUTS", "BIBINPUTS", "BSTINPUTS"):
        env.pop(var, None)
    # Work outside the source directory so a previous .aux cannot resolve a
    # deleted label. TeX still finds the journal class and relative graphics.
    with tempfile.TemporaryDirectory(dir=tex.parent.parent) as folder, log.open("w") as stream:
        root = Path(folder)

        def run(*args):
            print("$", *args, file=stream)
            try:
                result = subprocess.run(
                    args,
                    check=False,
                    cwd=root,
                    env=env,
                    timeout=60,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    errors="replace",
                )
            except OSError as exc:
                raise ValueError(
                    f"Cannot run {args[0]}. Install TeX Live and check PATH. {exc}"
                ) from exc
            except subprocess.TimeoutExpired as exc:
                raise ValueError(f"{args[0]} timed out after 60 seconds.") from exc
            print(result.stdout, file=stream)
            if result.returncode:
                error = next((s for s in result.stdout.splitlines() if s.startswith("!")), "")
                raise ValueError(f"{args[0]} exited with {result.returncode}. {error}")
            return result.stdout

        engine = (
            "pdflatex",
            "-no-shell-escape",
            "-interaction=nonstopmode",
            "-halt-on-error",
            tex.name,
        )
        try:
            shutil.copytree(
                tex.parent,
                root,
                dirs_exist_ok=True,
                ignore=shutil.ignore_patterns("*.aux", "*.bbl", "*.blg", "*.out", "*.log", "*.toc"),
            )
            run(*engine)
            aux = (root / tex.with_suffix(".aux").name).read_text(errors="replace")
            if r"\bibdata{" in aux and r"\citation{" in aux:
                bib = run("bibtex", tex.stem)
                if "I didn't find a database entry" in bib:
                    raise ValueError("Restore missing keys in references.bib.")
            run(*engine)
            final = run(*engine)
            if UNRESOLVED.search(final):
                raise ValueError(
                    "Check unresolved citations, missing or duplicate labels and rerun."
                )
            (root / pdf.name).replace(pdf)
        except (OSError, ValueError) as exc:
            print(exc, file=stream)
            step_problems.error("write: PDF", f"{exc} See {log}")
            return None
    return str(pdf)
