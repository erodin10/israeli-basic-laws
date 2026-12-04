import subprocess
from unittest.mock import Mock

import pytest

import build_basic_laws as build


def test_revision_cache_refreshes_when_wikisource_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "CACHE", tmp_path)

    def page(*ids):
        revisions = [{"revid": i, "timestamp": f"2025-01-0{i}T12:00:00Z",
                      "slots": {"main": {"content": f"revision {i}"}}} for i in ids]
        return {"query": {"pages": [{"revisions": revisions}]}}

    api = Mock(side_effect=[page(1), page(1), page(2), page(1, 2)])
    monkeypatch.setattr(build, "api", api)
    title = "חוק-יסוד: הכנסת"
    assert [r["id"] for r in build.fetch_revisions(title)] == [1]
    assert [r["id"] for r in build.fetch_revisions(title)] == [1]
    assert [r["id"] for r in build.fetch_revisions(title)] == [1, 2]
    assert [call.kwargs["rvprop"] for call in api.call_args_list] == [
        "ids|timestamp|user|comment|content", "ids", "ids", "ids|timestamp|user|comment|content",
    ]


def test_publication_year_applies_only_to_page_references():
    def citation(ref):
        return "{{ח:תיבה|" + ref + "|label}}"

    refs = ["ס״ח תשס״ח, 626", "תשפ״ג, 548, 549", "בג״ץ 5658/23", "550", "XII",
            "י״פ תשע״ג, 214", "2504", "תשע״ד, 3128", "ס״ח תשפ״ד, 278"]
    assert [a["cite"] for a in build.amendments("".join(map(citation, refs)))] == [
        'ס"ח תשס"ח, 626', 'ס"ח תשפ"ג, 548, 549', 'בג"ץ 5658/23', 'ס"ח תשפ"ג, 550',
        'ס"ח תשפ"ג, XII', 'י"פ תשע"ג, 214', 'י"פ תשע"ג, 2504', 'י"פ תשע"ד, 3128',
        'ס"ח תשפ"ד, 278',
    ]


def test_historical_citations_with_definite_article_and_page_marker():
    # Knesset Wikisource revision 564653 uses both longhand and bare pages.
    source = """{{ח:תיבה|ס״ח התשי״ח, עמ׳ 69|חוק-יסוד: הכנסת}};
{{ח:תיבה|ס״ח התשי״ט, 146|תיקון מס׳ 1}},
{{ח:תיבה|158|תיקון מס׳ 2}}, {{ח:תיבה|210|תיקון מס׳ 3}}"""
    assert [entry["cite"] for entry in build.amendments(source)] == [
        """ס"ח התשי"ח, עמ' 69""", 'ס"ח התשי"ט, 146', 'ס"ח התשי"ט, 158', 'ס"ח התשי"ט, 210',
    ]


def test_torah_study_publication_uses_the_gazette_page_not_the_issue():
    title = "חוק-יסוד: לימוד תורה"
    source = '{{ח:תיבה|ס״ח תשפ״ו, 3543|' + title + '}}{{ח:סוגר}}'
    text, citations = build.render_revision(title, source)
    assert 'ס"ח תשפ"ו, 752' in text
    assert citations == [{"cite": 'ס"ח תשפ"ו, 752', "label": title,
                          "url": "https://fs.knesset.gov.il/25/law/25_lsr_14112739.pdf"}]
    assert build.render_revision("חוק-יסוד: הכנסת", source)[1][0]["cite"] == 'ס"ח תשפ"ו, 3543'
    corrected = source.replace("3543", "752").replace(title + "}}", title + "|https://example.org/new.pdf}}")
    assert build.render_revision(title, corrected)[1][0]["url"] == "https://example.org/new.pdf"


@pytest.mark.parametrize("existing_empty", [False, True])
def test_metadata_correction_is_committed_in_clean_git_environment(tmp_path, monkeypatch, existing_empty):
    title = "חוק-יסוד: השפיטה"
    original = "{{ח:תיבה|תשפ״ג, 548|label|https://example.org/old.pdf}}{{ח:סוגר}}\n" + "legal text " * 10
    corrected = original.replace("old.pdf", "new.pdf")
    revisions = [
        {"ts": f"2025-01-0{i}T12:00:00Z", "user": "editor", "comment": "", "id": i, "text": text}
        for i, text in enumerate((original, corrected, corrected + "<!-- wiki cleanup -->"), 1)
    ]
    out = tmp_path / "out"
    if existing_empty:
        out.mkdir()
    monkeypatch.setattr(build.sys, "argv", ["build_basic_laws.py", str(out)])
    monkeypatch.setattr(build, "list_basic_laws", lambda: [title])
    monkeypatch.setattr(build, "fetch_revisions", lambda _: revisions)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    for key in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(key, raising=False)

    build.main()

    law = out / "laws" / build.slug(title)
    assert "new.pdf" in law.read_text(encoding="utf-8")
    assert "oldid=2" in law.read_text(encoding="utf-8")
    count = subprocess.check_output(["git", "-C", out, "rev-list", "--count", "HEAD", "--", law])
    assert count.strip() == b"2"
    assert subprocess.check_output(["git", "-C", out, "log", "-1", "--format=%s"]).strip() == b"Add README"


def test_rebuild_preserves_existing_output_files(tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    original = out / "README.md"
    original.write_text("keep this")
    monkeypatch.setattr(build.sys, "argv", ["build_basic_laws.py", str(out)])
    monkeypatch.setattr(build, "list_basic_laws", lambda: [])

    with pytest.raises(SystemExit, match="empty"):
        build.main()

    assert original.read_text() == "keep this"
    assert not (out / ".git").exists()


@pytest.mark.parametrize("existing_empty", [False, True])
def test_output_filled_during_fetch_is_preserved(tmp_path, monkeypatch, existing_empty):
    out = tmp_path / "out"
    if existing_empty:
        out.mkdir()

    def fill_destination():
        out.mkdir(exist_ok=True)
        (out / "README.md").write_text("concurrent file")
        return []

    monkeypatch.setattr(build.sys, "argv", ["build_basic_laws.py", str(out)])
    monkeypatch.setattr(build, "list_basic_laws", fill_destination)
    with pytest.raises(SystemExit, match="Could not publish"):
        build.main()

    assert (out / "README.md").read_text() == "concurrent file"
    assert list(out.iterdir()) == [out / "README.md"]
