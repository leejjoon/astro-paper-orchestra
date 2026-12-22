"""Status logging and failure handling for one model step."""

import datetime
import json
import os
import os.path as osp
import time

from .workspace import Workspace, WorkspaceError

EXIT_STEP_ERRORS = 3  # the step finished, but a sub-step failed (see its status file)


def report(t0: float, outputs):
    from utils import step_problems

    print(f"\n>> Done in {time.time() - t0:.0f}s. Review these files:")
    for p in outputs:
        flag = "" if osp.exists(p) else "   (missing!)"
        print(f"   {p}{flag}")
    for p in outputs:
        if not osp.exists(p):
            step_problems.error("outputs", f"expected output not written: {p}")


def run_step(work: Workspace, step: str, operation, *, argv=(), **options) -> int:
    """Run one model operation, record status and return its CLI exit code."""
    from utils import step_problems

    step_problems.clear()
    work.last_mark = None
    work.load_config()  # a mistyped --workdir stops here, before logs/ is created
    logs = osp.join(work.root, "logs")
    os.makedirs(logs, exist_ok=True)
    started = datetime.datetime.now()
    status_path = osp.join(logs, f"{started.strftime('%Y%m%d_%H%M%S')}_{step}.status.json")
    if osp.exists(status_path):
        status_path = osp.join(logs, f"{started.strftime('%Y%m%d_%H%M%S_%f')}_{step}.status.json")
    status = {
        "step": step,
        "argv": list(argv),
        "started": started.isoformat(timespec="seconds"),
        "status": "running",
    }

    def write_status():
        with open(status_path, "w") as f:
            json.dump(status, f, indent=2)

    write_status()
    outcome, detail = "crashed", None
    try:
        operation(work, **options)
        outcome = "ok"
    except WorkspaceError as e:
        outcome, detail = "aborted", str(e)
        raise
    except SystemExit as e:  # require() and other deliberate stops
        outcome = "ok" if e.code in (None, 0) else "aborted"
        detail = None if outcome == "ok" else str(e.code)
        raise
    except BaseException as e:
        detail = f"{type(e).__name__}: {e}"
        raise
    finally:
        errors, warnings = step_problems.count("error"), step_problems.count("warning")
        if outcome == "ok" and errors:
            outcome = "failed"
        finished = datetime.datetime.now()
        status.update(
            {
                "finished": finished.isoformat(timespec="seconds"),
                "seconds": round((finished - started).total_seconds()),
                "status": outcome,
                "detail": detail,
                "errors": errors,
                "warnings": warnings,
                "problems": step_problems.grouped(),
            }
        )
        write_status()
        if work.last_mark:
            state = work.load_state()
            if work.last_mark in state:
                state[work.last_mark].update(
                    errors=errors, warnings=warnings, status_file=osp.relpath(status_path, work.root)
                )
                with open(work.state_path, "w") as f:
                    json.dump(state, f, indent=2)
        rel = osp.relpath(status_path, work.root)
        if outcome == "ok":
            print(f"\n>> {step}: ok ({warnings} warnings). Status: {rel}")
        else:
            print(
                f"\n{'=' * 70}\n{step.upper()} {outcome.upper()}: {errors} error(s), "
                f"{warnings} warning(s){'; ' + detail if detail else ''}"
            )
            for g in step_problems.grouped():
                print(f"  [{g['level']}] {g['where']} (x{g['count']}): {g['examples'][0][:150]}")
            print(f"Status: {rel}\n{'=' * 70}")
    return EXIT_STEP_ERRORS if errors else 0
