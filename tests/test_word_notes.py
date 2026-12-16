import unittest
from unittest.mock import patch

import word_notes as notes


class WordNoteScopeTests(unittest.TestCase):
    source = "https://fs.knesset.gov.il//15/law/15_ls1_515569.DOC"

    def test_two_columns_then_next_proposal_on_same_page(self):
        # Source order in this official document is left column, right column,
        # sponsor, footnote, then the following bill's committee announcement.
        text = '''
דברי הסבר
לעומת זאת סעיף 24 לחוק-יסוד: ... הוראותיו להוראות הקיימות בחוק-יסוד: הממשלה.
סעיף 52 לחוק-יסוד: הממשלה, קובע ...
מי שייקבע בחוק, להתייצב לפניה."
חבר הכנסת נחום לנגנטל
1 ס"ח התשי"ח, עמ' 96.
מתפרסמת בזה הצעת חוק של חברי הכנסת מטעם ועדת העבודה והרווחה של הכנסת:
'''
        result = notes.notes_from_word(text, self.source, 169935)
        self.assertTrue(result.startswith("סעיף 52"))
        self.assertLess(result.index("סעיף 52"), result.index("לעומת זאת"))
        self.assertTrue(result.endswith("חבר הכנסת נחום לנגנטל"))
        self.assertNotIn('ס"ח', result)
        self.assertTrue(notes.has_word_scope(self.source, 169935))
        self.assertFalse(notes.has_word_scope(self.source.replace("fs.knesset.gov.il", "example.org"), 169935))

    def test_wrong_bill_and_ambiguous_or_missing_anchors(self):
        for body, bill in (("", 1), ("דברי הסבר\nטקסט", 169935)):
            with self.subTest(bill=bill), self.assertRaisesRegex(ValueError, str(bill)):
                notes.notes_from_word(body, self.source, bill)
        scopes = {"15_ls1_515569.doc": {"4": (("short", "long"),)}}
        with patch.object(notes, "_SCOPES", scopes), self.assertRaisesRegex(ValueError, "ambiguous"):
            notes.notes_from_word("short short long", self.source, 4)

    def test_reordered_marginal_label_requires_disjoint_passages(self):
        scopes = {"15_ls1_515569.doc": {"4": (("opening words|סעיף 2", "סעיף 2|last line"),
                                             ("opening words", "opening words"))}}
        with patch.object(notes, "_SCOPES", scopes):
            text = "סעיף 20\nopening words\nסעיף\t2\nlast line"
            self.assertEqual(notes.notes_from_word(text, self.source, 4), "סעיף 2\nopening words")
            scopes["15_ls1_515569.doc"]["4"] += (("opening words", "last line"),)
            with self.assertRaisesRegex(ValueError, "Overlapping"):
                notes.notes_from_word(text, self.source, 4)

    def test_unreviewed_document_stops_at_standalone_next_proposal(self):
        body = "בדוגמה מתפרסמת בזה הצעת חוק מטעם ועדת הכנסת.\nדברי הסבר\nהמשך"
        for notice in ("מתפרסמת בזה הצעת חוק של חבר הכנסת מטעם ועדת הכנסת:",
                       "מתפרסמות בזה הצעות חוק מטעם ועדת החוקה חוק ומשפט של הכנסת;"):
            text = f"חוק לדוגמה\nדברי הסבר\n{body}\n{notice}\nדברי הסבר\nלחוק אחר"
            with self.subTest(notice=notice):
                self.assertEqual(notes.notes_from_word(text, "unreviewed.doc"), body)
