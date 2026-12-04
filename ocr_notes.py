#!/usr/bin/env python3
"""OCR the scanned bills behind 'links only' notes and fill in their דברי הסבר.

Needs: tesseract with the Hebrew model (heb.traineddata from tessdata_best;
set TESSDATA_PREFIX if it is not in tesseract's default folder) and PyMuPDF.
Usage (repo root):  python3 ocr_notes.py
"""
import glob, os, re, subprocess, sys, tempfile
from fetch_explanatory_notes import cached_document, OUT
from pdf_notes import page_indices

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


# A page without its own heading may start directly with explanatory prose.
# Requiring an identifiable opening prevents copying statutory clauses above notes.
CONTINUED_NOTES = re.compile(
    r"^(?:מוצע\s+(?:כי|ל[א-ת]+)|(?:לפי|על פי)\s+(?:ההצעה|המוצע)|"
    r"מטרת\s+(?:התיקון|ההצעה|ההוראה)|המשך\s+דברי\s+הה?סבר)\b"
)


def notes_from_ocr(pages):
    """Collect the text after each 'דברי הסבר' heading, page by page,
    stopping where the next bill in the booklet begins."""
    parts = []
    previous_page_had_notes = False
    for text in pages:
        lines = text.splitlines()
        idx = next((i for i, l in enumerate(lines) if _is_heading(l)), None)
        if idx is None and previous_page_had_notes and CONTINUED_NOTES.match(text.lstrip()):
            body = text
        else:
            if parts and NEXT_BILL.search("\n".join(lines[:idx])):
                break
            if idx is None:
                previous_page_had_notes = False
                continue
            body = "\n".join(lines[idx + 1:])
        previous_page_had_notes = True
        nb = NEXT_BILL.search(body)
        if nb:
            body = body[:nb.start()]
        # drop footer lines: price, page numbers, footnote refs, stray marks
        lines = [l.strip() for l in body.splitlines()]
        lines = [l for l in lines if not re.fullmatch(r"[\d\W_]{0,6}", l)
                 and not l.startswith("המחיר")]
        parts.append("\n".join(lines))
        if nb:
            break
    text = "\n\n".join(parts)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text or None


def main():
    stats = {"ocr_text": 0, "no_heading": 0}
    for nf in sorted(glob.glob(os.path.join(OUT, "*", "*.md"))):
        if nf.endswith("README.md"):
            continue
        content = open(nf, encoding="utf-8").read()
        if PLACEHOLDER not in content:
            continue
        links = BILL_PDF.findall(content)
        links.sort(key=lambda link: "_lst_" in link[0].lower())
        text, src = None, None
        for url, first, last in links:
            data = cached_document(url)
            if not data:
                continue
            page_range = (int(first), int(last)) if first else None
            text = notes_from_ocr(ocr_pdf(data, page_range=page_range))
            if text:
                src = url
                break
        name = os.path.relpath(nf, OUT)
        if not text:
            stats["no_heading"] += 1
            print("  no notes heading found:", name)
            continue
        stats["ocr_text"] += 1
        print("  ok:", name)
        stage = " (קריאה טרומית)" if "_lst_" in src.lower() else ""
        content = content.replace(
            content[content.index(PLACEHOLDER):],
            f"*טקסט שחולץ ב-OCR (Tesseract, עברית) מהסריקה {os.path.basename(src)}{stage}; "
            "ייתכנו שגיאות זיהוי.*\n\n" + text + "\n")
        open(nf, "w", encoding="utf-8").write(content)
        readme = os.path.join(os.path.dirname(nf), "README.md")
        t = open(readme, encoding="utf-8").read()
        t = t.replace(f"[קישורים בלבד]({os.path.basename(nf)})",
                      f"[קריאה (OCR)]({os.path.basename(nf)})")
        open(readme, "w", encoding="utf-8").write(t)
    print(stats)


if __name__ == "__main__":
    main()
