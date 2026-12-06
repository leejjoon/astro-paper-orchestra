"""Problems met while a pipeline step runs.

error:   a sub-step produced no result (an HTTP 413 from the formatting review, a review that
         failed, a figure that was not generated). The step's output is incomplete.
warning: a sub-step fell back to something weaker (a lookup that failed, generated BibTeX
         instead of ADS's) and the step still produced its output.

run_steps.py writes the list to the step's status file and exits non-zero when any error was
recorded. Agents call error()/warning() where they used to print and carry on; both are
thread-safe, since literature and plotting record from worker threads.
"""

import threading

_lock = threading.Lock()
_problems = []


def error(where: str, message) -> None:
    _add("error", where, message)


def warning(where: str, message) -> None:
    _add("warning", where, message)


def _add(level: str, where: str, message) -> None:
    text = str(message).strip().replace("\n", " ")
    if isinstance(message, BaseException):
        # SDK errors often leave the status out of str(e) (openai: "Request body exceeds ...").
        status = getattr(message, "status_code", None) or getattr(message, "code", None)
        prefix = f"HTTP {status}: " if isinstance(status, int) and 100 <= status < 600 else ""
        text = f"{prefix}{type(message).__name__}: {text}"
    text = text[:500]
    with _lock:
        _problems.append({"level": level, "where": where, "message": text})
    print(f" !! {level.upper()} [{where}]: {text}", flush=True)


def problems() -> list:
    with _lock:
        return list(_problems)


def count(level: str) -> int:
    with _lock:
        return sum(p["level"] == level for p in _problems)


def clear() -> None:
    with _lock:
        _problems.clear()


def grouped(examples: int = 3) -> list:
    """One entry per (level, where): its count and the first few messages, errors first."""
    groups = {}
    for p in problems():
        g = groups.setdefault((p["level"], p["where"]), {"level": p["level"], "where": p["where"],
                                                         "count": 0, "examples": []})
        g["count"] += 1
        if len(g["examples"]) < examples:
            g["examples"].append(p["message"])
    return sorted(groups.values(), key=lambda g: (g["level"] != "error", g["where"]))
