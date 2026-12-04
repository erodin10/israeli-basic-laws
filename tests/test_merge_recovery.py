from pathlib import Path
from unittest.mock import Mock
import json

import pytest

import merge_agent_results as merge


PRIMARY = "https://fs.knesset.gov.il/7/law/7_lst_5675022.pdf"
SUPPLEMENT = "https://fs.knesset.gov.il/7/law/7_ls1_290267.PDF"
PUBLISHED = "https://fs.knesset.gov.il/7/law/7_lsr_208438.pdf"


@pytest.fixture
def record(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    manifests = Path("agent-results")
    manifests.mkdir()
    (manifests / "bills.json").write_text(json.dumps([{
        "pub": "7_lsr_208438", "bill": 147450, "issue": "1071",
        "docs": [PRIMARY], "extra": [SUPPLEMENT],
    }]))
    Path("laws").mkdir()
    Path("laws/law.md").write_text(
        "---\ntitle: Law\namendments:\n"
        f"  - {{cite: cite, label: label, pdf: '{PUBLISHED}'}}\n---\n")
    folder = Path("explanatory-notes/law")
    folder.mkdir(parents=True)
    index = folder / "README.md"
    index.write_text(f"| label | [cite]({PUBLISHED}) | pending |\n")
    return folder / "cite_label.md", index


@pytest.mark.parametrize("partial", [False, True], ids=["new", "legacy-supplemental-only"])
def test_merge_retries_failed_primary_even_if_supplement_is_available(record, monkeypatch, partial):
    note, index = record
    if partial:
        note.write_text(f"# דברי הסבר – label\n- פרסום: cite ([PDF]({PUBLISHED}))\n"
                        f"- מסמכי הצעת החוק:\n  - <{SUPPLEMENT}>\n\n---\n\n{merge.SCAN_PLACEHOLDER}\n")
    before = note.read_bytes() if partial else None
    index_before = index.read_bytes()
    available = {PRIMARY: (False, None), SUPPLEMENT: (True, None)}
    calls = []

    def extract(url, pages=None, *, links_only=False, bill_id=None):
        calls.append((url, pages, links_only))
        return available[url]

    monkeypatch.setattr(merge, "extract", extract)
    monkeypatch.setattr(merge, "bill_page_range", lambda url, bill: (1, 2) if url == PRIMARY else None)
    merge.main()
    assert (note.read_bytes() if note.exists() else None) == before
    assert index.read_bytes() == index_before

    available[PRIMARY] = (True, "full text")
    merge.main()
    assert calls.count((PRIMARY, (1, 2), False)) == 2
    assert f"<{PRIMARY}> (עמודי PDF 1–2)" in note.read_text()
    assert f"<{PRIMARY}#page=1> (עמודי PDF 1–2)" in note.read_text()
    assert note.read_text().endswith("full text\n")
    assert "[קריאה](cite_label.md)" in index.read_text()
    count = len(calls)
    merge.main()
    assert len(calls) == count


def test_standalone_merge_refuses_new_publication_link_to_stale_note(record, monkeypatch):
    note, index = record
    old_url = PUBLISHED.replace("208438", "123456")
    note.write_text(f"# דברי הסבר – label\n- פרסום: cite ([PDF]({old_url}))\n\n---\n\ncurated")
    snapshot = note.read_bytes(), index.read_bytes()
    monkeypatch.setattr(merge, "extract", Mock(side_effect=AssertionError))
    with pytest.raises(ValueError, match="cannot reuse") as err:
        merge.main()
    assert old_url in str(err.value) and PUBLISHED in str(err.value)
    assert (note.read_bytes(), index.read_bytes()) == snapshot


def test_extractor_failure_remains_retryable(monkeypatch):
    monkeypatch.setattr(merge, "cached_document", lambda url: b"%PDF-1.4\n" + b"x" * 1000)
    monkeypatch.setattr(merge, "notes_from_pdf", Mock(side_effect=ValueError("ambiguous scope")))
    assert merge.extract(PRIMARY) == (False, None)
    monkeypatch.setattr(merge, "doc_to_text", lambda data, ext: None)
    assert merge.extract(PRIMARY.replace(".pdf", ".doc")) == (False, None)


def test_verified_transcription_requires_matching_official_bytes_and_repairs_partial_index(record, monkeypatch):
    import hashlib

    note, index = record
    manifest = Path("agent-results/bills.json")
    [entry] = json.loads(manifest.read_text())
    official = b"authenticated fixture"
    entry["verified_transcript"] = {
        "source": PRIMARY, "sha256": hashlib.sha256(official).hexdigest(),
        "path": "reviewed.md", "index_label": "קריאה (מההצעה לדיון מוקדם)",
    }
    manifest.write_text(json.dumps([entry]))
    reviewed = manifest.parent / "reviewed.md"
    reviewed.write_text(f"# דברי הסבר – label\n- פרסום: cite ([PDF]({PUBLISHED}))\n"
                        f"- מקור: [הצעה לדיון מוקדם]({PRIMARY})\n\n---\n\nreviewed transcription\n")
    original_index = index.read_bytes()
    monkeypatch.setattr(merge, "cached_document", lambda url: b"changed" if url == PRIMARY else None)
    with pytest.raises(ValueError, match="Official source changed"):
        merge.main()
    assert not note.exists() and index.read_bytes() == original_index

    monkeypatch.setattr(merge, "cached_document", lambda url: official if url == PRIMARY else None)
    merge.main()
    assert reviewed.read_bytes() == note.read_bytes()
    cell = "[קריאה (מההצעה לדיון מוקדם)](cite_label.md)"
    assert cell in index.read_text()
    monkeypatch.setattr(merge, "cached_document", lambda _: pytest.fail("unnecessary fetch"))
    for partial in ("[קישורים בלבד](cite_label.md)", "[קריאה](cite_label.md)", "pending"):
        index.write_text(index.read_text().replace(cell, partial))
        merge.main()
        assert cell in index.read_text()


@pytest.mark.parametrize("matches", [True, False])
def test_merge_limits_extraction_to_reviewed_word_source(record, monkeypatch, matches):
    note, index = record
    manifest = Path("agent-results/bills.json")
    [entry] = json.loads(manifest.read_text())
    word = PRIMARY.replace(".pdf", ".doc")
    entry["docs"] = [PRIMARY, word]
    manifest.write_text(json.dumps([entry]))
    monkeypatch.setattr(merge, "has_verified_scope", lambda url, bill: (url, bill) == (word, 147450))
    monkeypatch.setattr(merge, "cached_document", lambda url: b"%PDF-1.4\n" + b"x" * 1000)
    monkeypatch.setattr(merge, "notes_from_pdf", lambda *args, **kwargs: pytest.fail("unrestricted PDF"))
    monkeypatch.setattr(merge, "doc_to_text", lambda data, ext: "unfiltered text")

    def select(text, url, bill):
        assert (text, url, bill) == ("unfiltered text", word, 147450)
        if not matches:
            raise ValueError("unverified scope")
        return "scoped text"

    monkeypatch.setattr(merge, "notes_from_word", select)
    merge.main()
    if matches:
        assert note.read_text().endswith("scoped text\n")
        assert all(f"  - <{url}>" in note.read_text() for url in entry["docs"])
    else:
        assert not note.exists() and "| pending |" in index.read_text()
