"""LaTeX source conventions shared by numerical and citation checks."""

import re

CITATION = re.compile(
    r"\\(cite[tp](?:alias)?|cite|citealt|citealp|citeauthor|citeyear(?:par)?|citenum|nocite|"
    r"textcite|parencite|autocite|footcite|smartcite|supercite|fullcite)"
    r"(?:\s*\*)?\s*((?:\[(?:[^\[\]{}]|\{[^{}]*\})*\]\s*)*)\{([^}]*)\}",
    re.IGNORECASE,
)


def document_body(tex: str, *, keep_comment_lines=False) -> tuple[str, int]:
    """Return uncommented text and its line offset, including post-bibliography appendices."""
    # A comment-only line continues the paragraph in TeX. Keep a marker
    # until citation parsing has distinguished these lines from blank ones.
    def strip_comment(match):
        if keep_comment_lines and match.group("whole"):
            return "%"
        return match.group("slashes") or ""

    tex = re.sub(
        r"(?m)(?P<whole>^[ \t]*%[^\n]*)|(?<!\\)(?P<slashes>(?:\\\\)*)%[^\n]*",
        strip_comment,
        tex,
    )
    before, begin, body = tex.partition(r"\begin{document}")
    if not begin:
        body, before = tex, ""
    body = body.partition(r"\end{document}")[0]
    body = re.sub(
        r"\\bibliography(?:style)?\s*\{[^{}]*\}",
        lambda m: " " + "\n" * m.group().count("\n"),
        body,
    )
    return body, before.count("\n")
