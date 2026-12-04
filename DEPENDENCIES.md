# Dependencies

Python 3.10+. All scripts run from the repo root.

## Core (build + notes pipeline)

    pip install pyyaml pypdf

| Package | Used by |
|---|---|
| `pyyaml` | reading `amendments` front-matter (`fetch_explanatory_notes.py`, `merge_agent_results.py`) |
| `pypdf` | extracting text layer from Knesset bill PDFs (`pdf_notes.py`) |

## OCR (optional, only `ocr_notes.py`)

    pip install pymupdf
    # plus the tesseract binary with the Hebrew model:
    # https://github.com/tesseract-ocr/tessdata_best (heb.traineddata)
    # set TESSDATA_PREFIX if the model is not in tesseract's default folder

## Platform notes

- `build_basic_laws.py` needs only the standard library plus `git`.
- `doc_to_text` uses macOS `textutil` for Word/RTF; on Linux install
  `libreoffice` and adapt the call (one subprocess invocation in
  `fetch_explanatory_notes.py`).
- Network sources: he.wikisource.org (API), knesset.gov.il (OData +
  fs.knesset.gov.il files), supremedecisions.court.gov.il.
