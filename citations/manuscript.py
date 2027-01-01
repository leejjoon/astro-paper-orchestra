"""Locate citations and section headings in LaTeX source."""

import hashlib
import re

from utils.latex import CITATION, document_body

_ABBREV = re.compile(
    r"(?:\bet al|\be\.g|\bi\.e|\bcf|\bvs|\bFigs?|\bEqs?|\bSect|\bRef|\bapprox|\bResp|\bNo)\.$"
)


def sentence_spans(text: str) -> list[tuple[int, int]]:
    """Sentence spans; avoids splitting after 'et al.', 'e.g.', 'Fig.' and the like."""
    # Keep a colon and the claim it introduces in the same citation target.
    spans, start = [], 0
    for m in re.finditer(
        r"[.!?](?=\s+(?:[A-Za-z$(`]|\\item\b|\\begin\b|\\end\b|\\[A-Za-z]))|(?=\\item\b)", text
    ):
        if m.end() <= start or _ABBREV.search(text[max(0, m.start() - 8) : m.end()]):
            continue
        spans.append((start, m.end()))
        start = m.end()
    spans.append((start, len(text)))
    return spans


def is_claim(row):
    return not row["cite"].lower().startswith(r"\nocite")


def cite_occurrences(tex: str, *, include_nocite=False) -> list[dict]:
    """Include bibliography-only directives for permission checks, never as evidence."""
    out, _ = parse_manuscript(tex)
    return out if include_nocite else list(filter(is_claim, out))


def parse_manuscript(tex: str) -> tuple[list[dict], list[list]]:
    """Produce inline references and occurrence IDs in the same pass, even for repeated keys."""
    body, line0 = document_body(tex, keep_comment_lines=True)
    out, blocks, pos = [], [], 0
    for clean in re.split(r"\n\s*\n", body):
        p_off = body.find(clean, pos)
        pos = p_off + len(clean)
        clean = re.sub(r"(?m)^%\r?$", "", clean)
        flat = re.sub(r"\s+", " ", clean)
        spans = sentence_spans(flat)
        section = _section_before(body[:p_off])
        parts, cursor = [], 0
        for m in CITATION.finditer(clean):
            parts.append(clean[cursor:m.start()])
            cursor = m.end()
            keys = [k.strip() for k in m.group(3).split(",") if k.strip()]
            if keys and m.group(2) and m.group(1).lower() != "nocite":
                parts.append(m.group(2))
            line = line0 + body[:p_off].count("\n") + clean[: m.start()].count("\n") + 1
            marked = clean[: m.start()] + "⟦" + m.group(0) + "⟧" + clean[m.end() :]
            # the citing sentence (and the one before) in the whitespace-flattened paragraph
            fpos = len(re.sub(r"\s+", " ", clean[: m.start()]))
            # Both offsets must use the same whitespace as flat. A raw command
            # can span lines and its indentation would consume following words.
            command = re.sub(r"\s+", " ", m.group(0))
            end_pos = fpos + len(command)
            si = next(i for i, (a, b) in enumerate(spans) if a <= fpos < b or i == len(spans) - 1)
            a, b = spans[si]
            sentence = (flat[a:fpos] + "⟦" + command + "⟧" + flat[end_pos:b]).strip()
            prev = flat[spans[si - 1][0] : spans[si - 1][1]].strip() if si > 0 else ""
            for index, k in enumerate(keys):
                # Identical commands can occur in distinct claims on one source line.
                identity = f"{p_off + m.start()}|{index}|{m.group(0)}|{k}"
                out.append(
                    {
                        "key": k,
                        "line": line,
                        "cite": m.group(0),
                        "section": section,
                        "paragraph": re.sub(r"[ \t]+", " ", marked).strip(),
                        "sentence": sentence,
                        "prev_sentence": prev,
                        "claim_id": hashlib.sha1(identity.encode()).hexdigest()[:16],
                    }
                )
                if is_claim(out[-1]):
                    parts.append({"claim_id": out[-1]["claim_id"]})
        parts.append(clean[cursor:])
        if any(isinstance(p, dict) or p.strip() for p in parts):
            blocks.append([p for p in parts if p])
    return out, blocks


def _section_before(text: str) -> str:
    heads = re.findall(r"\\(?:sub)*section\*?\{([^}]*)\}", text)
    return heads[-1] if heads else ""


def draft_sections(tex: str) -> list[tuple[int, str]]:
    """[(line, 'Section > Subsection')] for each sectioning command in the draft, in order."""
    out, path = [], []
    levels = {"section": 0, "subsection": 1, "subsubsection": 2}
    for i, line in enumerate(tex.splitlines(), 1):
        for m in re.finditer(r"\\(section|subsection|subsubsection)\*?\{((?:[^{}]|\{[^{}]*\})*)\}", line):
            lvl = levels[m.group(1)]
            path = path[:lvl] + [m.group(2)]
            out.append((i, " > ".join(path)))
    return out


def probe_text(s: str) -> str:
    """Text for locating an edited sentence: citations become a \\x00 separator, whitespace collapsed."""
    s = s.replace("⟦", "").replace("⟧", "")
    s = CITATION.sub("\x00", s)
    return re.sub(r"\s+", " ", s).replace(" \x00", "\x00").replace("\x00 ", "\x00").strip()
