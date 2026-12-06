# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from utils.common_utils import load_md_file
from utils.gemini_utils import call_gemini_with_contents
import json
import os
from google.genai import types  # type: ignore

from utils import step_problems

from methods.prompts.outline_agent import outline_agent_system_prompt


class OutlineAgent:
    def __init__(
        self, model_name: str = "gemini-3.1-pro-preview", cutoff_date: str = "2024-10"
    ):
        self.model_name = model_name
        self.cutoff_date = cutoff_date

    def run(
        self,
        idea_file: str,
        experimental_log_file: str,
        latex_template_file: str,
        conference_guidelines_file: str,
        output_filepath: str = None,
        figures_info_file: str = None,
    ):
        user_figures = load_user_figures(figures_info_file)
        contents = [
            types.Part.from_text(
                text=outline_agent_system_prompt.format(cutoff_date=self.cutoff_date)
            ),
            types.Part.from_text(text="'idea.md':\n" + load_md_file(idea_file)),
            types.Part.from_text(
                text="'experimental_log.md':\n" + load_md_file(experimental_log_file)
            ),
            types.Part.from_text(
                text="'template.tex':\n" + load_md_file(latex_template_file)
            ),
            types.Part.from_text(text=load_md_file(conference_guidelines_file)),
        ]
        if user_figures:
            contents.append(types.Part.from_text(text=user_figures_prompt(user_figures)))
        response_dict = call_gemini_with_contents(
            contents=contents,
            model_name=self.model_name,
        )
        json_result = response_dict["parsed_response"]
        if user_figures:
            check_plan_against_user_figures(json_result, user_figures)
        if output_filepath is not None:
            with open(output_filepath, "w") as f:
                json.dump(json_result, f, indent=4)
                print(f"outline.json output written to {output_filepath}")
        return json_result


def load_user_figures(figures_info_file: str = None) -> list:
    """The authors' own figures registered with `add-figure` (source "user")."""
    if not figures_info_file or not os.path.exists(figures_info_file):
        return []
    with open(figures_info_file) as f:
        return [x for x in json.load(f) if x.get("source") == "user"]


def user_figures_prompt(user_figures: list) -> str:
    listing = "\n".join(f"- {x['name']}: {x.get('caption', '').strip()}" for x in user_figures)
    return f"""'existing_figures':
The authors have already made the following {len(user_figures)} figure(s). They will be included in the paper exactly as given, with these captions:
{listing}

Rules for these figures, which override Directive 1 where they conflict:
1. Do NOT put any of these figures, or a redrawn, restyled or re-plotted version of one, in `plotting_plan`. Plan a new figure only for evidence that none of them shows. If they cover everything, `plotting_plan` must be an empty list [].
2. In `section_plan`, place every existing figure: in the `content_bullets` of the subsection that discusses it, write its file name exactly as listed (e.g. "Discuss {user_figures[0]['name']}: ...").
"""


def _stem(name: str) -> str:
    return os.path.splitext(os.path.basename(name))[0].lower()


def check_plan_against_user_figures(outline: dict, user_figures: list) -> None:
    """The outline may ignore the rules above; say so instead of trusting it."""
    if not isinstance(outline, dict):
        return
    planned = [p.get("figure_id", "?") for p in outline.get("plotting_plan") or [] if isinstance(p, dict)]
    if planned:
        names = {_stem(x["name"]) for x in user_figures}
        same = [p for p in planned if _stem(p) in names]
        step_problems.warning(
            "outline: plotting_plan",
            f"{len(planned)} new figure(s) planned although {len(user_figures)} user figure(s) exist; "
            f"check each is not a redraw: {', '.join(planned)}"
            + (f". Same name as a user figure: {', '.join(same)}" if same else ""))
    text = json.dumps(outline.get("section_plan") or [])
    missing = [x["name"] for x in user_figures
               if x["name"] not in text and _stem(x["name"]) not in text]
    if missing:
        step_problems.warning(
            "outline: section_plan",
            f"{len(missing)} user figure(s) not placed in any subsection: {', '.join(missing)}")
