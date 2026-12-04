# Dependencies

Python 3.10+. All scripts run from the repo root.

## Core (build + notes pipeline)

    pip install pyyaml

| Package | Used by |
|---|---|
| `pyyaml` | reading `amendments` front-matter (`fetch_explanatory_notes.py`, `merge_agent_results.py`) |
| Poppler (`pdftotext`) | reading Hebrew words and column coordinates in Knesset PDFs (`pdf_notes.py`); install `poppler-utils` on Debian/Ubuntu or `poppler` with Homebrew on macOS |

## OCR (optional, only `ocr_notes.py`)

    pip install pymupdf
    # plus the tesseract binary with the Hebrew model:
    # https://github.com/tesseract-ocr/tessdata_best (heb.traineddata)
    # set TESSDATA_PREFIX if the model is not in tesseract's default folder

## Platform notes

- `build_basic_laws.py` needs only the standard library plus `git`.
- Word/RTF extraction uses macOS `textutil` or LibreOffice Writer. On Linux,
  install the distribution’s LibreOffice Writer package (e.g. `libreoffice-writer`
  on Debian/Ubuntu) and ensure `libreoffice` or `soffice` is on PATH.
  On Linux the scripts read the text boxes from Writer’s DOCX export.
  If conversion is unavailable, the fetcher tries other eligible documents for the bill.
- Network sources: he.wikisource.org (API), knesset.gov.il (OData +
  fs.knesset.gov.il files), supremedecisions.court.gov.il.
