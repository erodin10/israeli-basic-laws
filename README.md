# חוקי היסוד – היסטוריית נוסח ב-git

Each file in `laws/` tracks a Basic Law. The reconstructed history records
changes to its text and amendment citations from the Open Law Book on Hebrew
Wikisource (ספר החוקים הפתוח), dated by the Wikisource edit time.

**Not an official source.** The binding text is the one published in רשומות.
Commit dates are wiki edit dates, not publication/effective dates; see the
`amendments` list in each file's front-matter for the ס"ח citations.
The [current Judiciary text](laws/השפיטה.md) includes the repeal of amendment 4
effective December 13, 2026 ([Gazette 3580, p. 2](https://fs.knesset.gov.il/26/law/26_lsr_17014982.pdf#page=2)).
The [historical text](https://github.com/erodin10/israeli-basic-laws/blob/10f787a16462714478b8006a32fce7f3bb428084/laws/%D7%94%D7%A9%D7%A4%D7%99%D7%98%D7%94.md)
remains available: pinned revision 3019763 retains the separately sourced
five-member quorum and the commencement and transition provisions of amendment 4.

    git log --follow -p laws/הכנסת.md                # every change to one law
    git blame laws/הממשלה.md                         # who/when for each line
    git show $(git rev-list -1 --before=2015-01-01 main):laws/הממשלה.md

## Rebuild

Reconstruct the Wikisource history in a new or empty directory with

    python3 build_basic_laws.py out-dir

From this checkout, the following commands refresh the explanatory-note indexes,
fill gaps from the research manifests, and validate local citations and links.
When reusing a note, the scripts check that its publication matches the amendment.
Rerunning the merge retries missing primary documents.

    python3 fetch_explanatory_notes.py
    python3 merge_agent_results.py
    python3 scripts/validate.py

See [DEPENDENCIES.md](DEPENDENCIES.md) for PDF, Word and optional OCR tools.

## License

Law texts and amendment metadata come from Hebrew Wikisource (ספר החוקים הפתוח)
and are available under CC BY-SA 4.0; this repository is distributed under the
same license. Commit authors are the Wikisource editors of each revision.

## דברי הסבר

`explanatory-notes/<law>/` holds the explanatory notes of the bill behind each
amendment, with a `README.md` table per law. Bills were matched through the
Knesset OData API (`fetch_explanatory_notes.py`); gaps were researched by
ChatGPT agents, whose bill links are in `agent-results/` and were downloaded
and checked by `merge_agent_results.py`. Text is extracted automatically from
the official Word/PDF files, so layout errors are possible. Older bills (before
about 2007) are scans: their notes were OCR'd with Tesseract's Hebrew model
(`ocr_notes.py`) and are marked as OCR text; expect occasional misread letters.
Notes from multi-bill PDFs cite the selected pages when a page range is available.
For Word files with reviewed passages, the extractor matches those passages in
the order they appear on the printed page.
If OCR cannot identify a continuation, it reports the page for review and leaves
the source links in place. The 1973 Government amendment uses a reviewed transcription
that the merge script can restore from the matching preliminary bill.
Bills where no notes section could be located are links only.
