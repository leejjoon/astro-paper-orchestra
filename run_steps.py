"""CLI entry point and compatibility imports for existing manuscript scripts."""

import sys
from functools import partial

from pipeline import Workspace as Work
from pipeline import WorkspaceError, drafting, figures, refinement, verification
from pipeline.cli import main, status
from pipeline.figures import load_figures_info, save_figures_info
from pipeline.refinement import copy_build_files
from pipeline.runner import EXIT_STEP_ERRORS, report, run_step
from pipeline.workspace import DEFAULT_CONFIG, REPO_DIR, backup, latest_tex
from pipeline.workspace import require as _require

__all__ = [
    "DEFAULT_CONFIG",
    "EXIT_STEP_ERRORS",
    "REPO_DIR",
    "Work",
    "backup",
    "cmd_add_figure",
    "cmd_citecheck",
    "cmd_citefix",
    "cmd_factcheck",
    "cmd_fulltexts",
    "cmd_init",
    "cmd_literature",
    "cmd_outline",
    "cmd_plotting",
    "cmd_refine",
    "cmd_remove_figure",
    "cmd_status",
    "cmd_summaries",
    "cmd_write",
    "copy_build_files",
    "latest_tex",
    "load_figures_info",
    "main",
    "report",
    "require",
    "run_with_status",
    "save_figures_info",
]


def require(path, hint):
    try:
        _require(path, hint)
    except WorkspaceError as exc:
        raise SystemExit(str(exc)) from exc


def run_with_status(args):
    def invoke(work):
        args.func(args)
        # Legacy callbacks create their own Work instance.
        if args.step in work.load_state():
            work.last_mark = args.step

    return run_step(Work(args.workdir), args.step, invoke, argv=sys.argv[1:])


def _command(operation, args):
    options = vars(args).copy()
    work = Work(options.pop("workdir"))
    for key in ("step", "func", "operation", "log_status"):
        options.pop(key, None)
    return operation(work, **options)


cmd_status = partial(_command, status)
cmd_init = partial(_command, drafting.init)
cmd_outline = partial(_command, drafting.outline)
cmd_literature = partial(_command, drafting.literature)
cmd_write = partial(_command, drafting.write)
cmd_plotting = partial(_command, figures.plotting)
cmd_add_figure = partial(_command, figures.add_figure)
cmd_remove_figure = partial(_command, figures.remove_figure)
cmd_refine = partial(_command, refinement.refine)
cmd_factcheck = partial(_command, verification.factcheck)
cmd_summaries = partial(_command, verification.summaries)
cmd_fulltexts = partial(_command, verification.fulltexts)
cmd_citecheck = partial(_command, verification.citecheck)
cmd_citefix = partial(_command, verification.citefix)


if __name__ == "__main__":
    sys.exit(main())
