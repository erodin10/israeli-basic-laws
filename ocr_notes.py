#!/usr/bin/env python3
"""OCR the scanned bills behind 'links only' notes and fill in their דברי הסבר.

Needs: tesseract with the Hebrew model (heb.traineddata from tessdata_best;
set TESSDATA_PREFIX if it is not in tesseract's default folder) and PyMuPDF.
Usage (repo root):  python3 ocr_notes.py
"""
import glob, os, re, subprocess, sys, tempfile
from pathlib import Path
from fetch_explanatory_notes import (
    OUT, atomic_output, cached_document, has_verified_scope, read_research_manifests,
    research_entry_for_publication, missing_primary_documents, source_location,
)
from pdf_notes import bill_page_range, page_indices

PLACEHOLDER = "*הטקסט לא חולץ (סריקה"
BILL_PDF = re.compile(
    r"<(https://fs\.knesset\.gov\.il/+[0-9]+/law/[^>]+?\.pdf)>"
    r"(?: \(עמודי PDF (\d+)–(\d+)\))?", re.I
)


def ocr_pdf(data, page_range=None):
    import pymupdf
    pages = []
    with tempfile.TemporaryDirectory() as d, pymupdf.open(stream=data, filetype="pdf") as doc:
        for i in page_indices(len(doc), page_range):
            page = doc[i]
            png = os.path.join(d, f"p{i}.png")
            page.get_pixmap(dpi=300).save(png)
            r = subprocess.run(["tesseract", png, "-", "-l", "heb", "--psm", "3"],
                               capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError(f"Tesseract failed on PDF page {i + 1}: {r.stderr.strip()}")
            pages.append(r.stdout)
    return pages


def _dist(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _is_heading(line):
    s = re.sub(r"[^א-ת]", "", line)
    if len(line.strip()) > 30:
        return False
    return ((5 <= len(s) <= 11 and _dist(s, "דבריהסבר") <= 2)
            or (3 <= len(s) <= 5 and (_dist(s, "הסבר") <= 1 or s == "מבוא")))


# next bill on the same booklet page: "[493]" number, or a bill/law title line
NEXT_BILL = re.compile(
    r"^[ \t]*(?:\[[ \t]*\d{2,4}[ \t]*\]"
    r"|(?:\*[ \t]*)?(?:הצעת[ \t]+)?חוק[^\n]{0,80},[ \t]*ה?תש[א-ת״'\x22׳]{1,6}[ \t]*[־–-]+[ \t]*\d{4}[*. \t]*$)",
    re.M,
)


# A new page may continue the notes underneath a page number or a scan mark.
CONTINUED_NOTES = re.compile(
    r"^(?:מוצע\s+(?:כי|ל[א-ת]+)|(?:לפי|על פי)\s+(?:ההצעה|המוצע)|"
    r"מטרת(?:ו\s+של)?\s+(?:החוק|התיקון|ההצעה|ההוראה)|המשך\s+דברי\s+הה?סבר)\b"
)
BILL_CLAUSE = re.compile(r"^\d+[.)]\s*(?:בסעיף|בחוק|בפקודת|במקום|אחרי|לפני)\b")
SUBMISSION = re.compile(r"^\s*הוגשה?\s+ליושב[־ -]+ראש\s+הכנסת\b", re.M)


class UncertainContinuation(ValueError):
    """OCR could not establish where explanatory text ended."""

    def __init__(self, page):
        super().__init__(f"unrecognized continuation on PDF page {page}")
        self.page = page


def notes_from_ocr(pages, first_page=1):
    """Read consecutive notes, reporting any ambiguous continuation for review."""
    parts = []
    previous_page_had_notes = False
    for page, text in enumerate(pages, first_page):
        lines = [line.strip() for line in text.splitlines()]
        lines = [line for line in lines if not re.fullmatch(r"[\W_]*", line)
                 and not line.startswith("המחיר")]
        # A leading folio can precede a continuation. Preserve standalone
        # numbers inside the prose (a line can consist solely of an amount).
        if lines and re.fullmatch(r"[-–—]?\s*\d+[.]?\s*[-–—]?", lines[0]):
            lines = lines[1:]
        if lines and lines[-1].strip(" .-–—") == str(page):
            lines.pop()
        idx = next((i for i, line in enumerate(lines) if _is_heading(line)), None)
        preamble = "\n".join(lines[:idx])
        if previous_page_had_notes and idx is None:
            if NEXT_BILL.match(preamble) or SUBMISSION.match(preamble):
                break
            if BILL_CLAUSE.match(preamble):
                previous_page_had_notes = False
                continue
            if not CONTINUED_NOTES.match(preamble):
                raise UncertainContinuation(page)
            body = preamble
        else:
            if parts and NEXT_BILL.search(preamble):
                break
            if idx is None:
                continue
            body = "\n".join(lines[idx + 1:])
        previous_page_had_notes = True
        endings = [m.start() for pattern in (NEXT_BILL, SUBMISSION)
                   if (m := pattern.search(body))]
        if endings:
            parts.append(body[:min(endings)].strip())
            break
        parts.append(body)
    return "\n\n".join(part for part in parts if part).strip() or None


def main():
    stats = {"ocr_text": 0, "no_heading": 0, "needs_review": 0}
    entries, _ = read_research_manifests()
    for nf in sorted(glob.glob(os.path.join(OUT, "*", "*.md"))):
        if nf.endswith("README.md"):
            continue
        note_path = Path(nf)
        content = note_path.read_text(encoding="utf-8")
        if PLACEHOLDER not in content:
            continue
        header = content.partition("\n---\n")[0]
        links = BILL_PDF.findall(header)
        publication = re.search(r"^- פרסום: (.+?)(?: \(\[PDF\]\(([^)]+)\)\))?$", header, re.M)
        entry = None
        if publication:
            cite, url = publication.groups()
            entry = research_entry_for_publication(entries, url or "", cite, note_path.parent.name)
            if entry:
                if (missing_primary_documents(header, entry) or entry.get("mixed_bills")
                        or entry.get("verified_transcript")):
                    print(f"  {nf}: this source requires merge_agent_results.py", file=sys.stderr)
                    stats["needs_review"] += 1
                    continue
                scoped = [url for url in entry["docs"] if has_verified_scope(url, entry["bill"])]
                links = [link for link in links if link[0] in (scoped or entry["docs"])]
                if scoped and not links:
                    print(f"  {nf}: the verified source requires merge_agent_results.py", file=sys.stderr)
                    stats["needs_review"] += 1
                    continue

        links.sort(key=lambda link: "_lst_" in link[0].lower())
        text, src, pages_label = None, None, ""
        needs_review = False
        for url, first, last in links:
            data = cached_document(url)
            if not data:
                continue
            page_range = (int(first), int(last)) if first else None
            if entry:
                page_range = entry.get("pages") or bill_page_range(url, entry["bill"]) or page_range
            try:
                text = notes_from_ocr(ocr_pdf(data, page_range=page_range),
                                      first_page=page_range[0] if page_range else 1)
            except UncertainContinuation as exc:
                print(f"  {nf}: {url}: {exc}", file=sys.stderr)
                needs_review = True
                continue
            if text:
                src = url
                _, pages_label = source_location(url, page_range)
                break
        name = os.path.relpath(nf, OUT)
        if not text:
            stats["needs_review" if needs_review else "no_heading"] += 1
            if not needs_review:
                print("  no notes heading found:", name)
            continue
        stats["ocr_text"] += 1
        print("  ok:", name)
        stage = " (קריאה טרומית)" if "_lst_" in src.lower() else ""
        content = content.replace(
            content[content.index(PLACEHOLDER):],
            f"*טקסט שחולץ ב-OCR (Tesseract, עברית) מהסריקה {os.path.basename(src)}{stage}{pages_label}; "
            "ייתכנו שגיאות זיהוי.*\n\n" + text + "\n")
        with atomic_output(note_path, "w", encoding="utf-8") as output:
            output.write(content)
        readme = note_path.with_name("README.md")
        t = readme.read_text(encoding="utf-8")
        t = t.replace(f"[קישורים בלבד]({os.path.basename(nf)})",
                      f"[קריאה (OCR)]({os.path.basename(nf)})")
        with atomic_output(readme, "w", encoding="utf-8") as output:
            output.write(t)
    print(stats)


if __name__ == "__main__":
    main()
