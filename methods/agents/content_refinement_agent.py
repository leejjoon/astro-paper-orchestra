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

import os
import traceback
import json
import shutil
from google.genai import types  # type: ignore

from utils.pdf_utils import compile_latex, load_paper, pdf_to_grid_images
from utils.gemini_utils import (
    call_gemini_with_contents,
    parse_gemini_json_latex_response,
    call_gemini_with_images,
)

from autoraters.agent_review import perform_review_agentreview
from utils import step_problems

from methods.prompts.content_refinement_agent import (
    content_refinement_agent_system_prompt,
)


def formatting_has_issues(review: dict) -> bool:
    """True if a formatting review lists any figure, table or other issue."""
    fig_tabs = review.get("figure_and_tables", {})
    if isinstance(fig_tabs, dict):
        for details in fig_tabs.values():
            if isinstance(details, dict):
                issue = details.get("detected_issue", "")
                if issue and issue.lower() != "none":
                    return True
    other = review.get("other_issues", [])
    if isinstance(other, list):
        for item in other:
            if isinstance(item, dict):
                issue = item.get("detected_issue", "")
                if issue and issue.lower() != "none":
                    return True
            elif isinstance(item, str) and item.lower() != "none":
                return True
    elif isinstance(other, str) and other.lower() != "none":
        return True
    return False


class ContentRefinementAgent:
    def __init__(
        self,
        experimental_log_path: str,
        citation_map_path: str,
        guidelines_path: str,
        model_name: str = "gemini-3.1-pro-preview",
        max_reflections: int = 3,
        work_dir: str = "./paper_workspace",
        review_model_name: str = None,
        protect_opening: bool = False,
    ):
        """
        Agent responsible for refining a paper by dynamically generating reviews
        and addressing feedback in a loop.
        """
        self.model_name = model_name
        # The peer and formatting reviews; by default the same model that rewrites the paper.
        self.review_model_name = review_model_name or model_name
        self.max_reflections = max_reflections
        self.system_prompt = content_refinement_agent_system_prompt
        self.protect_opening = protect_opening
        self.work_dir = work_dir

        os.makedirs(self.work_dir, exist_ok=True)
        os.makedirs(
            os.path.join(self.work_dir, "pdf_screenshots", "content_refinement"),
            exist_ok=True,
        )
        os.makedirs(
            os.path.join(self.work_dir, "pdf_screenshots", "format_refinement"),
            exist_ok=True,
        )
        os.makedirs(os.path.join(self.work_dir, "peer_reviews"), exist_ok=True)
        print(f" >> Work directory: {self.work_dir}")

        self.experimental_log_path = experimental_log_path
        self.guidelines_path = guidelines_path
        self.citation_map_path = citation_map_path

        self.worklogs = {}
        self.format_worklogs = {}
        self.current_tex = ""
        self.initial_score = 0
        self.current_score = 0

    def _read_file(self, path: str) -> str:
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        except FileNotFoundError:
            step_problems.error("refine: inputs", f"file not found, refined without it: {path}")
            return ""

    def _get_peer_review(self, pdf_path: str, iteration_label: str) -> dict:
        """Helper to call the external reviewer."""
        print(f" >> [AgentReview] Generating feedback for {iteration_label} paper...")
        try:
            paper_text = load_paper(pdf_path=pdf_path)

            review = perform_review_agentreview(
                text=paper_text,
                model_name=self.review_model_name,
            )

            if not isinstance(review, dict) or "Overall" not in review:
                raise ValueError(f"the review has no Overall score: {str(review)[:200]}")
            score = review["Overall"]
            print(f" >> [Reviewer] Score for {iteration_label}: {score}/10")

            version_name = "v0" if iteration_label == "initial" else iteration_label
            review_path = os.path.join(
                self.work_dir, "peer_reviews", f"review_{version_name}.json"
            )
            with open(review_path, "w", encoding="utf-8") as f:
                json.dump(review, f, indent=4)

            return review, float(score)
        except Exception as e:
            traceback.print_exc()
            step_problems.error(f"refine: peer review of {iteration_label}", e)
            return None, None

    def _get_formatting_review(self, pdf_path: str, iteration_label: str) -> dict:
        """Helper to call VLM for formatting feedback."""
        print(
            f" >> [VLM] Generating formatting feedback for {iteration_label} paper..."
        )
        try:
            v_num = iteration_label.split("_")[-1]
            screenshots_dir = os.path.join(
                self.work_dir, "pdf_screenshots", "format_refinement", f"v{v_num}"
            )
            image_paths = pdf_to_grid_images(pdf_path, screenshots_dir)

            guidelines = self._read_file(self.guidelines_path)

            prompt = (
                """
Analyze the provided page images of a research paper for formatting issues.
You must strictly follow the provided formatting guidelines and examples. Do not create rules based on your own assumptions or general knowledge if they are not explicitly supported by the guidelines or contradicted by the examples.

You must output the status for EVERY SINGLE figure and table found in the paper, and then list any other text content or layout issues.
Pay attention to column margins and page edges. Only report issues if a figure or table clearly overflows into the gutter or margin. Do not flag figures or tables that are simply filling the column width fully.

Formatting Guidelines:
"""
                + guidelines
                + """

Respond in JSON format with the following structure:
```json
{
  "figure_and_tables": {
    "Figure 1": {
      "detected_issue": "The figure is too wide and spills into the right margin.",
      "suggested_fix": "Use `[width=\\\\linewidth]` in `\\\\includegraphics` to scale the figure to the column width."
    },
    "Table 1": {
      "detected_issue": "None",
      "suggested_fix": "None"
    },
    # ...
  },
  "other_issues": [
    {
      "page": "Integer (page number starting from 1)",
      "element": "String ('Section x, Paragraph y' or other specific location details)",
      "detected_issue": "String describing the layout or text content issue",
      "suggested_fix": "String suggesting the fix"
    },
    # ...
  ]
}
```
"""
            )
            response_dict = call_gemini_with_images(
                prompt=prompt,
                images=image_paths,
                model_name=self.review_model_name,
            )

            formatting_review = response_dict["parsed_response"]
            if not isinstance(formatting_review, dict) or not (
                "figure_and_tables" in formatting_review or "other_issues" in formatting_review
            ):
                raise ValueError(f"the formatting review has neither figure_and_tables nor "
                                 f"other_issues: {str(formatting_review)[:200]}")

            return formatting_review
        except Exception as e:
            traceback.print_exc()
            step_problems.error(f"refine: formatting review ({iteration_label})", e)
            return None

    def _extract_scores(self, review: dict) -> dict:
        """Extracts numerical scores from the review dictionary for comparison."""
        axes = [
            "Originality",
            "Quality",
            "Clarity",
            "Significance",
            "Soundness",
            "Presentation",
            "Contribution",
            "Overall",
            "Confidence",
        ]
        scores = {}
        for axis in axes:
            val = review.get(axis, 0)
            try:
                scores[axis] = float(val)
            except ValueError:
                scores[axis] = 0.0
        return scores

    def run(self, texfile_path: str) -> str:
        """
        Main execution loop:
        1. Compile Initial Draft -> Review.
        2. Refine -> Compile -> Review.
        3. Repeat until score increases or max_reflections reached.
        """
        self.current_tex = self._read_file(texfile_path)
        worklog_save_path = os.path.join(
            self.work_dir, "content_refinement_worklog.json"
        )

        opening_rule = (
            "Keep the Introduction and Related Work marker lines and everything between "
            "each pair unchanged. These sections have reviewed evidence. Apply edits elsewhere."
            if self.protect_opening else ""
        )
        context_files = {
            "guidelines": self._read_file(self.guidelines_path),
            "experimental_log": self._read_file(self.experimental_log_path),
            "citations": self._read_file(self.citation_map_path),
        }

        # --- STEP 0: Initial Compilation & Baseline Review ---
        print("\n=== Initial Baseline Review ===")
        initial_pdf_path = os.path.join(self.work_dir, "initial_draft.pdf")

        with open(
            os.path.join(self.work_dir, "initial_draft.tex"), "w", encoding="utf-8"
        ) as f:
            f.write(self.current_tex)

        compile_latex(self.work_dir, initial_pdf_path, "initial_draft")
        print(f" >> Initial PDF saved to {initial_pdf_path}")

        if not os.path.exists(initial_pdf_path):
            step_problems.error("refine: compile input", f"{initial_pdf_path} did not compile; nothing was reviewed.")
            return f" >> Error: Initial PDF '{initial_pdf_path}' failed to compile. Cannot review."

        v0_screenshots_dir = os.path.join(
            self.work_dir, "pdf_screenshots", "content_refinement", "v0"
        )
        print(f" >> Generating snapshots for V0...")
        pdf_to_grid_images(initial_pdf_path, v0_screenshots_dir)

        current_peer_review, self.current_score = self._get_peer_review(
            initial_pdf_path, "initial"
        )
        self.initial_score = self.current_score

        final_valid_pdf_path = initial_pdf_path

        n_reflections = self.max_reflections
        if current_peer_review is None:
            # Without a baseline any revision would look like a gain: refine nothing.
            step_problems.error("refine: content loop",
                                "baseline review failed; the content refinement loop did not run.")
            n_reflections = 0

        # --- Content Refinement Loop ---
        for i in range(n_reflections):
            print(f"\n=== Refinement Iteration {i+1}/{self.max_reflections} ===")

            cur_filename = f"refined_paper_v{i+1}"
            cur_pdf_path = os.path.join(self.work_dir, f"{cur_filename}.pdf")

            previous_log_str = (
                json.dumps(self.worklogs, indent=4) if self.worklogs else "None"
            )

            user_prompt_text = f"""
REFLECTION ITERATION {i+1}.

--- PREVIOUS ITERATION LOG ---
{previous_log_str}

--- CURRENT REVIEWER FEEDBACK (Score: {self.current_score}) ---
{json.dumps(current_peer_review, indent=2)}

--- CONFERENCE GUIDELINES ---
{context_files['guidelines']}

--- EXPERIMENTAL LOG (Data Truth) ---
{context_files['experimental_log']}

--- CITATION MAP (Reference Truth) ---
{context_files['citations']}

--- CURRENT LATEX SOURCE ---
{self.current_tex}

INSTRUCTION: 
1. Your goal is to IMPROVE the reviewer score (Current: {self.current_score}).
2. Address the 'Weaknesses' and 'Questions' in the Reviewer Feedback above.
3. Output the JSON Worklog first, then the Full Revised LaTeX.
{opening_rule}
"""

            valid_pdf_for_context = final_valid_pdf_path

            with open(valid_pdf_for_context, "rb") as f:
                pdf_bytes = f.read()

            print(" >> calling Refinement Agent...")
            try:
                response_dict = call_gemini_with_contents(
                    contents=[
                        types.Part.from_bytes(
                            data=pdf_bytes, mime_type="application/pdf"
                        ),
                        types.Part.from_text(text=user_prompt_text),
                    ],
                    generation_configs={"system_instruction": self.system_prompt},
                    model_name=self.model_name,
                    result_parsing_func=parse_gemini_json_latex_response,
                )

                parsed = json.loads(response_dict["parsed_response"])

                new_tex = parsed["latex"]
                if not new_tex:
                    step_problems.error(f"refine: iteration {i+1}", "the model returned no LaTeX.")
                    break

                with open(
                    os.path.join(self.work_dir, f"{cur_filename}.tex"),
                    "w",
                    encoding="utf-8",
                ) as f:
                    f.write(new_tex)

                print(" >> Compiling new draft...")
                compile_latex(self.work_dir, cur_pdf_path, cur_filename)

                if not os.path.exists(cur_pdf_path):
                    step_problems.error(f"refine: iteration {i+1}",
                                        f"{cur_filename}.tex did not compile; revision discarded.")
                    continue

                print(f" >> New PDF saved to {cur_pdf_path}")

                screenshots_dir = os.path.join(
                    self.work_dir, "pdf_screenshots", "content_refinement", f"v{i+1}"
                )
                print(f" >> Generating snapshots for v{i+1}...")
                pdf_to_grid_images(cur_pdf_path, screenshots_dir)

                new_review, new_score = self._get_peer_review(cur_pdf_path, f"v{i+1}")
                if new_review is None:
                    # A failed review is not a score of 0: stop, keep the last reviewed version.
                    self.worklogs[f"v{i+1}"] = {"round": i + 1, "agent_plan": parsed["json"],
                                                "outcome": "REVIEW_FAILED"}
                    with open(worklog_save_path, "w", encoding="utf-8") as f:
                        json.dump(self.worklogs, f, indent=4)
                    break

                # --- COMPARISON LOGIC & METRICS EXTRACTION ---
                old_metrics = self._extract_scores(current_peer_review)
                new_metrics = self._extract_scores(new_review)

                excluded_axes = ["Overall", "Confidence"]
                comparison_axes = [
                    k for k in new_metrics.keys() if k not in excluded_axes
                ]

                total_gain = 0.0
                total_drop = 0.0
                deltas = {}

                for k in comparison_axes:
                    delta = new_metrics.get(k, 0) - old_metrics.get(k, 0)
                    deltas[k] = delta
                    if delta > 0:
                        total_gain += delta
                    elif delta < 0:
                        total_drop += abs(delta)

                current_log_entry = {
                    "round": i + 1,
                    "agent_plan": parsed["json"],
                    "scores_before": old_metrics,
                    "scores_after": new_metrics,
                    "deltas": deltas,
                    "total_gain": total_gain,
                    "total_drop": total_drop,
                    "outcome": "UNKNOWN",  # Will be updated below
                }

                print(f" >> Score Analysis v{i+1}:")
                print(
                    f"    Overall: {old_metrics['Overall']} -> {new_metrics['Overall']}"
                )
                print(f"    Sub-axes Gain: +{total_gain} | Drop: -{total_drop}")
                print(f"    Sub-axes Deltas: {deltas}")

                # Case 1: Overall Increased -> SUCCESS -> ACCEPT & CONTINUE
                if new_metrics["Overall"] > old_metrics["Overall"]:
                    print(
                        " >> SUCCESS: Overall Score increased! Progressing to next iteration..."
                    )

                    current_log_entry["outcome"] = "ACCEPTED_SCORE_INCREASE"
                    self.worklogs[f"v{i+1}"] = current_log_entry

                    self.current_tex = new_tex
                    self.current_score = new_score
                    current_peer_review = new_review
                    final_valid_pdf_path = cur_pdf_path

                    # Save Log and Continue loop
                    with open(worklog_save_path, "w", encoding="utf-8") as f:
                        json.dump(self.worklogs, f, indent=4)

                # Case 2: Overall Decreased -> FAIL -> BREAK & REVERT
                elif new_metrics["Overall"] < old_metrics["Overall"]:
                    print(
                        " >> STOP: Overall Score decreased. Reverting to previous iteration."
                    )

                    current_log_entry["outcome"] = "REJECTED_SCORE_DECREASE"
                    self.worklogs[f"v{i+1}"] = current_log_entry

                    # Save Log and Break
                    with open(worklog_save_path, "w", encoding="utf-8") as f:
                        json.dump(self.worklogs, f, indent=4)
                    break

                # Case 3: Overall Same
                else:
                    if total_drop > total_gain:
                        # Case 3b: Too much internal degradation -> BREAK & REVERT
                        print(
                            " >> STOP: Overall same, but sub-axes degraded (Drop > Gain). Reverting."
                        )

                        current_log_entry["outcome"] = "REJECTED_DEGRADATION"
                        self.worklogs[f"v{i+1}"] = current_log_entry

                        # Save Log and Break
                        with open(worklog_save_path, "w", encoding="utf-8") as f:
                            json.dump(self.worklogs, f, indent=4)
                        break
                    else:
                        # Case 3a: Gain >= Drop -> ACCEPT & CONTINUE
                        print(
                            " >> ACCEPT & CONTINUE: Overall same, internal metrics stable/improved. Progressing to next iteration..."
                        )

                        current_log_entry["outcome"] = "ACCEPTED_NEUTRAL_IMPROVEMENT"
                        self.worklogs[f"v{i+1}"] = current_log_entry

                        self.current_tex = new_tex
                        self.current_score = new_score
                        current_peer_review = new_review
                        final_valid_pdf_path = cur_pdf_path

                        # Save Log and Continue loop
                        with open(worklog_save_path, "w", encoding="utf-8") as f:
                            json.dump(self.worklogs, f, indent=4)
            except Exception as e:
                traceback.print_exc()
                step_problems.error(f"refine: iteration {i+1}", e)
                break

        # End of Loop

        # Save format v0 (baseline for formatting)
        format_v0_tex_path = os.path.join(self.work_dir, "format_candidate_v0.tex")
        with open(format_v0_tex_path, "w", encoding="utf-8") as f:
            f.write(self.current_tex)

        format_v0_screenshots_dir = os.path.join(
            self.work_dir, "pdf_screenshots", "format_refinement", "v0"
        )
        print(f" >> Generating snapshots for format v0...")
        pdf_to_grid_images(final_valid_pdf_path, format_v0_screenshots_dir)

        # --- Formatting Loop ---
        print(" >> Starting dedicated formatting loop...")
        max_formatting_loops = 1
        for fmt_i in range(max_formatting_loops):
            print(f"\n=== Formatting Iteration {fmt_i+1}/{max_formatting_loops} ===")

            formatting_review = self._get_formatting_review(
                final_valid_pdf_path, f"fmt_loop_{fmt_i+1}"
            )

            if formatting_review is None:
                print(" >> Formatting review FAILED: no formatting check was made.")
                break

            has_issues = formatting_has_issues(formatting_review)

            if not has_issues:
                print(" >> No critical formatting issues found. Breaking loop.")
                break

            print(" >> [VLM] Found formatting issues. Calling Gemini to fix...")

            prompt = f"""You are a LaTeX formatting expert. Your task is to fix the formatting issues identified in the feedback below.
You must STRICTLY follow the provided formatting guidelines.
CRITICAL: You are ONLY allowed to make formatting, layout, and spacing adjustments. You MUST NOT change any content, text, claims, data, or citations in the paper unless explicitly allowed by the feedback.

{opening_rule}

--- CURRENT FORMATTING FEEDBACK ---
{json.dumps(formatting_review, indent=2)}

--- CONFERENCE GUIDELINES ---
{self._read_file(self.guidelines_path)}

--- CURRENT LATEX SOURCE ---
{self.current_tex}

Output the Full Revised LaTeX only, inside a 
```latex 
paper_content
``` 
block.
"""

            try:
                response_dict = call_gemini_with_contents(
                    contents=[
                        types.Part.from_text(text=prompt),
                    ],
                    model_name=self.model_name,
                    result_parsing_func=lambda x: {"raw_response": x},
                    check_parsed_response_not_none=False,
                )

                raw_response = response_dict["raw_response"]
                if "```latex" in raw_response:
                    new_tex = raw_response.split("```latex")[1].split("```")[0].strip()
                else:
                    new_tex = raw_response.strip()

                candidate_tex_name = f"formatted_candidate_v{fmt_i+1}"
                candidate_tex_path = os.path.join(
                    self.work_dir, f"{candidate_tex_name}.tex"
                )
                candidate_pdf_path = os.path.join(
                    self.work_dir, f"{candidate_tex_name}.pdf"
                )

                with open(candidate_tex_path, "w", encoding="utf-8") as f:
                    f.write(new_tex)

                compile_latex(self.work_dir, candidate_pdf_path, candidate_tex_name)

                if os.path.exists(candidate_pdf_path):
                    print(f" >> Formatting iteration {fmt_i+1} compiled successfully.")
                    self.current_tex = new_tex
                    final_valid_pdf_path = candidate_pdf_path

                    log_entry = {
                        "outcome": "ACCEPTED_COMPILE_SUCCESS",
                        "formatting_feedback": formatting_review,
                    }
                    self.format_worklogs[f"v{fmt_i+1}"] = log_entry
                else:
                    step_problems.warning(f"refine: formatting iteration {fmt_i+1}",
                                          "the formatted LaTeX did not compile; kept the previous version.")
                    log_entry = {
                        "outcome": "REJECTED_COMPILE_FAILURE",
                        "formatting_feedback": formatting_review,
                    }
                    self.format_worklogs[f"v{fmt_i+1}"] = log_entry

                format_worklog_save_path = os.path.join(
                    self.work_dir, "format_refinement_worklog.json"
                )
                with open(format_worklog_save_path, "w", encoding="utf-8") as f:
                    json.dump(self.format_worklogs, f, indent=4)

            except Exception as e:
                traceback.print_exc()
                step_problems.error(f"refine: formatting iteration {fmt_i+1}", e)

        # Save Final Output
        final_pdf_output_path = os.path.join(self.work_dir, "final_refined_paper.pdf")
        final_tex_path = os.path.join(self.work_dir, "final_refined_paper.tex")

        with open(final_tex_path, "w", encoding="utf-8") as f:
            f.write(self.current_tex)

        if os.path.exists(final_valid_pdf_path):
            shutil.copy(final_valid_pdf_path, final_pdf_output_path)
        else:
            compile_latex(self.work_dir, final_pdf_output_path, "final_refined_paper")

        print(
            f" >> Process Complete. Final Score: {self.current_score}, Final PDF at: {final_pdf_output_path}"
        )
        return final_pdf_output_path
