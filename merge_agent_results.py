#!/usr/bin/env python3
"""Fill in דברי הסבר the Knesset API lookup missed, using bill links found by
ChatGPT research agents (agent-results/*.json).

Bill documents are downloaded for extraction. Plenary and committee links
are reproduced as references from the separate research manifest.
Usage (repo root, macOS):  python3 merge_agent_results.py
"""
import glob, json, os, re, sys, tempfile
from pathlib import Path
import yaml
from fetch_explanatory_notes import (
    OUT, atomic_output, cached_document, doc_to_text, indexed_notes, notes_section, recovered_cell, slug,
)
from pdf_notes import notes_from_pdf


def extract(url, page_range=None, *, links_only=False):
    data = cached_document(url)
    if not data or len(data) < 500:
        return False, None
    ext = os.path.splitext(url)[1].lower().lstrip(".")
    if ext == "pdf":
        if b"%PDF-" not in data[:1024]:
            return False, None
        if links_only:
            return True, None
        with tempfile.NamedTemporaryFile(suffix=".pdf") as tf:
            tf.write(data); tf.flush()
            try:
                return True, notes_from_pdf(tf.name, page_range=page_range)
            except Exception as e:
                print("  pdf error:", e, file=sys.stderr)
                return True, None
    return True, None if links_only else notes_section(doc_to_text(data, ext))


def link_note(table, label, cite, url, cell):
    # One enactment can amend two versions of the same Basic Law, so its
    # publication and label can legitimately occur in more than one row.
    publication = f"[{cite}]({url})" if url else cite
    prefix = f"| {label} | {publication} | "
    return re.sub(rf"^{re.escape(prefix)}[^|\n]* \|$", lambda _: prefix + cell + " |", table, flags=re.M)


def main():
    entries = []
    plenary = {}
    for filename in sorted(glob.glob("agent-results/*.json")):
        with open(filename, encoding="utf-8") as f:
            batch = json.load(f)
        if isinstance(batch, list):
            entries.extend(batch)
        elif isinstance(batch, dict) and isinstance(batch.get("plenary"), dict):
            plenary.update(batch["plenary"])
        else:
            raise ValueError(f"Unknown agent-results format: {filename}")
    stats = {"text": 0, "links_only": 0, "bad_link": 0}
    for path in sorted(glob.glob("laws/*.md")):
        fm = yaml.safe_load(open(path, encoding="utf-8").read().split("---\n")[1])
        law = os.path.splitext(os.path.basename(path))[0]
        readme = os.path.join(OUT, law, "README.md")
        if not os.path.exists(readme):
            continue
        index = Path(readme)
        original = index.read_text(encoding="utf-8")
        table = original
        existing_cells = indexed_notes(index)
        for a in fm.get("amendments") or []:
            url, label, cite = a.get("pdf") or "", a["label"], a["cite"]
            stem = os.path.splitext(os.path.basename(url))[0]
            match = [e for e in entries if (e.get("pub") and e["pub"] == stem)
                     or (e.get("cite") == cite and e.get("law") == law)]
            if not match:
                continue
            e = match[0]
            note_file = os.path.join(OUT, law, slug(f"{cite} {label}") + ".md")
            file_path = Path(note_file)
            if file_path.is_file():
                cell = existing_cells.get(file_path.name) or recovered_cell(file_path)
                table = link_note(table, label, cite, url, cell)
                continue
            text, src, ok_links = None, None, []
            page_range = e.get("pages")
            for d in e["docs"]:
                ok, t = extract(d, page_range, links_only=e.get("mixed_bills", False))
                if not ok:
                    stats["bad_link"] += 1; print("  bad link:", d); continue
                link = f"  - <{d}>"
                if page_range:
                    link += f" (עמודי PDF {page_range[0]}–{page_range[1]})"
                ok_links.append(link)
                if t and not text:
                    text, src = t, d
            for d in e.get("extra", []):
                if extract(d, links_only=True)[0]:
                    ok_links.append(f"  - <{d}>")
            if e["docs"] and not ok_links:
                continue  # retry unavailable documents on the next run
            links = "\n".join(ok_links) or "  - (לא נמצא קובץ)"
            references = plenary.get(os.path.relpath(note_file, OUT), [])
            if text:
                body = text
                link_label = "קריאה"
            elif references:
                body = ("> לא נמצאו דברי הסבר כתובים להצעה זו. במקומם, הסבר ההצעה "
                        "כפי שהוצג בכנסת (אותר על ידי סוכן ChatGPT):\n\n"
                        + "\n".join(f"- {title}: <{link}>" for title, link in references))
                link_label = "הצגה בכנסת (קישורים)"
            elif e.get("mixed_bills"):
                body = "*הטקסט לא חולץ אוטומטית: דברי הסבר לכמה הצעות מופיעים באותו עמוד. ראו הקישורים לעיל.*"
                link_label = "קישורים בלבד"
            else:
                body = "*הטקסט לא חולץ (סריקה ללא שכבת טקסט או מבנה עמוד לא מזוהה). ראו הקישורים לעיל.*"
                link_label = "קישורים בלבד"
            stats["text" if text else "links_only"] += 1
            with atomic_output(file_path, "w", encoding="utf-8") as f:
                f.write(f"# דברי הסבר – {label}\n\n- חוק: {fm['title']}\n"
                        f"- פרסום: {cite}" + (f" ([PDF]({url}))" if url else "") + "\n"
                        f"- הצעת החוק: {e['issue']} (Knesset BillID {e['bill']})\n"
                        f"- מסמכי הצעת החוק:\n{links}\n"
                        + (f"- הערה: {e['note']}\n" if e.get("note") else "")
                        + (f"- מקור הטקסט: <{src}>\n" if src else "")
                        + "- איתור: הקישורים אותרו על ידי סוכן מחקר (ChatGPT).\n\n"
                          "> ייתכנו שגיאות עימוד. הנוסח המחייב הוא זה שבפרסום הרשמי.\n\n---\n\n"
                        + body + "\n")
            cell = f"[{link_label}]({os.path.basename(note_file)})"
            existing_cells[file_path.name] = cell
            table = link_note(table, label, cite, url, cell)
        if table != original:
            with atomic_output(index, "w", encoding="utf-8") as f:
                f.write(table)
    print(stats)


if __name__ == "__main__":
    main()
