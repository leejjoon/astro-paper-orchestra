"""Extract search questions from a reviewed manuscript outline."""


def _queries(section, field):
    """Treat omitted optional lists as empty. Never search one character at a time."""
    values = section.get(field)
    if values is None:
        return []
    if not isinstance(values, list) or not all(isinstance(q, str) for q in values):
        raise ValueError(f"Expected a list of search phrases in {field}.")
    return values


def search_tasks(outline: dict) -> list[dict]:
    tasks = []
    plan = outline.get("intro_related_work_plan") or {}

    # 1. Introduction Macro-Tasks
    intro_strat = plan.get("introduction_strategy") or {}
    for direction in _queries(intro_strat, "search_directions"):
        tasks.append(
            {
                "section": "Introduction",
                "focus": direction,
                "context": " ".join(
                    filter(
                        None,
                        (
                            intro_strat.get("hook_hypothesis"),
                            intro_strat.get("problem_gap_hypothesis"),
                        ),
                    )
                ),
                "search_type": "exploration",
            }
        )

    # 2. Related Work Micro-Tasks
    rw_strat = plan.get("related_work_strategy") or {}
    for sub in rw_strat.get("subsections", []):
        queries = _queries(sub, "limitation_search_queries")
        if not queries:
            queries = [f"{sub.get('subsection_title', '')} {sub.get('methodology_cluster', '')}"]

        for q in queries:
            tasks.append(
                {
                    "section": f"Related Work: {sub.get('subsection_title', 'General')}",
                    "focus": q,
                    "context": " ".join(
                        filter(
                            None,
                            (
                                sub.get("sota_investigation_mission"),
                                sub.get("limitation_hypothesis"),
                            ),
                        )
                    ),
                    "search_type": "exploration",
                }
            )

    # 3. Targeted Tasks (Must-Haves from Section Plan)
    blueprint = outline.get("section_plan", [])
    for section in blueprint:
        section_title = section.get("section_title", "Unknown Section")
        for subsection in section.get("subsections", []):
            sub_title = subsection.get("subsection_title", "General")
            bullets = subsection.get("content_bullets", [])
            context_str = " ".join(bullets)

            for hint in _queries(subsection, "citation_hints"):
                tasks.append(
                    {
                        "section": f"{section_title} - {sub_title}",
                        "focus": hint,
                        "context": f"Must-have citation for section covering: {context_str}",
                        "search_type": "targeted",
                    }
                )

    return tasks
