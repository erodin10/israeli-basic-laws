import pytest
import yaml

import fetch_explanatory_notes as fetch


PUBLISHED = "https://fs.knesset.gov.il/7/law/7_lsr_208438.pdf"


def run_law(monkeypatch, tmp_path, amendments):
    monkeypatch.chdir(tmp_path)
    law = tmp_path / "law.md"
    metadata = yaml.safe_dump({"title": "חוק לדוגמה", "amendments": amendments}, allow_unicode=True)
    law.write_text(f"---\n{metadata}---\n", encoding="utf-8")
    monkeypatch.setattr(fetch, "OUT", tmp_path / "notes")
    monkeypatch.setattr(fetch.sys, "argv", ["fetch_explanatory_notes", str(law)])
    fetch.main()
    return tmp_path / "notes" / "law"


def test_retry_after_outage_and_match_exact_document(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "CACHE", tmp_path)
    (tmp_path / "docbill_7_lsr_208438.json").write_text("[]")
    similar = {"BillID": 1, "FilePath": PUBLISHED.replace("438.", "4380.")}
    exact = {"BillID": 2, "FilePath": PUBLISHED.upper()}
    pages = iter([None, {"value": [similar], "odata.nextLink": "?page=2"}, {"value": [exact]}])
    monkeypatch.setattr(fetch, "get", lambda url: next(pages))

    with pytest.raises(RuntimeError, match="OData request failed"):
        fetch.bill_for_pdf(PUBLISHED)
    assert fetch.bill_for_pdf(PUBLISHED) == 2
    # This lookup must now use the complete cached result.
    assert fetch.bill_for_pdf(PUBLISHED) == 2


def test_partial_bill_lookup_is_retryable(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "CACHE", tmp_path)
    (tmp_path / "bill_2.json").write_text('{"bill": [{"Name": "old"}], "docs": []}')
    bill = {"value": [{"Name": "bill"}]}
    doc = {"FilePath": "https://example.org/bill.pdf", "GroupTypeDesc": "קריאה הראשונה"}
    replies = iter([bill, None, bill, {"value": [doc]}])
    monkeypatch.setattr(fetch, "get", lambda url: next(replies))

    with pytest.raises(RuntimeError, match="OData request failed"):
        fetch.first_reading(2)
    assert fetch.first_reading(2) == ({"Name": "bill"}, [doc])


def test_rebuild_keeps_curated_text_and_index_label(tmp_path, monkeypatch):
    directory = tmp_path / "notes" / "law"
    directory.mkdir(parents=True)
    amendments = []
    cells = []
    originals = {}
    for label, cell_label in [("תיקון (הוראת שעה)", "קריאה (OCR, מהצעת האב)"),
                              ("הוראות מעבר", "הצגה בכנסת (קישורים)")]:
        cite = 'ס"ח תשכ"ח, 232'
        amendments.append({"label": label, "cite": cite, "pdf": PUBLISHED})
        name = fetch.slug(f"{cite} {label}") + ".md"
        originals[name] = f"# דברי הסבר – {label}\n- פרסום: {cite} ([PDF]({PUBLISHED}))\n\n---\nטקסט בדוק"
        (directory / name).write_text(originals[name], encoding="utf-8")
        cells.append(f"[{cell_label}]({name})")
    (directory / "README.md").write_text("\n".join(f"| x | y | {cell} |" for cell in cells))
    monkeypatch.setattr(fetch, "bill_for_pdf", lambda url: pytest.fail("unexpected lookup"))

    amendments.extend([{"label": "עדכון סכום", "cite": 'י"פ תשפ"ה, 2249'},
                       {"label": "עתירה", "cite": "בג״ץ 2412/23"}])
    run_law(monkeypatch, tmp_path, amendments)
    index = (directory / "README.md").read_text()
    assert all(cell in index for cell in cells)
    assert '| הודעה |' in index and '| פסק דין |' in index
    assert all((directory / name).read_text() == content for name, content in originals.items())


@pytest.mark.parametrize(("extension", "expected"), [("PDF", "PDF"), ("docx", "Word"), ("rtf", "RTF")])
def test_new_note_identifies_its_source_format(tmp_path, monkeypatch, extension, expected):
    doc = {"FilePath": f"https://example.org/bill.{extension}"}
    monkeypatch.setattr(fetch, "bill_for_pdf", lambda url: 1)
    monkeypatch.setattr(fetch, "first_reading", lambda bill_id: ({"Name": "bill"}, [doc]))
    monkeypatch.setattr(fetch, "cached_document", lambda url: b"document")
    monkeypatch.setattr(fetch, "notes_from_pdf", lambda path, page_range=None: "הסבר")
    monkeypatch.setattr(fetch, "doc_to_text", lambda data, ext: "דברי הסבר\nהסבר")

    cite = 'ס"ח תשפ"ו, 1'
    directory = run_law(monkeypatch, tmp_path, [{"label": "תיקון", "cite": cite, "pdf": PUBLISHED}])
    note = directory / (fetch.slug(f"{cite} תיקון") + ".md")
    assert f"מקובץ {expected} של הצעת החוק" in note.read_text()
    assert f"[קריאה]({note.name})" in (directory / "README.md").read_text()


@pytest.mark.parametrize("pdf_available", [True, False])
def test_linux_without_converter_tries_remaining_documents(tmp_path, monkeypatch, capsys, pdf_available):
    docs = [{"FilePath": "https://example.org/bill.doc"}]
    if pdf_available:
        docs.append({"FilePath": "https://example.org/bill.pdf"})
    monkeypatch.setattr(fetch.shutil, "which", lambda name: None)
    monkeypatch.setattr(fetch, "bill_for_pdf", lambda url: 1)
    monkeypatch.setattr(fetch, "first_reading", lambda bill_id: ({"Name": "bill"}, docs))
    monkeypatch.setattr(fetch, "cached_document", lambda url: b"document")
    monkeypatch.setattr(fetch, "notes_from_pdf", lambda path, page_range=None: "הסבר")
    directory = run_law(monkeypatch, tmp_path, [{"label": "תיקון", "cite": "1", "pdf": PUBLISHED}])

    assert "install LibreOffice Writer" in capsys.readouterr().err
    if pdf_available:
        assert "מקובץ PDF" in (directory / "1_תיקון.md").read_text()
    else:
        assert not (directory / "1_תיקון.md").exists()
        assert "לא ניתן היה לקרוא" in (directory / "README.md").read_text()


def test_rebuild_restores_lost_links_only_index_cell(tmp_path, monkeypatch):
    directory = tmp_path / "notes" / "law"
    directory.mkdir(parents=True)
    note = directory / "1_תיקון.md"
    note.write_text(f"# דברי הסבר – תיקון\n- פרסום: 1 ([PDF]({PUBLISHED}))\n"
                    "\n---\n\n*הטקסט לא חולץ (סריקה). ראו הקישורים לעיל.*\n")
    monkeypatch.setattr(fetch, "bill_for_pdf", lambda url: pytest.fail("unexpected lookup"))
    run_law(monkeypatch, tmp_path, [{"label": "תיקון", "cite": "1", "pdf": PUBLISHED}])
    assert f"[קישורים בלבד]({note.name})" in (directory / "README.md").read_text()


@pytest.mark.parametrize("extension", ["doc", "docx", "rtf"])
def test_libreoffice_extracts_anchored_text_boxes_once(tmp_path, monkeypatch, extension):
    from zipfile import ZipFile

    source = f"https://example.org/proposal.{extension}"
    # LibreOffice's Word export represents the same anchored frame in both
    # DrawingML and VML. Its plain-text export omits both representations.
    frame = """<w:txbxContent>
        <w:p><w:r><w:t>דברי </w:t></w:r><w:r><w:t>הסבר</w:t></w:r></w:p>
        <w:p><w:r><w:t>ראשון</w:t><w:br/><w:t>שני</w:t></w:r></w:p>
    </w:txbxContent>"""
    document = f"""<w:document
        xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">
        <w:body><w:p><w:r><w:t>הצעת חוק</w:t></w:r></w:p>
        <w:p><w:r><mc:AlternateContent>
        <mc:Choice><w:drawing>{frame}</w:drawing></mc:Choice>
        <mc:Fallback><w:pict>{frame}</w:pict></mc:Fallback>
        </mc:AlternateContent></w:r></w:p>
        <w:p><w:r><w:t>סיום</w:t></w:r></w:p></w:body></w:document>"""

    def simulate(command, **kwargs):
        assert command[0] == "/bin/soffice"
        assert command[-1].name == "bill." + extension
        assert command[command.index("--convert-to") + 1] == "docx"
        out = command[command.index("--outdir") + 1] / "bill.docx"
        assert out != command[-1]
        with ZipFile(out, "w") as archive:
            archive.writestr("word/document.xml", document)
        return fetch.subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(fetch.shutil, "which", lambda name: "/bin/soffice" if name == "soffice" else None)
    monkeypatch.setattr(fetch.subprocess, "run", simulate)
    monkeypatch.setattr(fetch, "bill_for_pdf", lambda url: 1)
    monkeypatch.setattr(fetch, "first_reading", lambda bill: ({}, [{"FilePath": source}]))
    monkeypatch.setattr(fetch, "cached_document", lambda url: b"source document")

    directory = run_law(monkeypatch, tmp_path, [{"label": "תיקון", "cite": "1", "pdf": PUBLISHED}])
    body = (directory / "1_תיקון.md").read_text().split("\n---\n")[1]
    assert body.split() == ["ראשון", "שני", "סיום"]


def test_html_or_incomplete_pdf_is_retried_even_if_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "CACHE", tmp_path)
    path = tmp_path / "bill.pdf"
    path.write_bytes(b"<html>temporarily unavailable</html>")
    good = b"%PDF-1.4\nbody\n%%EOF\n"
    replies = iter([b"%PDF-1.4\ntruncated", good])
    monkeypatch.setattr(fetch, "get", lambda url, binary: next(replies))
    url = "https://example.org/bill.pdf"

    assert fetch.cached_document(url) is None
    assert fetch.cached_document(url) == good
    assert fetch.cached_document(url) == good
    assert path.read_bytes() == good


def test_fetch_defers_booklets_with_restricted_scope(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    research = tmp_path / "agent-results"
    research.mkdir()
    (research / "bills.json").write_text('[{"pub":"7_lsr_208438","pages":[2,3]}]')
    monkeypatch.setattr(fetch, "bill_for_pdf", lambda _: pytest.fail("used unrestricted source"))
    directory = run_law(monkeypatch, tmp_path, [{"label": "תיקון", "cite": "1", "pdf": PUBLISHED}])
    assert "ממתין לעיבוד מסמכי המקור" in (directory / "README.md").read_text()
    assert list(directory.glob("*.md")) == [directory / "README.md"]


def test_notes_heading_is_distinct_from_a_reference_in_legislative_text():
    assert fetch.notes_section("כאמור בדברי הסבר קודמים\nנוסח הסעיף") is None
    assert fetch.notes_section("הצעת חוק\nדברי הסבר: טקסט ההסבר") == "טקסט ההסבר"
    assert fetch.notes_section("הצעת חוק\nדברי־הסבר\nטקסט ההסבר") == "טקסט ההסבר"


@pytest.mark.parametrize("legacy", [False, True], ids=["corrected-pdf", "unidentified-legacy-note"])
def test_fetch_rejects_unverified_note_without_touching_it_or_index(tmp_path, monkeypatch, legacy):
    directory = tmp_path / "notes" / "law"
    directory.mkdir(parents=True)
    previous = PUBLISHED.replace("208438", "123456")
    note = directory / "1_תיקון.md"
    header = "" if legacy else f"# דברי הסבר – תיקון\n- פרסום: 1 ([PDF]({previous}))\n\n---\n"
    note.write_text(header + "תמלול שנבדק")
    index = directory / "README.md"
    index.write_text(f"| תיקון | [1]({previous}) | [קריאה]({note.name}) |\n")
    snapshot = (note.read_bytes(), index.read_bytes())
    with pytest.raises(ValueError, match="cannot reuse") as err:
        run_law(monkeypatch, tmp_path, [{"label": "תיקון", "cite": "1", "pdf": PUBLISHED}])
    assert str(note) in str(err.value) and PUBLISHED in str(err.value)
    assert (note.read_bytes(), index.read_bytes()) == snapshot


def test_fetch_extracts_and_cites_verified_pdf_pages(tmp_path, monkeypatch):
    source = "https://example.org/bill.pdf"
    monkeypatch.setattr(fetch, "bill_for_pdf", lambda url: 1)
    docs = [{"FilePath": "https://example.org/bill.doc"}, {"FilePath": source}]
    monkeypatch.setattr(fetch, "first_reading", lambda bill: ({}, docs))
    def checked_source(url):
        assert url == source
        return b"document"
    monkeypatch.setattr(fetch, "cached_document", checked_source)
    monkeypatch.setattr(fetch, "bill_page_range", lambda url, bill: (2, 3) if (url, bill) == (source, 1) else None)

    def extract(path, page_range):
        assert page_range == (2, 3)
        return "verified text"

    monkeypatch.setattr(fetch, "notes_from_pdf", extract)
    directory = run_law(monkeypatch, tmp_path, [{"label": "תיקון", "cite": "1", "pdf": PUBLISHED}])
    assert f"({source}#page=2) (עמודי PDF 2–3) (Knesset BillID 1)" in (directory / "1_תיקון.md").read_text()


def test_fetch_prefers_word_when_no_pdf_has_a_verified_scope(tmp_path, monkeypatch):
    word = "https://example.org/bill.doc"
    docs = [{"FilePath": word}, {"FilePath": "https://example.org/bill.pdf"}]
    monkeypatch.setattr(fetch, "bill_for_pdf", lambda url: 1)
    monkeypatch.setattr(fetch, "first_reading", lambda bill: ({}, docs))
    monkeypatch.setattr(fetch, "cached_document", lambda url: b"document")
    monkeypatch.setattr(fetch, "doc_to_text", lambda data, ext: "דברי הסבר\nהטקסט")
    monkeypatch.setattr(fetch, "notes_from_pdf", lambda *args, **kwargs: pytest.fail("unexpected PDF read"))

    directory = run_law(monkeypatch, tmp_path, [{"label": "תיקון", "cite": "1", "pdf": PUBLISHED}])
    note = (directory / "1_תיקון.md").read_text()
    assert f"[bill.doc]({word})" in note and note.endswith("הטקסט\n")


@pytest.mark.parametrize("matches", [True, False])
def test_fetch_uses_verified_word_boundaries_across_converters(tmp_path, monkeypatch, matches):
    source = "https://example.org/booklet.doc"
    alternatives = ["https://example.org/other.doc", "https://example.org/other.pdf"]
    docs = [{"FilePath": url} for url in alternatives + [source]]
    monkeypatch.setattr(fetch, "bill_for_pdf", lambda url: 123)
    monkeypatch.setattr(fetch, "first_reading", lambda bill: ({}, docs))
    monkeypatch.setattr(fetch, "has_word_scope", lambda url, bill: (url, bill) == (source, 123))
    monkeypatch.setattr(fetch, "cached_document", lambda url: b"doc" if url == source else pytest.fail(url))
    monkeypatch.setattr(fetch, "doc_to_text", lambda data, ext: "converted on any platform")

    def select(text, url, bill):
        assert (text, url, bill) == ("converted on any platform", source, 123)
        if not matches:
            raise ValueError("missing section boundary")
        return "only the selected bill"

    monkeypatch.setattr(fetch, "notes_from_word", select)
    directory = run_law(monkeypatch, tmp_path, [{"label": "תיקון", "cite": "1", "pdf": PUBLISHED}])
    note = directory / "1_תיקון.md"
    if matches:
        assert note.read_text().endswith("only the selected bill\n")
    else:
        assert not note.exists() and "לא ניתן היה לקרוא" in (directory / "README.md").read_text()
