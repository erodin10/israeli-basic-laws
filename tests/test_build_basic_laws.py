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


def test_compound_clause_labels_nest_text_at_the_deepest_level():
    source = """{{ח:תת|(ב)|(1)|(א)}} ראשון
{{ח:תתתת|(ב)|(1)}} שני
{{ח:תתתתת|(2)}} שלישי
{{ח:תתת|(2)}} רביעי
{{ח:תת|(ג1)|(1)}} חמישי
{{ח:תתת|(2)}} שישי"""
    assert [line for line in build.wiki_to_md(source).splitlines() if line] == [
        "- (ב)", "  - (1)", "    - (א) ראשון", "    - (ב)",
        "      - (1) שני", "      - (2) שלישי", "  - (2) רביעי",
        "- (ג1)", "  - (1) חמישי", "  - (2) שישי",
    ]


def test_compound_clauses_do_not_treat_named_or_other_arguments_as_labels():
    source = "{{ח:תת|(ד)|id=anchor|(1)|non-label|(2)}} נוסח"
    assert build.wiki_to_md(source) == "- (ד)\n  - (1) נוסח\n"


def test_judiciary_gazette_overlay_is_revision_scoped():
    title = "חוק-יסוד: השפיטה"
    raw = """{{ח:סעיף|4|מינוי שופטים}}
{{ח:תת}} {{ח:הערה|(החל מיום תחילת כהונתה של הכנסת העשרים ושש):}}
{{ח:תתת|(1)}} הוועדה תהיה של תשעה חברים
{{ח:תת|(ג)}} הועדה רשאית לפעול אף אם פחת מספר חבריה, כל עוד לא פחת משבעה.
{{ח:סעיף|5|אזרחות}}"""
    old, original_citations = build.render_revision(title, raw, revision_id=3019762)
    new, citations = build.render_revision(title, raw, revision_id=3019763)
    assert citations == original_citations
    assert "כל עוד לא פחת משבעה.\n" in old and "כל עוד לא פחת משבעה.\n" in new
    assert "והמניין החוקי בישיבותיה הוא חמישה חברים" not in old
    assert "(ג) (החל מיום תחילת כהונתה של הכנסת העשרים ושש):" in new
    assert "לא פחת משבעה, והמניין החוקי בישיבותיה הוא חמישה חברים." in new
    assert "(ב) (החל מיום תחילת כהונתה של הכנסת העשרים ושש):" in new
    assert "ובלבד שהוועדה לא תבחר שופטים" in new
    assert "על דעת כל החברים המכהנים בוועדה" in new
    assert build.JUDICIARY_AMENDMENT_4 + "#page=2" in new
    assert build.JUDICIARY_AMENDMENT_4 + "#page=4" in new
    assert build.render_revision("חוק-יסוד: הכנסת", raw, revision_id=3019763)[0] == old


def test_judiciary_overlay_rejects_unexpected_pinned_text():
    with pytest.raises(ValueError, match="Unexpected text"):
        build.render_revision("חוק-יסוד: השפיטה", "unexpected revision", revision_id=3019763)


def test_judiciary_repeal_restores_prior_text_and_links_gazette():
    title = "חוק-יסוד: השפיטה"
    raw = """{{ח:תיבה|ס״ח תשפ״ז, 2|תיקון מס׳ 4 (ביטול)}}.
{{ח:קטע2||תוכן עניינים}}
{{ח:סעיף|4|מינוי שופטים}}
{{ח:תת|(ב)}} שני נציגים של לשכת עורכי הדין.
{{ח:תת|(ג)}} הועדה רשאית לפעול אף אם פחת מספר חבריה, כל עוד לא פחת משבעה.
{{ח:תת|(ד)}} (בוטל).
{{ח:תת|(ה)}} (בוטל).
{{ח:תת|(ו)}} (בוטל).
{{ח:סעיף|4א}} (בוטל).
{{ח:סעיף|4ב}} (בוטל)."""
    md, citations = build.render_revision(title, raw, revision_id=3107932)
    assert citations[-1] == {
        "cite": 'ס"ח תשפ"ז, 2',
        "label": "תיקון מס' 4 (ביטול)",
        "url": build.JUDICIARY_AMENDMENT_4_REPEAL,
    }
    assert build.JUDICIARY_AMENDMENT_4_REPEAL + "#page=2" in md
    assert build.JUDICIARY_AMENDMENT_4_HISTORY in md
    assert "13 בדצמבר 2026" in md and "10 בנובמבר 2026" in md
    assert "שני נציגים של לשכת עורכי הדין" in md
    assert "כל עוד לא פחת משבעה." in md
    assert "המניין החוקי בישיבותיה הוא חמישה חברים" not in md
    for subsection in "דהו":
        assert f"- ({subsection}) (בוטל)." in md
    for section in ("4א", "4ב"):
        assert f"### סעיף {section}" in md
    other, other_cites = build.render_revision("חוק-יסוד: הכנסת", raw, revision_id=3107932)
    assert "הערת ארכיון" not in other and not other_cites[-1]["url"]
