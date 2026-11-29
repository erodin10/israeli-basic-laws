#!/usr/bin/env python3
"""Fill in דברי הסבר the Knesset API lookup missed, using bill links found by
ChatGPT research agents (agent-results/*.json).

Every link is downloaded and checked here; the notes text is extracted from
the official file by this script (the agents supplied links, not text).
Usage (repo root, macOS):  python3 merge_agent_results.py
"""
import glob, json, os, re, sys, tempfile
import yaml
from fetch_explanatory_notes import get, cached, doc_to_text, notes_section, slug, OUT
from pdf_notes import notes_from_pdf


def extract(url):
    data = cached(os.path.basename(url), lambda: get(url, binary=True))
    if not data or len(data) < 500:
        return False, None
    ext = os.path.splitext(url)[1].lower().lstrip(".")
    if ext == "pdf":
        with tempfile.NamedTemporaryFile(suffix=".pdf") as tf:
            tf.write(data); tf.flush()
            try:
                return True, notes_from_pdf(tf.name)
            except Exception as e:
                print("  pdf error:", e, file=sys.stderr)
                return True, None
    return True, notes_section(doc_to_text(data, ext))


def main():
    entries = []
    for f in sorted(glob.glob("agent-results/*.json")):
        entries += json.load(open(f, encoding="utf-8"))
    stats = {"text": 0, "links_only": 0, "bad_link": 0}
    for path in sorted(glob.glob("laws/*.md")):
        fm = yaml.safe_load(open(path, encoding="utf-8").read().split("---\n")[1])
        law = os.path.splitext(os.path.basename(path))[0]
        readme = os.path.join(OUT, law, "README.md")
        if not os.path.exists(readme):
            continue
        table = open(readme, encoding="utf-8").read()
        for a in fm.get("amendments") or []:
            url, label, cite = a.get("pdf") or "", a["label"], a["cite"]
            stem = os.path.splitext(os.path.basename(url))[0]
            match = [e for e in entries if (e.get("pub") and e["pub"] == stem)
                     or (e.get("cite") == cite and e.get("law") == law)]
            if not match:
                continue
            e = match[0]
            note_file = os.path.join(OUT, law, slug(f"{cite} {label}") + ".md")
            if os.path.exists(note_file):
                continue
            text, src, ok_links = None, None, []
            for d in e["docs"]:
                ok, t = extract(d)
                if not ok:
                    stats["bad_link"] += 1; print("  bad link:", d); continue
                ok_links.append(d)
                if t and not text:
                    text, src = t, d
            for d in e.get("extra", []):
                if extract(d)[0]:
                    ok_links.append(d)
            links = "\n".join(f"  - <{d}>" for d in ok_links) or "  - (לא נמצא קובץ)"
            body = text or "*הטקסט לא חולץ (סריקה ללא שכבת טקסט או מבנה עמוד לא מזוהה). ראו הקישורים לעיל.*"
            stats["text" if text else "links_only"] += 1
            with open(note_file, "w", encoding="utf-8") as f:
                f.write(f"# דברי הסבר – {label}\n\n- חוק: {fm['title']}\n"
                        f"- פרסום: {cite}" + (f" ([PDF]({url}))" if url else "") + "\n"
                        f"- הצעת החוק: {e['issue']} (Knesset BillID {e['bill']})\n"
                        f"- מסמכי הצעת החוק:\n{links}\n"
                        + (f"- הערה: {e['note']}\n" if e.get("note") else "")
                        + "- איתור: הקישורים אותרו על ידי סוכן מחקר (ChatGPT) ונבדקו; "
                          "הטקסט חולץ אוטומטית מהקובץ הרשמי.\n\n"
                          "> ייתכנו שגיאות עימוד. הנוסח המחייב הוא זה שבפרסום הרשמי.\n\n---\n\n"
                        + body + "\n")
            cell = f"[קריאה]({os.path.basename(note_file)})" if text else f"[קישורים בלבד]({os.path.basename(note_file)})"
            table = re.sub(rf"(\| {re.escape(label)} \| [^\n]*?{re.escape(cite)}[^\n]*?\| )[^|\n]+( \|)",
                           lambda m: m.group(1) + cell + m.group(2), table, count=1)
        open(readme, "w", encoding="utf-8").write(table)
    print(stats)


if __name__ == "__main__":
    main()
