import unittest
from pathlib import Path

from word_notes import notes_from_word


NOTES = Path(__file__).resolve().parents[1] / "explanatory-notes"


class ArchivedWordNotesTests(unittest.TestCase):
    def test_government_first_reading_stops_before_the_remaining_bill_clauses(self):
        # Printed page 165 contains both columns of notes. The proposal itself
        # continues for five more pages in the same first-reading file.
        text = (
            "דברי הסבר\nהממשלה שקמה לאחר הבחירות לכנסת ה-11\n"
            "המציע כלל אותם בשלב זה בנוסח החוק רק למען. שלמות התמונה.\n"
            "לא.זכה מועמד ברוב הדרוש על-פי סעיף קטן"
        )
        source = "https://fs.knesset.gov.il/12/law/12_ls1_287132.DOC"
        expected = text.splitlines()[1:3]
        self.assertEqual(notes_from_word(text, source, 152147).splitlines(), expected)

    def test_archived_passages_follow_the_printed_pages_and_columns(self):
        archived = {}
        for path in NOTES.rglob("*.md"):
            header, _, body = path.read_text(encoding="utf-8").partition("\n---\n")
            for bill in ("151921", "169006", "152147", "170266"):
                if f"(Knesset BillID {bill})" in header:
                    archived.setdefault(bill, []).append(" ".join(body.split()))

        # The transitional State Comptroller bill prints the section labels
        # before the text, with quotations of the earlier law on pp. 54–56.
        comptroller, = archived["151921"]
        self.assertTrue(comptroller.startswith("סעיף 1 עם כניסתו לתוקף"))
        self.assertLess(comptroller.index("סעיף 2 לפי חוק-היסוד"),
                        comptroller.index("סעיף 3 נוכח סעיף 2"))
        self.assertIn("משק המדינה יעמוד לבקורת מבקר", comptroller)

        # The first page has an OCR-spaced heading. The older archive omitted
        # that entire page and began with the left column of the second.
        candidates, = archived["169006"]
        passages = ["לסעיף ו - פסקה", "את סך כל התקופות",
                    "כך למשל אין התייחסות", "לסעיף ג מוצע לקבוע"]
        positions = [candidates.index(passage) for passage in passages]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn('תיקון סעיף 42ב 2.', candidates)

        government = archived["152147"]
        self.assertEqual(len(government), 3)
        self.assertEqual(len(set(government)), 1)
        self.assertTrue(government[0].endswith("רק למען. שלמות התמונה."))

        # Printed pp. 73–80 contain the proposed clauses. The full text of the
        # earlier Government Law is the explicitly referenced appendix, pp. 81–98.
        copies = archived["170266"]
        self.assertEqual(len(copies), 2)
        self.assertEqual(len(set(copies)), 1)
        self.assertIn("ובחוקים אחרים. חברי הכנסת: עוזי לנדאו, יוסי ביילין נספח לדברי ההסבר",
                      copies[0])
        self.assertTrue(copies[0].endswith("2. התיקונים שולבו באותו חוק."))
