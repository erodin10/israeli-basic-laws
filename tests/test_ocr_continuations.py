import json

import pytest

import ocr_notes as ocr


def test_scan_marks_do_not_hide_a_continuation_and_submission_ends_it():
    pages = [
        "דברי הסבר\nהקדמה",
        '-\n\n2.\nמטרתו של החוק המוצע בזה היא לקבוע בדומה לחוק הנ"ל, כי שופטים\n'
        'וקציני צבא לא יוכלו להצטרף לממשלה אלא בתום\n100\nיום לאחר שחדלו לכהן.\n'
        "הוגשה ליושב ראש הכנסת והסגנים\nביום ב׳",
    ]
    notes = ocr.notes_from_ocr(pages)
    assert notes.startswith("הקדמה\n\nמטרתו של החוק")
    assert notes.endswith("100\nיום לאחר שחדלו לכהן.")


@pytest.mark.parametrize("unknown_page", ["", "-\n", "ייתכן שהעמוד ממשיך את דברי ההסבר."])
def test_ambiguous_continuation_identifies_the_absolute_pdf_page(unknown_page):
    with pytest.raises(ocr.UncertainContinuation) as error:
        ocr.notes_from_ocr(["דברי הסבר\nפתיחה", unknown_page], first_page=40)
    assert error.value.page == 41


def test_incomplete_extraction_keeps_note_and_index_retryable(tmp_path, monkeypatch, capsys):
    primary = "https://fs.knesset.gov.il/12/law/12_ls1_123.pdf"
    directory = tmp_path / "law"
    directory.mkdir()
    note = directory / "note.md"
    index = directory / "README.md"
    note.write_text(f"  - <{primary}> (עמודי PDF 40–42)\n\n---\n\n{ocr.PLACEHOLDER}*\n")
    index.write_text("[קישורים בלבד](note.md)\n")
    original = note.read_bytes(), index.read_bytes()
    monkeypatch.setattr(ocr, "OUT", str(tmp_path))
    monkeypatch.setattr(ocr, "cached_document", lambda url: b"pdf")
    monkeypatch.setattr(ocr, "ocr_pdf", lambda data, page_range: ["דברי הסבר\nפתיחה", "עמוד נוסף"])

    ocr.main()

    assert (note.read_bytes(), index.read_bytes()) == original
    output = capsys.readouterr()
    assert primary in output.err and "PDF page 41" in output.err
    assert "'needs_review': 1" in output.out


@pytest.mark.parametrize("linked_primary", [False, True])
def test_researched_note_uses_only_its_primary_and_verified_pages(tmp_path, monkeypatch, linked_primary):
    monkeypatch.chdir(tmp_path)
    primary = "https://fs.knesset.gov.il/7/law/7_lst_5675022.pdf"
    supplement = "https://fs.knesset.gov.il/7/law/7_ls1_290267.PDF"
    published = "https://fs.knesset.gov.il/7/law/7_lsr_208438.pdf"
    manifests = tmp_path / "agent-results"
    manifests.mkdir()
    (manifests / "bills.json").write_text(json.dumps([{
        "pub": "7_lsr_208438", "bill": 147450, "docs": [primary], "extra": [supplement],
        "pages": [1, 2],
    }]))
    directory = tmp_path / "explanatory-notes" / "law"
    directory.mkdir(parents=True)
    note = directory / "note.md"
    index = directory / "README.md"
    primary_line = f"  - <{primary}>\n" if linked_primary else ""
    note.write_text(f"- פרסום: cite ([PDF]({published}))\n  - <{supplement}>\n{primary_line}"
                    f"\n---\n\n{ocr.PLACEHOLDER}*\n")
    index.write_text("[קישורים בלבד](note.md)\n")
    calls = []

    def recognize(data, page_range):
        calls.append((data, page_range))
        return ["דברי הסבר\nפתיחה", "מטרת ההצעה היא להסביר."]

    monkeypatch.setattr(ocr, "cached_document", lambda url: url)
    monkeypatch.setattr(ocr, "ocr_pdf", recognize)
    ocr.main()

    if linked_primary:
        assert calls == [(primary, [1, 2])]
        assert "מטרת ההצעה" in note.read_text()
        assert "(עמודי PDF 1–2)" in note.read_text()
    else:
        assert not calls
        assert ocr.PLACEHOLDER in note.read_text()


def test_unbounded_scan_cannot_replace_a_verified_word_source(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    word = "https://fs.knesset.gov.il/14/law/example.doc"
    scan = "https://fs.knesset.gov.il/14/law/example.pdf"
    published = "https://fs.knesset.gov.il/14/law/14_lsr_123.pdf"
    entry = {"pub": "14_lsr_123", "bill": 123, "docs": [word, scan]}
    directory = tmp_path / "explanatory-notes" / "law"
    directory.mkdir(parents=True)
    note = directory / "note.md"
    note.write_text(f"- פרסום: cite ([PDF]({published}))\n  - <{word}>\n  - <{scan}>\n"
                    f"\n---\n\n{ocr.PLACEHOLDER}*\n")
    original = note.read_bytes()
    monkeypatch.setattr(ocr, "read_research_manifests", lambda: ([entry], {}))
    monkeypatch.setattr(ocr, "has_verified_scope", lambda url, bill: url == word)
    monkeypatch.setattr(ocr, "cached_document", lambda url: pytest.fail(f"Unbounded substitute: {url}"))
    ocr.main()
    assert note.read_bytes() == original
