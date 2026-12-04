#!/usr/bin/env python3
"""OCR the scanned bills behind 'links only' notes and fill in their דברי הסבר.

Needs: tesseract with the Hebrew model (heb.traineddata from tessdata_best;
set TESSDATA_PREFIX if it is not in tesseract's default folder) and PyMuPDF.
Usage (repo root):  python3 ocr_notes.py
"""
import glob, os, re, subprocess, sys, tempfile
from fetch_explanatory_notes import cached, get, OUT

PLACEHOLDER = "*הטקסט לא חולץ"
HEADING = re.compile(r"^\s*ד\s*ב\s*ר\s*י\s+ה\s*ס\s*ב\s*ר\s*$", re.M)


def ocr_pdf(data):
    import pymupdf
    pages = []
    with tempfile.TemporaryDirectory() as d:
        doc = pymupdf.open(stream=data, filetype="pdf")
        for i, page in enumerate(doc):
            png = os.path.join(d, f"p{i}.png")
            page.get_pixmap(dpi=300).save(png)
            r = subprocess.run(["tesseract", png, "-", "-l", "heb", "--psm", "3"],
                               capture_output=True, text=True)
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
NEXT_BILL = re.compile(r"\[\s*\d{2,4}\s*\]|^\s*\*\s*הצעת|^\s*(הצעת\s+)?חוק[-\s]*(יסוד)?[^\n]{0,80}[,\-–]\s*ה?תש", re.M)


def notes_from_ocr(pages):
    """Collect the text after each 'דברי הסבר' heading, page by page,
    stopping where the next bill in the booklet begins."""
    parts = []
    for text in pages:
        lines = text.splitlines()
        idx = next((i for i, l in enumerate(lines) if _is_heading(l)), None)
        if idx is None:
            continue
        body = "\n".join(lines[idx + 1:])
        nb = NEXT_BILL.search(body)
        if nb:
            body = body[:nb.start()]
        # drop footer lines: price, page numbers, footnote refs, stray marks
        lines = [l.strip() for l in body.splitlines()]
        lines = [l for l in lines if not re.fullmatch(r"[\d\W_]{0,6}", l)
                 and not l.startswith("המחיר")]
        parts.append("\n".join(lines))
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
        links = re.findall(r"<(https://fs\.knesset\.gov\.il[^>]+\.pdf)>", content, re.I)
        text, src = None, None
        for url in links:
            if "_lst_" in url:
                continue  # preliminary-reading files are tried only if nothing else works
            data = cached(os.path.basename(url), lambda: get(url, binary=True))
            if not data:
                continue
            text = notes_from_ocr(ocr_pdf(data))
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
        content = content.replace(
            content[content.index(PLACEHOLDER):],
            f"*טקסט שחולץ ב-OCR (Tesseract, עברית) מהסריקה {os.path.basename(src)}; "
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
