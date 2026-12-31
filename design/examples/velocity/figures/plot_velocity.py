"""Draw the synthetic example from its log. Run with LOG_PATH OUTPUT_DIRECTORY."""

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
from matplotlib import pyplot as plt


def panel_values(log):
    rows = {}
    for line in log.splitlines():
        if not line.startswith("| Velocity shift |"):
            continue
        _, method, value, unit, sample, error, convention, status = (
            cell.strip() for cell in line.strip("|").split("|")
        )
        if status == "superseded":
            continue
        if unit != "m/s" or convention != "standard error" or (method, sample) in rows:
            raise ValueError(f"Review velocity table row {line}")
        rows[method, sample] = {"sample": sample, "value": value, "uncertainty": error}
    return {
        key: {
            "unit": "m/s",
            "convention": "standard error",
            "points": [rows[method, sample] for sample in samples],
        }
        for key, method, samples in [
            ("a", "Fixed calibration", ["Target", "Comparison"]),
            ("b", "Drift correction", ["Target"]),
        ]
    }


def draw(log, out):
    panels = panel_values(log.read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(2, 1, figsize=(6.6, 3.8), height_ratios=[1.45, 1])
    fig.subplots_adjust(left=0.24, right=0.96, top=0.87, bottom=0.16, hspace=1.0)
    for ax, key, title in zip(axes, panels, ("Fixed calibration", "After drift correction")):
        points = panels[key]["points"]
        ax.set_title(f"({key})  {title}", loc="left", weight="bold", size=11, color="#1c3446")
        ax.set_xlim((6.8, 8.0) if key == "a" else (-0.6, 0.6))
        ax.set_ylim(-0.5, len(points) - 0.5)
        ax.set_yticks(range(len(points)), [p["sample"] for p in reversed(points)])
        ax.spines[:].set_visible(False)
        ax.tick_params(length=0, pad=6, colors="#334e61", labelsize=9)
        ax.grid(axis="x", color="#d8e0e5", linewidth=0.7)
        if key == "b":
            ax.axvline(0, color="#52667a", linewidth=1, linestyle="--")
        for y, point in enumerate(reversed(points)):
            target = point["sample"] == "Target"
            ax.errorbar(
                float(point["value"]),
                y,
                xerr=float(point["uncertainty"]),
                fmt="o" if target else "s",
                color="#006f83" if target else "#a94a20",
                capsize=5,
                capthick=1.6,
                linewidth=2,
                markersize=8,
            )
    axes[1].set_xlabel("Velocity shift (m/s)", labelpad=7)
    fig.savefig(out / "velocity.pdf", metadata={"CreationDate": None})
    plt.close(fig)
    (out / "values.json").write_text(json.dumps(panels, indent=2) + "\n")


if __name__ == "__main__":
    draw(Path(sys.argv[1]), Path(sys.argv[2]))
