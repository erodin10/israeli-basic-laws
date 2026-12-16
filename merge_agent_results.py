#!/usr/bin/env python3
"""Fill in דברי הסבר the Knesset API lookup missed, using bill links found by
ChatGPT research agents (agent-results/*.json).

Bill documents are downloaded for extraction. Plenary and committee links
are reproduced as references from the separate research manifest.
Usage (repo root, macOS):  python3 merge_agent_results.py
"""
import glob, hashlib, os, re, sys, tempfile
from pathlib import Path
import yaml
from fetch_explanatory_notes import (
    OUT, atomic_output, cached_document, doc_to_text, has_verified_scope, indexed_notes,
    missing_primary_documents, read_existing_note, read_research_manifests, recovered_cell,
    research_entry_for_publication, slug, source_location,
)
from pdf_notes import bill_page_range, notes_from_pdf
from word_notes import notes_from_word


SCAN_PLACEHOLDER = "*הטקסט לא חולץ (סריקה ללא שכבת טקסט או מבנה עמוד לא מזוהה). ראו הקישורים לעיל.*"
MIXED_PLACEHOLDER = "*הטקסט לא חולץ אוטומטית: דברי הסבר לכמה הצעות מופיעים באותו עמוד. ראו הקישורים לעיל.*"


def extract(url, page_range=None, *, links_only=False, bill_id=None):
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
                return False, None
    if links_only:
        return True, None
    document = doc_to_text(data, ext)
    if document is None:
        return False, None
    try:
        return True, notes_from_word(document, url, bill_id)
    except ValueError as exc:
        print(f"Could not identify the bill's Word text in {url}: {exc}", file=sys.stderr)
        return False, None


def link_note(table, label, cite, url, cell):
    # One enactment can amend two versions of the same Basic Law, so its
    # publication and label can legitimately occur in more than one row.
    publication = f"[{cite}]({url})" if url else cite
    prefix = f"| {label} | {publication} | "
    return re.sub(rf"^{re.escape(prefix)}[^|\n]* \|$", lambda _: prefix + cell + " |", table, flags=re.M)


def main():
    entries, plenary = read_research_manifests()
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
            e = research_entry_for_publication(entries, url, cite, law)
            if not e:
                continue
            note_file = os.path.join(OUT, law, slug(f"{cite} {label}") + ".md")
            file_path = Path(note_file)
            transcript = e.get("verified_transcript")
            if transcript:
                if transcript["source"] not in e["docs"]:
                    raise ValueError(f"Transcription source is missing from the primary documents: {transcript['source']}")
                reviewed = Path("agent-results") / transcript["path"]
            if file_path.is_file():
                header, body = read_existing_note(file_path, label, cite, url)
                # Older runs could save only supplemental links during an outage.
                # Repair only a generated placeholder, never an edited transcription.
                if (body not in (SCAN_PLACEHOLDER, MIXED_PLACEHOLDER) or
                        (not transcript and not missing_primary_documents(header, e))):
                    cell = existing_cells.get(file_path.name)
                    if not cell or (cell.startswith("[קישורים בלבד]") and body not in
                                    (SCAN_PLACEHOLDER, MIXED_PLACEHOLDER)):
                        cell = recovered_cell(file_path, body)
                    if transcript and cell == f"[קריאה]({file_path.name})" and file_path.read_bytes() == reviewed.read_bytes():
                        cell = f"[{transcript['index_label']}]({file_path.name})"
                    table = link_note(table, label, cite, url, cell)
                    continue
            if transcript:
                official = cached_document(transcript["source"])
                if official is None:
                    stats["bad_link"] += 1
                    print("  unavailable transcription source:", transcript["source"])
                    continue
                if hashlib.sha256(official).hexdigest() != transcript["sha256"]:
                    raise ValueError(f"Official source changed: {transcript['source']}. "
                                     "Recheck the transcription against the new source.")
                read_existing_note(reviewed, label, cite, url)
                with atomic_output(file_path, "wb") as f:
                    f.write(reviewed.read_bytes())
                cell = f"[{transcript['index_label']}]({file_path.name})"
                existing_cells[file_path.name] = cell
                table = link_note(table, label, cite, url, cell)
                stats["text"] += 1
                continue
            text, src, source_pages, ok_links = None, None, "", []
            missing_primary = False
            scoped_docs = {d for d in e["docs"] if has_verified_scope(d, e["bill"])}
            for d in e["docs"]:
                page_range = e.get("pages") or bill_page_range(d, e["bill"])
                links_only = e.get("mixed_bills", False) or bool(scoped_docs and d not in scoped_docs)
                ok, t = extract(d, page_range, links_only=links_only, bill_id=e["bill"])
                if not ok:
                    missing_primary = True
                    stats["bad_link"] += 1; print("  bad link:", d); continue
                location, pages = source_location(d, page_range)
                ok_links.append(f"  - <{d}>{pages}")
                if t and not text:
                    text, src, source_pages = t, location, pages
            if missing_primary and not text:
                continue  # retain any partial record and retry the primary sources next time
            for d in e.get("extra", []):
                if extract(d, links_only=True)[0]:
                    ok_links.append(f"  - <{d}>")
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
                body = MIXED_PLACEHOLDER
                link_label = "קישורים בלבד"
            else:
                body = SCAN_PLACEHOLDER
                link_label = "קישורים בלבד"
            stats["text" if text else "links_only"] += 1
            with atomic_output(file_path, "w", encoding="utf-8") as f:
                f.write(f"# דברי הסבר – {label}\n\n- חוק: {fm['title']}\n"
                        f"- פרסום: {cite}" + (f" ([PDF]({url}))" if url else "") + "\n"
                        f"- הצעת החוק: {e['issue']} (Knesset BillID {e['bill']})\n"
                        f"- מסמכי הצעת החוק:\n{links}\n"
                        + (f"- הערה: {e['note']}\n" if e.get("note") else "")
                        + (f"- מקור הטקסט: <{src}>{source_pages}\n" if src else "")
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
