"""Extract the דברי הסבר block from a Knesset bill PDF (רשומות – הצעות חוק).

Layout of these booklets: on each page that carries notes, the bill text is
at the top; below a large vertical gap the notes run in two columns (right
column first, Hebrew RTL), each with a narrow margin label such as "סעיף 3".
The box label "דברי הסבר" is printed on every such page.
"""
import re

LABEL = re.compile(r"^(סעיף|סעיפים|כללי|לסעיף|לסעיפים|פרק)\b")


def _chunks(page):
    out = []

    def visit(text, cm, tm, fd, fs):
        t = text.strip()
        if t:
            out.append([cm[5] + tm[5] * cm[3], cm[4] + tm[4] * cm[0], t])
    page.extract_text(visitor_text=visit)
    return out


def _lines(chunks, tol=2.5):
    """Group chunks into lines (same y), top to bottom; keep stream order within a line."""
    lines = []
    for y, x, t in chunks:
        for ln in lines:
            if abs(ln[0] - y) <= tol:
                ln[1].append(t)
                break
        else:
            lines.append([y, [t]])
    lines.sort(key=lambda l: -l[0])
    return lines


def _render(lines):
    paras, cur, last_y, gaps = [], [], None, []
    for i in range(1, len(lines)):
        gaps.append(lines[i - 1][0] - lines[i][0])
    step = sorted(gaps)[len(gaps) // 2] if gaps else 11
    for y, parts in lines:
        text = " ".join(parts)
        text = re.sub(r"\s+", " ", text).strip()
        if last_y is not None and last_y - y > step * 1.35 and cur:
            paras.append(" ".join(cur)); cur = []
        if LABEL.match(text) and len(text) < 20:
            if cur:
                paras.append(" ".join(cur)); cur = []
            paras.append(f"**{text}**")
        else:
            cur.append(text)
        last_y = y
    if cur:
        paras.append(" ".join(cur))
    return "\n\n".join(paras)


def _render_column(col):
    """Pull margin labels (e.g. 'סעיף 3', 'כללי') out of the text and put them
    as bold headings before the paragraph they sit next to."""
    if not col:
        return ""
    xs = sorted(round(c[1]) for c in col)
    base = xs[len(xs) // 5]                   # left edge of body text
    is_label = lambda c: c[1] > base + 140 and len(c[2]) <= 12 and (
        LABEL.match(c[2]) or re.fullmatch(r"[\d\-–,ו ]+", c[2]))
    labels = [c for c in col if is_label(c)]
    # a number in the margin is a label only if a label word sits on the same line
    word_ys = [c[0] for c in labels if LABEL.match(c[2])]
    labels = [c for c in labels if LABEL.match(c[2]) or any(abs(c[0] - y) <= 4 for y in word_ys)]
    body = [c for c in col if c not in labels]
    lines = _lines(body)
    groups = _lines(labels, tol=4)
    marks = {}
    for y, parts in groups:
        words = [p for p in parts if not re.fullmatch(r"[\d\-–,ו ]+", p)]
        nums = [p for p in parts if re.fullmatch(r"[\d\-–,ו ]+", p)]
        # attach to the nearest body line at or below the label
        target = min(lines, key=lambda l: abs(l[0] - y))[0] if lines else y
        marks[target] = " ".join(words + nums)
    out = []
    for y, parts in lines:
        if y in marks:
            out.append([y, [f"@@LABEL {marks[y]}@@"]])
        out.append([y, parts])
    md = _render(out)
    md = re.sub(r"\s*@@LABEL (.*?)@@\s*", r"\n\n**\1**\n\n", md)
    return re.sub(r"\n{3,}", "\n\n", md).strip()


def notes_from_pdf(path):
    import pypdf
    reader = pypdf.PdfReader(path)
    sections = []
    for page in reader.pages:
        width = float(page.mediabox.width)
        height = float(page.mediabox.height)
        ch = [c for c in _chunks(page) if 45 < c[0] < height - 40]
        if not any("דברי הסבר" in c[2] for c in ch):
            continue
        ch = [c for c in ch if "דברי הסבר" not in c[2]]
        if not ch:
            continue
        # split bill text (top) from notes (bottom) at the largest vertical gap
        ys = sorted({round(c[0]) for c in ch}, reverse=True)
        gaps = [(ys[i] - ys[i + 1], ys[i + 1]) for i in range(len(ys) - 1)]
        big = [g for g in gaps if g[0] >= 30]
        top_notes = max((g[1] for g in big), default=None)
        # if the page starts with notes (continuation), there is no bill text above
        notes = [c for c in ch if top_notes is None or c[0] <= top_notes + 3]
        if top_notes is None or not big:
            notes = ch
        mid = width / 2
        for col in ([c for c in notes if c[1] >= mid], [c for c in notes if c[1] < mid]):
            sections.append(_render_column(col))
    text = "\n\n".join(s for s in sections if s.strip())
    return text or None


if __name__ == "__main__":
    import sys
    print(notes_from_pdf(sys.argv[1]))
