#!/usr/bin/env python3
"""Validate the law metadata, amendment indexes and linked explanatory notes."""
from collections import Counter
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote

import yaml


def read_law(path, errors):
    match = re.match(r"^---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
    if not match:
        errors.append(f"{path}: missing front-matter")
        return None
    try:
        law = yaml.safe_load(match[1])
    except yaml.YAMLError as exc:
        errors.append(f"{path}: invalid front-matter: {exc}")
        return None
    if not isinstance(law, dict) or not law.get("title") or not law.get("source"):
        errors.append(f"{path}: missing law title or source")
        return None

    expected = Counter()
    amendments = law.get("amendments", [])
    if not isinstance(amendments, list):
        errors.append(f"{path}: amendments must be a list")
        return None
    for amendment in amendments:
        if not isinstance(amendment, dict) or not all(
            isinstance(amendment.get(k), str) and amendment[k] for k in ("label", "cite")
        ):
            errors.append(f"{path}: missing amendment label or citation: {amendment}")
            continue
        label, cite, pdf = amendment["label"], amendment["cite"], amendment.get("pdf")
        if pdf is not None and (not isinstance(pdf, str) or not re.fullmatch(r"https?://[^/\s]+/\S+", pdf)):
            errors.append(f"{path}: invalid publication URL: {pdf!r}")
            continue
        if any("{{" in value or "}}" in value for value in (label, cite, pdf or "")):
            errors.append(f"{path}: wikitext remnant in amendment {amendment}")
        # The notes pipeline skips correction notices and unlabelled entries.
        if label not in ('ת"ט', "?"):
            publication = f"[{cite}]({pdf})" if pdf else cite
            expected[label, publication] += 1
    return expected


def check_index(index, expected, errors):
    if not index.is_file():
        if expected or index.parent.exists():
            errors.append(f"{index}: missing notes index")
        return
    found = Counter()
    note_cells = {}
    linked = set()
    for lineno, line in enumerate(index.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if cells == ["תיקון", "פרסום", "דברי הסבר"] or all(re.fullmatch(r":?-+:?", cell) for cell in cells):
            continue
        if len(cells) != 3 or not all(cells):
            errors.append(f"{index}:{lineno}: invalid notes row")
            continue
        label, publication, note = cells
        amendment = (label, publication)
        found[amendment] += 1
        if note_cells.setdefault(amendment, note) != note:
            errors.append(f"{index}:{lineno}: conflicting note cells for repeated amendment: {amendment}")
        if note.startswith("["):
            # The note cell contains exactly one link. Reading the whole cell
            # preserves parentheses in filenames, including nested parentheses.
            match = re.fullmatch(r"\[[^\[\]]+\]\((.+)\)", note)
            name = unquote(match[1]) if match else ""
            if Path(name).name != name or not name.endswith(".md") or name == "README.md":
                errors.append(f"{index}:{lineno}: invalid note link: {note}")
                continue
            linked.add(name)
            path = index.parent / name
            if not path.is_file():
                errors.append(f"{index}:{lineno}: broken note link: {name}")
                continue
            header = path.read_text(encoding="utf-8").partition("\n---\n")[0].splitlines()
            pub_link = re.fullmatch(r"\[([^\]]+)\]\((.+)\)", publication)
            source = f"{pub_link[1]} ([PDF]({pub_link[2]}))" if pub_link else publication
            if header[:1] != [f"# דברי הסבר – {label}"] or f"- פרסום: {source}" not in header:
                errors.append(f"{index}:{lineno}: note belongs to a different amendment: {name}")

    for row in (expected - found).elements():
        errors.append(f"{index}: missing amendment row: {row}")
    for row in (found - expected).elements():
        errors.append(f"{index}: unexpected amendment row: {row}")
    for path in sorted(index.parent.glob("*.md")):
        if path != index and path.name not in linked:
            errors.append(f"{path}: unlinked note")


def validate(root):
    errors = []
    laws = sorted((root / "laws").glob("*.md"))
    if not laws:
        errors.append(f"{root / 'laws'}: no law files")
    notes = root / "explanatory-notes"
    for path in laws:
        expected = read_law(path, errors)
        if expected is not None:
            check_index(notes / path.stem / "README.md", expected, errors)
    law_names = {path.stem for path in laws}
    for folder in sorted(notes.glob("*")):
        if folder.is_dir() and folder.name not in law_names:
            errors.append(f"{folder}: notes directory without a law")

    if (root / ".git").exists():
        tracked = subprocess.check_output(["git", "-C", root, "ls-files", "-z"]).split(b"\0")
        for name in tracked:
            if b"__pycache__" in name.split(b"/") or name.endswith(b".pyc"):
                errors.append(f"{name.decode(errors='replace')}: should not be committed")
    return errors


if __name__ == "__main__":
    failures = validate(Path.cwd())
    for failure in failures:
        print("FAIL:", failure)
    print(f"{len(failures)} problem(s)" if failures else "OK")
    sys.exit(bool(failures))
