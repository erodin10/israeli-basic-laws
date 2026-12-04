import subprocess
from xml.etree import ElementTree as ET

import pytest

from pdf_notes import AmbiguousBillPages, _page_notes, _word, bill_page_range, notes_from_pdf, page_indices


def line(page, y, words):
    block = ET.SubElement(page, "line")
    for x, end, text in words:
        element = ET.SubElement(block, "word", xMin=str(x), xMax=str(end), yMin=str(y), yMax=str(y + 10))
        element.text = text
    return block


def source_page():
    return ET.Element("page", width="481.89", height="680.315")


def heading(page, y=190):
    line(page, y, [(211, 238, "רבסה"), (243, 270, "ירבד")])


def test_bounded_page_in_reading_order():
    page = source_page()
    line(page, 110, [(300, 350, "רבסה ירבד ורכזוה")])
    assert not _page_notes(page)
    heading(page, 183)
    heading(page, 190)
    left = [(80, 110, "לאמש רוט")]
    right = [(252, 285, "קוחל"), (289, 318, ")א(א7"), (392, 420, "ףיעס")]
    line(page, 202, left)
    line(page, 202, right)
    line(page, 202, right)  # identical glyphs painted twice
    line(page, 212, [(252, 281, "2691/06"), (291, 319, 'ץ"גב')])
    line(page, 320, [(200, 260, ":םימזוי")])
    line(page, 333, [(270, 315, "תסנכה ירבח")])
    assert _page_notes(page) == 'סעיף 7א(א) לחוק בג"ץ 2691/06\n\nטור שמאל'


def test_multiline_margin_label_does_not_split_the_prose():
    page = source_page()
    heading(page)
    line(page, 210, [(390, 405, "טסקט"), (416, 439, "םיפיעס")])
    line(page, 220, [(390, 405, "ךשמה"), (416, 439, "4 דע 1")])
    assert _page_notes(page) == "**סעיפים 1 עד 4**\n\nטקסט המשך"


def test_mixed_section_page_requires_specific_selection():
    page = source_page()
    heading(page, 190)
    heading(page, 350)
    with pytest.raises(ValueError, match="Multiple"):
        _page_notes(page)


@pytest.mark.parametrize(("visual", "logical"), [
    (")א(א36", "36א(א)"), ("20.5.2008", "20.5.2008"),
    ("6,100,322", "6,100,322"), ("ךותמ ,18,857", "18,857, מתוך"),
    ("COVID- 19", "COVID-19"), (":דוסי־קוחל א36", "36א לחוק־יסוד:"),
])
def test_visual_tokens_keep_ltr_runs(visual, logical):
    element = line(source_page(), 10, [(1, 25, visual)])[0]
    assert _word(element).text == logical


def test_source_font_with_literal_parentheses(monkeypatch):
    root = ET.Element("pdf")
    page = source_page()
    root.append(page)
    line(page, 30, [(50, 65, "(1)"), (80, 95, "(2)")])
    heading(page)
    line(page, 205, [(260, 278, "(1)"), (283, 312, "ףיעס")])
    xml = ET.tostring(root, encoding="utf-8")
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess([], 0, xml))
    assert notes_from_pdf("source.pdf", [1, 1]) == "סעיף (1)"


def test_page_selection_uses_inclusive_pdf_numbers():
    assert list(page_indices(45, [40, 42])) == [39, 40, 41]
    assert list(page_indices(1, [1, 1])) == [0]
    assert list(page_indices(2)) == [0, 1]


@pytest.mark.parametrize("bounds", [(0, 1), (2, 1), (2, 4), (2,), ("1", 2), (True, 1)])
def test_invalid_page_range_is_rejected(bounds):
    with pytest.raises(ValueError):
        page_indices(3, bounds)


def test_sibling_bills_on_separate_pages_require_the_correct_range(monkeypatch):
    # Word order and printed page numbers from the contents of Knesset issue 511.
    cover = source_page()
    line(cover, 291, [(400, 430, "דומע")])
    line(cover, 310, [(40, 51, "42"), (52, 200, ". . . ."), (201, 435, "הנידמה אישנ :דוסי־קוח תעצה")])
    line(cover, 326, [(40, 51, "43"), (52, 200, ". . . ."), (201, 435, "הנידמה רקבמ קוח תעצה")])

    root = ET.Element("doc")
    root.append(cover)
    for phrase in ["הנידמה אישנ", "הנידמה רקבמ"]:
        page = source_page()
        heading(page)
        line(page, 212, [(250, 350, phrase)])
        root.append(page)

    def poppler(*args, **kwargs):
        return subprocess.CompletedProcess([], 0, ET.tostring(root, encoding="utf-8"))

    monkeypatch.setattr(subprocess, "run", poppler)
    url = "https://fs.knesset.gov.il//19/law/19_ls1_241242.PDF#page=2"
    assert bill_page_range(url, 479138) == (2, 2)
    assert bill_page_range(url, 999999) is None
    with pytest.raises(AmbiguousBillPages):
        notes_from_pdf("issue-511.pdf")
    assert notes_from_pdf("issue-511.pdf", bill_page_range(url, 479138)) == "נשיא המדינה"

    # The same split across pages in a single-bill issue is a valid continuation.
    cover.remove(cover[-1])
    root[-1][-1][0].text = "הריחבה ךילה"
    assert notes_from_pdf("single-bill.pdf") == "נשיא המדינה\n\nהליך הבחירה"

    root.remove(cover)
    with pytest.raises(AmbiguousBillPages):
        notes_from_pdf("unidentified-extract.pdf")

    # A readable multi-bill cover on a scan must not fall through to whole-file OCR.
    line(cover, 326, [(40, 51, "43"), (52, 200, ". . . ."), (201, 435, "ףסונ קוח תעצה")])
    root.clear()
    root.extend([cover, source_page()])
    with pytest.raises(AmbiguousBillPages):
        notes_from_pdf("scanned-booklet.pdf")
