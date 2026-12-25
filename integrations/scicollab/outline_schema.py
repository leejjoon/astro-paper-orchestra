"""Closed JSON schema for the gateway and the local outline.json consumers."""

import re

from jsonschema import Draft202012Validator

from methods.claims import valid_links


def record(**fields):
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


def array(item):
    return {"type": "array", "items": item}


def choices(*items):
    return {"type": "string", "enum": list(items)}


TEXT = {"type": "string"}
OUTLINE_SCHEMA = record(
    plotting_plan=array(
        record(
            figure_id=TEXT,
            title=TEXT,
            plot_type=choices("plot", "diagram"),
            data_source=choices("idea.md", "experimental_log.md", "both"),
            objective=TEXT,
            aspect_ratio=choices(
                "1:1", "1:4", "2:3", "3:2", "3:4", "4:1", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9"
            ),
        )
    ),
    intro_related_work_plan=record(
        introduction_strategy=record(
            hook_hypothesis=TEXT,
            problem_gap_hypothesis=TEXT,
            search_directions=array(TEXT),
        ),
        related_work_strategy=record(
            overview=TEXT,
            subsections=array(
                record(
                    subsection_title=TEXT,
                    methodology_cluster=TEXT,
                    sota_investigation_mission=TEXT,
                    limitation_hypothesis=TEXT,
                    limitation_search_queries=array(TEXT),
                    bridge_to_our_method=TEXT,
                )
            ),
        ),
    ),
    section_plan=array(
        record(
            section_title=TEXT,
            subsections=array(
                record(
                    subsection_title=TEXT,
                    content_bullets=array(TEXT),
                    claim_links=array(
                        record(kind=choices("source", "derived", "question"), evidence_ids=array(TEXT))
                    ),
                    citation_hints=array(TEXT),
                )
            ),
        )
    ),
)
_VALIDATOR = Draft202012Validator(OUTLINE_SCHEMA)


def valid_outline(value, index=None) -> bool:
    """Also enforce constraints outside the gateway's JSON Schema subset."""

    def populated(item):
        if isinstance(item, str):
            return bool(item.strip()) and "\x00" not in item
        if isinstance(item, list):
            return bool(item) and all(populated(x) for x in item)
        return all(
            (k in {"plotting_plan", "citation_hints", "evidence_ids"} and v == []) or populated(v)
            for k, v in item.items()
        )

    if not _VALIDATOR.is_valid(value) or not populated(value):
        return False
    if not valid_links(value, index):
        return False
    # The local plotting step uses figure IDs in filenames.
    names = [p["figure_id"] for p in value["plotting_plan"]]
    return len(names) == len(set(names)) and all(
        re.fullmatch(r"[A-Za-z0-9_-]{1,128}", name) for name in names
    )
