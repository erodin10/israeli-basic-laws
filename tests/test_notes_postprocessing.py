"""Regression tests for the research manifests, page bounds and OCR fallbacks."""
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

import merge_agent_results as merge
import ocr_notes as ocr


BILL_PDF = "https://fs.knesset.gov.il/12/law/12_ls1_565878.pdf"


@pytest.mark.parametrize("mixed", [False, True], ids=["plenary-fallback", "mixed-bill-scan"])
def test_merge_handles_the_research_manifests(tmp_path, monkeypatch, mixed):
    monkeypatch.chdir(tmp_path)
    results = Path("agent-results")
    results.mkdir()
    (results / "A.json").write_text(json.dumps([{
        "pub": "published", "bill": 123, "issue": "123",
        "docs": [BILL_PDF], "pages": [40, 42], "mixed_bills": mixed,
    }]))
    plenary_url = "https://fs.knesset.gov.il/12/Plenum/12_ptm_example.pdf#page=8"
    (results / "D.json").write_text(json.dumps({
        "plenary": {} if mixed else {"law/citation_label.md": [["דיון", plenary_url]]},
    }))
    Path("laws").mkdir()
    Path("laws/law.md").write_text(
        "---\ntitle: Law\namendments:\n"
        "  - {cite: citation, label: label, pdf: 'https://example.test/published.pdf'}\n---\n"
    )
    law_dir = Path("explanatory-notes/law")
    law_dir.mkdir(parents=True)
    index = law_dir / "README.md"
    row = "| label | [citation](https://example.test/published.pdf) | missing |\n"
    index.write_text(row * 2)

    extract = Mock(return_value=(True, None))
    monkeypatch.setattr(merge, "extract", extract)
    merge.main()
    note_file = law_dir / "citation_label.md"
    note = note_file.read_text()
    extract.assert_called_once_with(BILL_PDF, [40, 42], links_only=mixed, bill_id=123)
    assert "עמודי PDF 40–42" in note
    if mixed:
        assert "דברי הסבר לכמה הצעות" in note
        assert ocr.PLACEHOLDER not in note
        assert "[קישורים בלבד](citation_label.md)" in index.read_text()
    else:
        assert f"<{plenary_url}>" in note
        assert "[הצגה בכנסת (קישורים)](citation_label.md)" in index.read_text()
    index.write_text(index.read_text().splitlines(keepends=True)[0] + row)
    merge.main()
    assert "missing" not in index.read_text()
    assert note_file.read_text() == note
    assert extract.call_count == 1


def test_merge_limits_pdf_extractor_to_selected_pages(monkeypatch):
    monkeypatch.setattr(merge, "cached_document", lambda *_: b"%PDF-1.4\n" + b"x" * 500)
    read = Mock(return_value="selected notes")
    monkeypatch.setattr(merge, "notes_from_pdf", read)

    assert merge.extract(BILL_PDF, [40, 42]) == (True, "selected notes")
    assert read.call_args.kwargs == {"page_range": [40, 42]}


def test_ocr_tries_preliminary_bill_after_main_bill_and_records_the_source(tmp_path, monkeypatch):
    law_dir = tmp_path / "law"
    law_dir.mkdir()
    filename = law_dir / "note.md"
    preliminary = BILL_PDF.replace("_ls1_", "_lst_")
    filename.write_text(
        f"  - <{preliminary}>\n  - <{BILL_PDF}> (עמודי PDF 40–42)\n"
        "---\n\n" + ocr.PLACEHOLDER + "*\n"
    )
    index = law_dir / "README.md"
    index.write_text("[קישורים בלבד](note.md)\n")
    monkeypatch.setattr(ocr, "OUT", str(tmp_path))
    monkeypatch.setattr(ocr, "cached_document", lambda url: url.rsplit("/", 1)[-1])
    attempts = []

    def recognize(data, page_range):
        attempts.append((data, page_range))
        return ["דברי הסבר\nהטקסט הנכון"] if "_lst_" in data else []

    monkeypatch.setattr(ocr, "ocr_pdf", recognize)
    ocr.main()
    assert attempts == [("12_ls1_565878.pdf", (40, 42)), ("12_lst_565878.pdf", None)]
    assert "12_lst_565878.pdf (קריאה טרומית)" in filename.read_text()
    assert "הטקסט הנכון" in filename.read_text()
    assert "[קריאה (OCR)](note.md)" in index.read_text()


def test_ocr_stops_at_next_bill_even_if_it_has_notes_on_later_pages():
    assert ocr.notes_from_ocr([
        "דברי הסבר\nהערה ראשונה",
        "דברי הסבר\nהמשך ההערה\n[493]\nכותרת אחרת",
        "דברי הסבר\nהערה על הצעה אחרת",
    ]) == "הערה ראשונה\n\nהמשך ההערה"
    assert ocr.notes_from_ocr([
        "דברי הסבר\nהערה ראשונה",
        "[493]\nכותרת אחרת\nדברי הסבר\nהערה על הצעה אחרת",
    ]) == "הערה ראשונה"


def test_citing_a_bill_in_a_footnote_does_not_end_the_notes():
    assert ocr.notes_from_ocr([
        "דברי הסבר\nהערה\n* הצעת חוק מס׳ י״ג של חבר הכנסת",
        "דברי הסבר\nהמשך ההערה",
    ]).endswith("המשך ההערה")


def test_ocr_continues_on_an_unheaded_notes_page_but_skips_bill_clauses():
    result = ocr.notes_from_ocr([
        "דברי הסבר\nראשית ההסבר",
        "מוצע לקבוע הוראת מעבר.\nהיא נדרשת מאחר שזו שנת בחירות.",
        "12. בסעיף 3 לחוק העיקרי, המילה תימחק.",
        "מוצע לקבוע הוראה בעמוד מאוחר שאין לו כותרת.",
    ])
    assert result == "ראשית ההסבר\n\nמוצע לקבוע הוראת מעבר.\nהיא נדרשת מאחר שזו שנת בחירות."
