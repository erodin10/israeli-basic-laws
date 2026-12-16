"""Extract explanatory passages from the Knesset's first-reading Word documents."""
import re
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from word_note_scopes import WORD_BILL_PASSAGES as _SCOPES


def _clean(text):
    text = re.sub(r"[ \t ]+", " ", text)
    text = "\n".join(line.strip() for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# First-reading booklets sometimes end one proposal and begin the next on
# the same page, using this stand-alone publication announcement.
_NEXT_BILL = re.compile(
    r"^[ \t]*(?:מתפרסמת בזה הצעת חוק|מתפרסמות בזה הצעות חוק)(?:[-־]יסוד)? "
    r"(?:של [^\n:;]+ מטעם |מטעם )[^\n:;]+[:;][ \t]*$", re.M,
)


def notes_section(text):
    if not text:
        return None
    # A reference to explanatory notes within a bill is not a section heading.
    heading = re.search(r"^[^\S\n]*דברי\s*[-־–]?\s*הסבר[^\S\n]*(?:$|:[^\S\n]*)", text, re.M)
    if not heading:
        return None
    next_bill = _NEXT_BILL.search(text, heading.end())
    return _clean(text[heading.end():next_bill.start() if next_bill else None])


def _source_name(source_url):
    url = urlsplit(source_url or "")
    if url.hostname == "fs.knesset.gov.il":
        return PurePosixPath(url.path).name.lower()
    return None


def has_word_scope(source_url, bill_id):
    return str(bill_id) in _SCOPES.get(_source_name(source_url), {})


def _anchor_offset(compact, anchor, end):
    # A vertical bar pins the boundary inside a longer unique phrase. This
    # disambiguates short marginal labels such as סעיף 2 from surrounding text.
    left, bar, right = anchor.partition("|")
    prefix = "".join(left.split())
    phrase = prefix + "".join(right.split())
    match = compact.find(phrase)
    if not phrase or match < 0 or compact.find(phrase, match + 1) >= 0:
        raise ValueError(f"Missing or ambiguous Word anchor {anchor!r}")
    return match + (len(prefix) if bar or end else 0)


def notes_from_word(text, source_url, bill_id=None):
    name = _source_name(source_url)
    if name not in _SCOPES:
        return notes_section(text)
    passages = _SCOPES[name].get(str(bill_id))
    if not passages:
        raise ValueError(f"No reviewed Word passages for {name}, BillID {bill_id}")
    # macOS textutil and Writer insert whitespace differently at cell and line
    # boundaries. Match the printed words and keep the converter's line breaks.
    position = [i for i, char in enumerate(text or "") if not char.isspace()]
    compact = "".join(text[i] for i in position)
    result = []
    bounds = []
    for start, end in passages:
        try:
            left = _anchor_offset(compact, start, end=False)
            stop = _anchor_offset(compact, end, end=True)
        except ValueError as exc:
            raise ValueError(f"Word passages changed in {name}, BillID {bill_id}: {exc}") from exc
        if stop <= left:
            raise ValueError(f"Reversed Word passage in {name}, BillID {bill_id}")
        if any(left < previous_end and previous_start < stop for previous_start, previous_end in bounds):
            raise ValueError(f"Overlapping Word passages in {name}, BillID {bill_id}")
        bounds.append((left, stop))
        result.append(_clean(text[position[left]:position[stop - 1] + 1]))
    return "\n".join(result)
