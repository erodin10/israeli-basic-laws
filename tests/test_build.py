#!/usr/bin/env python3
"""Regression tests for build_basic_laws.amendments. Run: python3 -m pytest tests/ -q"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from build_basic_laws import amendments, wiki_to_md


def test_plain_thiva():
    wik = '{{ח:תיבה|תשנ״א, 86|תיקון מס׳ 5|https://fs.knesset.gov.il/x.pdf}}'
    a = amendments(wik)
    assert a == [{"cite": 'ס"ח תשנ"א, 86', "label": 'תיקון מס\' 5',
                  "url": "https://fs.knesset.gov.il/x.pdf"}]


def test_page_inherits_year():
    wik = ('{{ח:תיבה|תשנ״א, 86|A|u1.pdf}}{{ח:תיבה|90|B|u2.pdf}}')
    a = amendments(wik)
    assert a[1]["cite"] == 'ס"ח תשנ"א, 90'


def test_url_with_eq_escapes():
    # wikitext writes '=' as {{=}} inside template args; must survive intact
    wik = ('{{ח:תיבה|בג"ץ 2412/23|התנועה נ. הכנסת|'
           'https://supremedecisions.court.gov.il/Home/Download'
           '?path{{=}}HebrewVerdicts/23/120/024/M24&amp;fileName{{=}}23024120_M24.pdf'
           '&amp;type{{=}}4}}')
    a = amendments(wik)
    assert len(a) == 1
    assert a[0]["url"] == (
        "https://supremedecisions.court.gov.il/Home/Download"
        "?path=HebrewVerdicts/23/120/024/M24&fileName=23024120_M24.pdf&type=4")
    assert "{{=" not in a[0]["url"]


def test_no_url():
    wik = '{{ח:תיבה|תשל״ד, 108|תיקון}}'
    a = amendments(wik)
    assert a[0]["url"] == ""


def test_wiki_to_md_strips_templates_and_links():
    md = wiki_to_md("== פרק ==\n[[קטגוריה:X]]\n{{ח:כותרת|ראש}}\ntext '''b'''")
    assert "[[" not in md and "{{" not in md
    assert "# פרק" in md and "# ראש" in md and "**b**" in md



def test_nested_clause_templates_keep_their_explicit_indentation():
    source = ("{{ח:תת|(א)}} הסעיף:\n"
              "{{ח:תתת|(1)}} הוראת   משנה:\n"
              "{{ח:תתתת|(א)}} פרט\n"
              "{{ח:תתת|(2)}} המשך\n"
              "{{ח:תת|(ב)}}  הסעיף הבא")
    assert wiki_to_md(source).splitlines()[::2] == [
        "- (א) הסעיף:", "  - (1) הוראת משנה:", "    - (א) פרט",
        "  - (2) המשך", "- (ב) הסעיף הבא",
    ]
    assert wiki_to_md("{{ח:תתת}} טקסט") == "  - טקסט\n"


def test_legacy_knesset_publication_links_use_https():
    link = "http://fs.knesset.gov.il/19/law/19_lsr_301601.pdf"
    [publication] = amendments("{{ח:תיבה|תשע״ד, 400|חוק-יסוד: משאל עם|" + link + "}}")
    assert publication["url"] == "https://fs.knesset.gov.il/19/law/19_lsr_301601.pdf"
