import pytest

from scripts.validate import validate


@pytest.fixture
def corpus(tmp_path):
    laws = tmp_path / "laws"
    laws.mkdir()
    (laws / "law.md").write_text(
        '---\ntitle: "חוק-יסוד: בדיקה"\nsource: https://example.org/source\namendments:\n'
        '  - label: "תיקון"\n    cite: "פרסום"\n    pdf: https://example.org/amendment.pdf\n'
        "  - label: 'ת\"ט'\n    cite: 'תיקון טעות'\n---\n", encoding="utf-8")
    folder = tmp_path / "explanatory-notes" / "law"
    folder.mkdir(parents=True)
    note = folder / "תיקון_(הוראת_שעה).md"
    note.write_text("# דברי הסבר – תיקון\n\n- פרסום: פרסום ([PDF](https://example.org/amendment.pdf))\n",
                    encoding="utf-8")
    index = folder / "README.md"
    row = f"| תיקון | [פרסום](https://example.org/amendment.pdf) | [קריאה (OCR)]({note.name}) |\n"
    index.write_text("| תיקון | פרסום | דברי הסבר |\n|---|---|---|\n" + row, encoding="utf-8")
    return tmp_path, index, row, note


def test_index_checks_parenthesized_links_and_orphans(corpus):
    root, _, _, note = corpus
    assert validate(root) == []
    orphan = note.with_name("orphan.md")
    note.rename(orphan)
    errors = validate(root)
    assert any("broken note link" in e and note.name in e for e in errors)
    assert any("unlinked note" in e and orphan.name in e for e in errors)


def test_laws_and_indexes_must_correspond(corpus):
    root, index, _, _ = corpus
    (index.parent.parent / "unknown-law").mkdir()
    index.unlink()
    errors = validate(root)
    assert any("missing notes index" in e for e in errors)
    assert any("notes directory without a law" in e for e in errors)


def test_existing_link_must_point_to_the_correct_amendment(corpus):
    root, _, _, note = corpus
    note.write_text(note.read_text(encoding="utf-8").replace("amendment.pdf", "unrelated.pdf"),
                    encoding="utf-8")
    assert any("different amendment" in e for e in validate(root))


def test_amendment_rows_match_law_metadata_and_count(corpus):
    root, index, row, _ = corpus
    changed = row.replace("/amendment.pdf", "/unrelated.pdf")
    index.write_text(changed + changed, encoding="utf-8")
    errors = validate(root)
    assert len([e for e in errors if "missing amendment row" in e and "/amendment.pdf" in e]) == 1
    assert len([e for e in errors if "unexpected amendment row" in e and "/unrelated.pdf" in e]) == 2


def test_repeated_amendment_rows_must_agree_about_the_note(corpus):
    root, index, row, _ = corpus
    law = root / "laws" / "law.md"
    source = law.read_text(encoding="utf-8")
    start = source.index("  - label:")
    end = source.index("  - label:", start + 1)
    law.write_text(source[:end] + source[start:end] + source[end:], encoding="utf-8")
    index.write_text(row + row, encoding="utf-8")
    assert validate(root) == []

    missing = row[:row.rindex(" | [קריאה")] + " | לא אותרו דברי הסבר במסמך |\n"
    index.write_text(row + missing, encoding="utf-8")
    assert any("conflicting note cells" in error for error in validate(root))
