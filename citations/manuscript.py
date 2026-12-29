"""Locate citations and section headings in LaTeX source."""

import hashlib
import re

_CITE = re.compile(
    r"\\(cite[tp]?|citealt|citealp|citeauthor|citeyear)\*?((?:\[(?:[^\[\]]|\{[^{}]*\})*\])*)\{([^}]*)\}"
)
_ABBREV = re.compile(
    r"(?:\bet al|\be\.g|\bi\.e|\bcf|\bvs|\bFigs?|\bEqs?|\bSect|\bRef|\bapprox|\bResp|\bNo)\.$"
)


def _sentences(text: str) -> list[tuple[int, int]]:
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


def cite_occurrences(tex: str) -> list[dict]:
    """One record per (citation command, key) in the document body."""
    start = tex.find("\\begin{document}")
    body_start = start + len("\\begin{document}") if start >= 0 else 0
    end = tex.find("\\bibliography", body_start)
    end = end if end >= 0 else len(tex)
    body = tex[body_start:end]
    line0 = tex[:body_start].count("\n")
    out, pos = [], 0
    for para in re.split(r"\n\s*\n", body):
        p_off = body.find(para, pos)
        pos = p_off + len(para)
        clean = "\n".join(re.sub(r"(?<!\\)%.*", "", l) for l in para.splitlines())
        flat = re.sub(r"\s+", " ", clean)
        spans = _sentences(flat)
        section = _section_before(body[:p_off])
        for m in _CITE.finditer(clean):
            keys = [k.strip() for k in m.group(3).split(",") if k.strip()]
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
    return out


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
    s = re.sub(r"\\cite\w*(?:\[(?:[^\[\]{}]|\{[^{}]*\})*\])*\{[^}]*\}", "\x00", s)
    return re.sub(r"\s+", " ", s).replace(" \x00", "\x00").replace("\x00 ", "\x00").strip()
