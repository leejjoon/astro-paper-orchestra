"""Workspace layout, configuration, state and manuscript history."""

import datetime
import filecmp
import json
import os
import os.path as osp
import shutil

REPO_DIR = osp.dirname(osp.dirname(osp.abspath(__file__)))

DEFAULT_CONFIG = {
    "idea_filename": "idea.md",
    "experimental_log_filename": "experimental_log.md",
    "research_cutoff": None,  # YYYY-MM; set at init
    "writer_model": "google/gemini-3.1-pro-preview",
    "reflection_model": "google/gemini-3.1-pro-preview",
    # refine's peer and formatting reviews; None = the reflection model, which then
    # reviews its own revisions. Use another family (e.g. openai/gpt-5.5; Anthropic models
    # refused a whole paper through BizRouter with finish_reason=content_filter).
    "review_model": None,
    # papertrail inbox: ask before converting more than this many papers in one go
    "convert_ask_above": 30,
    "plotting_model": "google/gemini-3.1-pro-preview",
    "image_model": "google/gemini-3-pro-image",
    "plotting_max_critic_rounds": 3,
    "literature_max_workers": 3,
}


class WorkspaceError(ValueError):
    """A missing input or invalid workspace option."""


class Workspace:
    """Paths inside a work directory (same layout as the original pipeline)."""

    def __init__(self, workdir: str):
        self.root = osp.abspath(workdir)
        self.last_mark = None
        self.config_path = osp.join(self.root, "config.json")
        self.state_path = osp.join(self.root, "state.json")
        self.materials = osp.join(self.root, "raw_materials")
        self.latex = osp.join(self.root, "latex_writeup")
        self.figures = osp.join(self.latex, "figures")
        self.figures_info = osp.join(self.figures, "info.json")
        self.template = osp.join(self.latex, "template.tex")
        self.template_skeleton = osp.join(self.latex, "template_skeleton.tex")
        self.guidelines = osp.join(self.latex, "guidelines.md")
        self.outline = osp.join(self.root, "outline.json")
        self.lit_dir = osp.join(self.root, "literature_agent_output")
        self.lit_outline = osp.join(self.lit_dir, "outline_v1.json")
        self.citation_map = osp.join(self.lit_dir, "citation_map.json")
        self.plot_dir = osp.join(self.root, "plotting_output")
        self.plot_results = osp.join(self.plot_dir, "plotting_results.json")
        self.draft = osp.join(self.latex, "raw_draft_paper.tex")
        self.refine_dir = osp.join(self.root, "refine")
        self.history = osp.join(self.root, "history")

    # config / state -------------------------------------------------------
    def load_config(self) -> dict:
        if not osp.exists(self.config_path):
            raise WorkspaceError(f"No config at {self.config_path}. Run `init` first.")
        with open(self.config_path) as f:
            cfg = dict(DEFAULT_CONFIG)
            cfg.update(json.load(f))
        return cfg

    def load_state(self) -> dict:
        if osp.exists(self.state_path):
            with open(self.state_path) as f:
                return json.load(f)
        return {}

    def mark(self, step: str, **info):
        self.last_mark = step
        state = self.load_state()
        state[step] = {"finished": datetime.datetime.now().isoformat(timespec="seconds"), **info}
        with open(self.state_path, "w") as f:
            json.dump(state, f, indent=2)

    @property
    def idea(self):
        return osp.join(self.materials, self.load_config()["idea_filename"])

    @property
    def log(self):
        return osp.join(self.materials, self.load_config()["experimental_log_filename"])

    def refine_rounds(self):
        if not osp.isdir(self.refine_dir):
            return []
        rounds = [d for d in os.listdir(self.refine_dir) if d.startswith("round_")]
        return sorted(rounds, key=lambda d: int(d.split("_")[1]))

    def last_round_number(self):
        """Never reuse the number of a round superseded by a fresh write."""
        rounds = self.refine_rounds()
        last = int(rounds[-1].split("_")[1]) if rounds else 0
        return max(last, self.load_state().get("write", {}).get("previous_round", 0))

    @classmethod
    def open(cls, workdir):
        work = cls(workdir)
        work.load_config()
        return work

    @property
    def config(self):
        return self.load_config()

    def input_template(self):
        """Read author edits until literature generates its first filled template."""
        state = self.load_state()
        if "literature" in state or not osp.exists(self.template):
            return self.template_skeleton
        # Some existing workspaces edit only the skeleton after initialization.
        original = state.get("init", {}).get("template")
        if original:
            source = osp.join(original, "template.tex")
            if osp.isfile(source) and filecmp.cmp(source, self.template, shallow=False):
                return self.template_skeleton
        return self.template

    def latest_draft(self):
        return latest_tex(self)

    def backup(self, step, paths):
        backup(self, step, paths)

    def corpus_root(self, override=None):
        root = osp.abspath(override or self.config.get("refs_corpus") or "")
        require(
            osp.join(root, "data", "kb.sqlite"),
            "No papertrail corpus index; pass --corpus or set refs_corpus in config.json.",
        )
        return root

    def library_bib(self):
        path = osp.join(self.lit_dir, "references.bib")
        if not osp.exists(path):
            path = osp.join(self.latex, "references.bib")
        with open(path, encoding="utf-8") as f:
            return f.read()


def backup(work: Workspace, step: str, paths):
    """Copy existing outputs of a step to history/<step>_<timestamp>/ before overwriting."""
    existing = [p for p in paths if osp.exists(p)]
    if not existing:
        return
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = osp.join(work.history, f"{step}_{stamp}")
    if osp.exists(dest):
        dest += datetime.datetime.now().strftime("_%f")
    os.makedirs(dest)
    for p in existing:
        relative = osp.relpath(p, work.root)
        if relative.startswith(os.pardir + os.sep):
            # --tex can name a file outside this workspace.
            relative = osp.join("external", osp.basename(p))
        target = osp.join(dest, relative)
        os.makedirs(osp.dirname(target), exist_ok=True)
        if osp.isdir(p):
            shutil.copytree(p, target)
        else:
            shutil.copy2(p, target)
    print(f" >> Previous outputs backed up to {dest}")


def require(path: str, hint: str):
    if not osp.exists(path):
        raise WorkspaceError(f"Missing {path}\n   -> {hint}")


def latest_tex(work: Workspace) -> str:
    rounds = work.refine_rounds()
    # Keep historical rounds available for --from-tex, but a successful
    # rewrite starts a new manuscript even within the same timestamp.
    cutoff = work.load_state().get("write", {}).get("previous_round", 0)
    for name in reversed(rounds):
        if int(name.split("_")[1]) <= cutoff:
            break
        tex = osp.join(work.refine_dir, name, "final_refined_paper.tex")
        if osp.exists(tex):
            return tex
    return work.draft
