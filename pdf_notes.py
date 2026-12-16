"""Extract the two-column explanatory notes below a Knesset bill's printed heading."""
import re
import statistics
import subprocess
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import urlsplit
from xml.etree import ElementTree


# Poppler gives visual glyphs from left to right. Hebrew tokens must be
# reversed, keeping digit groups (e.g. 11280/02 and 20.5.2008) intact.
LTR = re.compile(r"[A-Za-z0-9]+(?:(?:[ ]*[./:-][ ]*|(?<=\d),(?=\d))[A-Za-z0-9]+)*")
MIRROR = str.maketrans("()[]", ")(][")
LABEL = re.compile(r"(?:כללי|(?:ל?סעי(?:ף|פים)|פרק)(?:\s+[0-9א-ת.,–־() -]+)?)")
LABEL_TAIL = re.compile(r"(?:ו?\d+[א-ת]?|עד|[–־,\-ו])(?:[0-9א-ת.,–־() -]*)")
CONTROL = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]")


# Inclusive, one-based PDF pages, checked against the bill title and the
# booklet's printed contents. A Knesset document can contain several bills.
# The first two files are extracts of a larger booklet (the second has no cover).
BILL_PDF_PAGES = {
    ("17_ls1_566614.pdf", 243222): (2, 3),   # printed 306–307
    ("18_ls1_566840.pdf", 343929): (1, 2),   # starts at the Basic Law title
    ("19_ls1_228624.pdf", 480895): (2, 4),   # printed 260–262; next bill at 264
    ("19_ls1_233145.pdf", 478162): (2, 2),   # printed 18
    ("19_ls1_241242.pdf", 479138): (2, 2),   # printed 42
    ("19_ls1_271721.pdf", 540974): (2, 2),   # printed 60
    ("20_ls1_312434.pdf", 568148): (2, 5),   # printed 884–887
    ("20_ls1_315390.pdf", 569859): (2, 2),   # printed 8
    ("20_ls1_322493.pdf", 576114): (2, 3),   # printed 74–75
    ("20_ls1_392649.pdf", 578934): (2, 2),   # printed 24
    ("20_ls1_397009.pdf", 2025749): (2, 4),  # printed 204–206
    ("23_ls1_569430.pdf", 2087638): (2, 11), # printed 16–25
    ("23_ls1_572825.pdf", 2088342): (2, 7),  # printed 28–33
    ("25_ls1_1792677.pdf", 2201200): (2, 3), # printed 32–33
    ("26_ls1_16562131.pdf", 2245672): (2, 3), # printed 14–15; next bill at 16
}


class AmbiguousBillPages(ValueError):
    """The bill's notes cannot be distinguished from other bills in the PDF."""


def bill_page_range(source_url, bill_id):
    url = urlsplit(source_url)
    if url.hostname == "fs.knesset.gov.il":
        return BILL_PDF_PAGES.get((PurePosixPath(url.path).name.lower(), bill_id))
    return None


@dataclass(frozen=True)
class Word:
    left: float
    right: float
    top: float
    bottom: float
    text: str


def _ltr(match):
    token = match[0][::-1]
    return token.replace(" ", "") if re.search("[A-Za-z]", token) else token


def _word(element, mirror=False):
    visual = (element.text or "").replace("\ufeff", " ")
    logical = LTR.sub(_ltr, visual[::-1]).strip()
    if mirror:
        logical = logical.translate(MIRROR)
    return Word(*(float(element.get(key)) for key in ("xMin", "xMax", "yMin", "yMax")), logical)


def _text(words):
    return " ".join(" ".join(word.text for word in words).split())


def _rows(words):
    # Superscripts may have a smaller y coordinate than their baseline.
    rows = []
    for word in sorted(set(words), key=lambda w: ((w.top + w.bottom) / 2, -w.right)):
        middle = (word.top + word.bottom) / 2
        if not rows or middle - rows[-1][0] > 2.8:
            rows.append((middle, []))
        rows[-1][1].append(word)
    return [(y, sorted(row, key=lambda w: w.left, reverse=True)) for y, row in rows]


def _render_column(words, edge):
    rows = _rows(words)
    if not rows:
        return ""
    gaps = [b[0] - a[0] for a, b in zip(rows, rows[1:])]
    step = statistics.median(gaps) if gaps else 10
    # The printed marginal labels occupy the outer ~34 points of each column.
    paragraphs, body, label = [], [], []
    previous = None
    for y, row in rows:
        margin = [w for w in row if w.left > edge - 33]
        inner = [w for w in row if w.left <= edge - 33]
        side = _text(margin)
        # The notes body is inset on lines beside a bold marginal label.
        inset = inner and (inner[0].right <= edge - 32 or
                           (margin and margin[-1].left - inner[0].right > 6))
        aligned = margin and abs(margin[0].right - edge) < 2
        start = bool(aligned and (inset or side == "כללי") and LABEL.fullmatch(side))
        continuation = bool(label and (inset or aligned)
                            and (LABEL_TAIL.fullmatch(side) or side == "כללי")
                            and previous is not None and y - previous <= 1.3 * step)
        if (start and not continuation) or (not continuation and previous is not None and y - previous > 1.33 * step):
            if label:
                paragraphs.append("**" + " ".join(label) + "**")
            if body:
                paragraphs.append(" ".join(body))
            body, label = [], []
        if start or continuation:
            label.append(side)
            row = inner
        elif label:
            paragraphs.append("**" + " ".join(label) + "**")
            label = []
        body.append(_text(row))
        previous = y
    if label:
        paragraphs.append("**" + " ".join(label) + "**")
    if body:
        paragraphs.append(" ".join(body))
    return "\n\n".join(paragraphs)


def _page_notes(page, mirror=False):
    width, height = float(page.get("width")), float(page.get("height"))
    words, headings, ends = [], [], []
    # The same 170 x 240 mm booklet can be centred on a larger proof sheet.
    middle = width / 2
    right_edge = middle + 198.43
    for line in page.findall(".//{*}line"):
        row = [w for element in line.findall("{*}word") if (w := _word(element, mirror)).text]
        if not row:
            continue
        row.sort(key=lambda w: w.left, reverse=True)
        line_text = _text(row)
        if line_text.replace(" ", "") == "דבריהסבר" and row[-1].left < middle < row[0].right:
            headings.append(max(w.bottom for w in row))
        if re.match(r"^(?:יוזמ(?:ים|ות|ת)?|יוזם|חברי הכנסת)\s*:", line_text):
            ends.append(min(w.top for w in row))
        words.extend(row)
    if not headings:
        return ""
    if max(headings) - min(headings) > 16:
        raise AmbiguousBillPages("Multiple explanatory-note sections on one PDF page")
    # The printed pagination lies below the content frame. Footnotes for the
    # bill start with a separate small marker at the right-hand bottom margin.
    start = max(headings)
    end = min((y for y in ends if y > start), default=height / 2 + 294.5)
    words = [w for w in words if start - 1 <= w.top < end
             and abs((w.left + w.right) / 2 - middle) <= 201]
    if not words:
        return ""
    height_median = statistics.median(w.bottom - w.top for w in words)
    small_markers = [w for w in words if w.top > height / 2 + 130 and w.left > right_edge - 7
                     and re.fullmatch(r"[\d*]+", w.text) and w.bottom - w.top < .77 * height_median]
    if small_markers:
        footnote_top = min(w.top for w in small_markers)
        words = [w for w in words if w.top < footnote_top - 1]
    right = [w for w in words if (w.left + w.right) / 2 >= middle]
    left = [w for w in words if (w.left + w.right) / 2 < middle]
    return "\n\n".join(filter(None, (_render_column(right, right_edge),
                                    _render_column(left, middle - 11.34))))


def page_indices(page_count, page_range=None):
    """Convert an inclusive, one-based source page range to PDF page indices."""
    if page_range is None:
        return range(page_count)
    if not isinstance(page_range, (tuple, list)) or len(page_range) != 2:
        raise ValueError("Expected a first and last PDF page")
    first, last = page_range
    if (type(first) is not int or type(last) is not int
            or not 1 <= first <= last <= page_count):
        raise ValueError(f"PDF page range {page_range!r} is outside 1–{page_count}")
    return range(first - 1, last)


def _cover_bill_count(page):
    """Count complete bill entries on a standard Knesset contents page."""
    rows = []
    for line in page.findall(".//{*}line"):
        words = sorted((_word(el) for el in line.findall("{*}word")), key=lambda w: -w.right)
        if words:
            rows.append((min(w.top for w in words), _text(words)))
    header_positions = [y for y, text in rows if text == "עמוד"]
    if len(header_positions) != 1:
        return None
    contents = " ".join(text for y, text in sorted(rows) if y > header_positions[0])
    # Each item ends with a run of dots (or cedilla glyphs in older font maps)
    # and a printed page number. Additional or unreadable entries need a range.
    entries = re.split(r"(?:[.¸]\s*){3,}\d+\b", contents)
    if len(entries) > 1 and contents.startswith("הצעת חוק") and not entries[-1].strip():
        return len(entries) - 1
    return None


def notes_from_pdf(path, page_range=None):
    try:
        result = subprocess.run(["pdftotext", "-bbox-layout", str(path), "-"],
                                check=True, capture_output=True)
    except FileNotFoundError as exc:
        raise RuntimeError("Install Poppler (poppler-utils) for PDF text extraction") from exc
    # Control glyphs in source documents may be invalid in the emitted XML.
    root = ElementTree.fromstring(CONTROL.sub(b"", result.stdout))
    pages = root.findall(".//{*}page")
    # A few fonts encode the visual parentheses literally. Self-contained
    # numbered clauses distinguish those fonts from PDFs that already mirror
    # their bracket glyphs. Require consistent evidence before changing them.
    tokens = [(w.text or "").strip() for w in root.findall(".//{*}word")]
    literal = sum(bool(re.fullmatch(r"\([0-9א-ת]{1,3}\)", t)) for t in tokens)
    mirrored = any(re.fullmatch(r"\)[0-9א-ת]{1,3}\(", t) for t in tokens)
    mirror = literal >= 2 and not mirrored
    sections = [_page_notes(pages[i], mirror) for i in page_indices(len(pages), page_range)]
    if page_range is None and len(pages) > 1:
        count = _cover_bill_count(pages[0])
        if count != 1 and (count is not None or any(sections)):
            raise AmbiguousBillPages("Select the bill's PDF pages before extracting this booklet")
    return "\n\n".join(filter(None, sections)) or None


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf")
    parser.add_argument("--pages", nargs=2, type=int, metavar=("FIRST", "LAST"),
                        help="inclusive physical PDF page numbers for this bill")
    args = parser.parse_args()
    try:
        print(notes_from_pdf(args.pdf, args.pages))
    except ValueError as exc:
        parser.error(str(exc))
