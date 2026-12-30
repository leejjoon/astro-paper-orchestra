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

import json
import os

from google.genai import types  # type: ignore

from methods.claims import InvalidClaimLinks, valid_links
from methods.evidence import evidence_index
from methods.materials import inventory
from methods.outline import (
    astronomy_template,
    figure_warnings,
    outline_parts,
    review_warnings,
)
from methods.outline_review import reviewable_sections
from utils import step_problems
from utils.common_utils import load_md_file
from utils.gemini_utils import call_gemini_with_contents


class OutlineAgent:
    def __init__(self, model_name: str = "gemini-3.1-pro-preview", cutoff_date: str = "2024-10"):
        self.model_name = model_name
        self.cutoff_date = cutoff_date

    def run(
        self,
        idea_file: str,
        experimental_log_file: str,
        latex_template_file: str,
        conference_guidelines_file: str,
        output_filepath: str | None = None,
        figures_info_file: str | None = None,
    ):
        user_figures = load_user_figures(figures_info_file)
        materials = {
            "idea": load_md_file(idea_file),
            "experimental_log": load_md_file(experimental_log_file),
            "template": load_md_file(latex_template_file),
        }
        guidelines = load_md_file(conference_guidelines_file)
        records = None
        if astronomy_template(materials["template"], guidelines):
            records = inventory(
                idea=materials["idea"],
                experimental_log=materials["experimental_log"],
                user_figures=user_figures,
                idea_name=os.path.basename(idea_file),
                log_name=os.path.basename(experimental_log_file),
            )
        parts = outline_parts(
            records=records,
            **materials,
            guidelines=guidelines,
            cutoff_date=self.cutoff_date,
            user_figures=user_figures,
        )
        contents = [types.Part.from_text(text=text) for text in parts]
        response_dict = call_gemini_with_contents(
            contents=contents,
            model_name=self.model_name,
        )
        json_result = response_dict["parsed_response"]
        if records is not None and (
            not reviewable_sections(json_result) or not valid_links(json_result, evidence_index(records))
        ):
            raise InvalidClaimLinks("Missing or invalid outline evidence links. No outline was written.")
        if isinstance(json_result, dict):
            for where, message in review_warnings(
                json_result,
                user_figures,
                **materials,
                log_name=os.path.basename(experimental_log_file),
                records=records,
                allow_stems=records is None,
                check_files=bool(figures_info_file and os.path.isfile(figures_info_file)),
            ):
                step_problems.warning(where, message)
        if output_filepath is not None:
            with open(output_filepath, "w") as f:
                json.dump(json_result, f, indent=4)
                print(f"outline.json output written to {output_filepath}")
        return json_result


def load_user_figures(figures_info_file: str | None = None) -> list:
    """The authors' own figures registered with `add-figure` (source "user")."""
    if not figures_info_file or not os.path.exists(figures_info_file):
        return []
    with open(figures_info_file) as f:
        return [x for x in json.load(f) if x.get("source") == "user"]


def check_plan_against_user_figures(outline: dict, user_figures: list) -> None:
    for where, message in figure_warnings(outline, user_figures, allow_stems=True):
        step_problems.warning(where, message)
