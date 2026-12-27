"""Closed JSON schema for the gateway and the local outline.json consumers."""

import json
import re

from jsonschema import Draft202012Validator

from methods.claims import ClaimIssue, claim_rows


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
CLAIM_KIND = choices("source", "derived", "question")
_COMMON = {
    "plotting_plan": array(
        record(
            figure_id=TEXT,
            title=TEXT,
            plot_type=choices("plot", "diagram"),
            data_source=choices("idea.md", "experimental_log.md", "both"),
            objective=TEXT,
            aspect_ratio=choices(
                "1:1",
                "1:4",
                "2:3",
                "3:2",
                "3:4",
                "4:1",
                "4:3",
                "4:5",
                "5:4",
                "9:16",
                "16:9",
                "21:9",
            ),
        )
    ),
    "intro_related_work_plan": record(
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
}


def _outline_schema(**bullet_fields):
    subsection = record(subsection_title=TEXT, **bullet_fields, citation_hints=array(TEXT))
    return record(
        **_COMMON,
        section_plan=array(record(section_title=TEXT, subsections=array(subsection))),
    )


def _generation_schema(primary, additional):
    bullet = record(
        text=TEXT,
        kind=CLAIM_KIND,
        primary_evidence_id=primary,
        additional_evidence_ids=array(additional),
    )
    return _outline_schema(content_bullets=array(bullet))


def generation_schema(index):
    """Constrain copied IDs when the full index fits the gateway's schema limit."""
    if index:
        schema = _generation_schema(choices(*index, "none"), choices(*index))
        if len(json.dumps(schema)) <= 16384:
            return schema
    return _generation_schema(TEXT, TEXT)


OUTLINE_SCHEMA = _outline_schema(
    content_bullets=array(TEXT),
    claim_links=array(record(kind=CLAIM_KIND, evidence_ids=array(TEXT))),
)
_GENERATION_VALIDATOR = Draft202012Validator(_generation_schema(TEXT, TEXT))
_VALIDATOR = Draft202012Validator(OUTLINE_SCHEMA)


def schema_issue(validator, value):
    """Never include an instance, unexpected property name or validator message."""
    error = next(validator.iter_errors(value), None)
    if error:
        # All object schemas here have fixed property names. Additional keys
        # fail at the containing object, without entering the path.
        path = list(error.absolute_path)
        if error.validator == "required":
            path.append(next(k for k in error.validator_value if k not in error.instance))
        return ".".join(map(str, path)) or "root", "schema_" + error.validator


def generation_issue(value):
    return schema_issue(_GENERATION_VALIDATOR, value)


def outline_issue(value, index=None):
    """Report the first failed field and rule using only schema paths and fixed labels."""

    def empty(item, path):
        if isinstance(item, str):
            return None if item.strip() and "\x00" not in item else (path, "invalid_text")
        if isinstance(item, list) and not item:
            return path, "empty_list"
        for key, child in enumerate(item) if isinstance(item, list) else item.items():
            if key in {"plotting_plan", "citation_hints", "evidence_ids"} and child == []:
                continue
            if issue := empty(child, f"{path}.{key}"):
                return issue

    if issue := schema_issue(_VALIDATOR, value) or empty(value, "root"):
        return issue
    try:
        for _, _, link in claim_rows(value):
            if index is not None and any(k not in index for k in link["evidence_ids"]):
                return "claim_links.evidence_ids", "unknown_evidence"
    except ClaimIssue as exc:
        return exc.field, exc.rule
    names = [p["figure_id"] for p in value["plotting_plan"]]
    if len(names) != len(set(names)) or not all(
        re.fullmatch(r"[A-Za-z0-9_-]{1,128}", name) for name in names
    ):
        return "plotting_plan.figure_id", "invalid_or_duplicate"


def valid_outline(value, index=None) -> bool:
    return outline_issue(value, index) is None
