# חוקי היסוד – היסטוריית נוסח ב-git

Each file in `laws/` is one Basic Law. Each commit is a change to its text,
taken from the revision history of the Open Law Book on Hebrew Wikisource
(ספר החוקים הפתוח), dated by the Wikisource edit time.

**Not an official source.** The binding text is the one published in רשומות.
Commit dates are wiki edit dates, not publication/effective dates; see the
`amendments` list in each file's front-matter for the ס"ח citations.

    git log --follow -p laws/הכנסת.md                # every change to one law
    git blame laws/הממשלה.md                         # who/when for each line
    git show $(git rev-list -1 --before=2015-01-01 main):laws/הממשלה.md

## Rebuild

    python3 build_basic_laws.py out-dir

## License

Law texts and amendment metadata come from Hebrew Wikisource (ספר החוקים הפתוח)
and are available under CC BY-SA 4.0; this repository is distributed under the
same license. Commit authors are the Wikisource editors of each revision.
