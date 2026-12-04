#!/usr/bin/env python3
"""Add דברי הסבר (explanatory notes) for every amendment of the Basic Laws.

For each amendment in a law's front-matter, the official PDF link
(fs.knesset.gov.il/.../X_lsr_NNNN.pdf) is matched to its bill in the Knesset
OData API (KNS_DocumentBill). The first-reading bill (הצעת חוק לקריאה הראשונה)
is downloaded as Word/RTF or PDF. Notes are saved to explanatory-notes/<law>/.
Existing notes and their index labels are preserved on subsequent runs.

Usage (from the repo root):  python3 fetch_explanatory_notes.py
"""
import glob, json, os, re, shutil, subprocess, sys, tempfile, time, urllib.parse, urllib.request
from contextlib import contextmanager
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

import yaml
from pdf_notes import bill_page_range, notes_from_pdf
from word_notes import has_word_scope, notes_from_word, notes_section

ODATA = "https://knesset.gov.il/Odata/ParliamentInfo.svc"
UA = "basic-laws-git-prototype/0.1 (research script)"
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cache", "knesset")
OUT = "explanatory-notes"


def get(url, binary=False):
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=90) as r:
                data = r.read()
            time.sleep(0.4)
            return data if binary else json.loads(data)
        except Exception as e:
            print("  retry:", e, file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    return None


def odata(entity, flt):
    url = f"{ODATA}/{entity}()?" + urllib.parse.urlencode({"$filter": flt, "$format": "json"})
    rows = []
    while url:
        d = get(url)
        if d is None:
            raise RuntimeError(f"Knesset OData request failed: {entity}, {flt}")
        rows.extend(d["value"])
        next_url = d.get("odata.nextLink") or d.get("@odata.nextLink")
        url = urllib.parse.urljoin(url, next_url) if next_url else None
    return rows


@contextmanager
def atomic_output(path, mode, encoding=None):
    # Keep the previous file visible until the complete replacement is closed.
    with tempfile.TemporaryDirectory(dir=path.parent) as work:
        temporary = Path(work) / path.name
        with temporary.open(mode, encoding=encoding) as output:
            yield output
        temporary.replace(path)


def cached(key, fn, valid=bool):
    os.makedirs(CACHE, exist_ok=True)
    path = Path(CACHE) / re.sub(r"[^\w.-]", "_", key)
    if path.is_file():
        data = path.read_bytes()
        if valid(data):
            return data
    data = fn()
    if not valid(data):
        return None
    with atomic_output(path, "wb") as output:
        output.write(data)
    return data


def cached_document(url):
    filename = os.path.basename(urllib.parse.urlsplit(url).path)
    if filename.lower().endswith(".pdf"):
        # Some official URLs return an HTML maintenance page with HTTP 200.
        # A partial transfer can have a PDF header but no end-of-file marker.
        def complete_pdf(data):
            return bool(data and b"%PDF-" in data[:1024] and b"%%EOF" in data[-4096:])
        return cached(filename, lambda: get(url, binary=True), valid=complete_pdf)
    return cached(filename, lambda: get(url, binary=True))


def docx_text(path):
    """Read the Writer export, including paragraphs inside anchored text boxes."""
    word = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    mc = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
    with ZipFile(path) as archive:
        body = ElementTree.fromstring(archive.read("word/document.xml")).find(word + "body")
    if body is None:
        raise ValueError("Word document has no body")

    fragments = []
    def render(node):
        if node.tag == mc + "AlternateContent":
            # DrawingML and its VML fallback describe the same text box.
            branch = node.find(mc + "Choice")
            if branch is None:
                branch = node.find(mc + "Fallback")
            if branch is not None:
                render(branch)
        elif node.tag == word + "t":
            fragments.append(node.text or "")
        elif node.tag in (word + "br", word + "cr"):
            fragments.append("\n")
        elif node.tag == word + "tab":
            fragments.append("\t")
        else:
            for child in node:
                render(child)
            if node.tag == word + "p":
                fragments.append("\n")

    render(body)
    return "".join(fragments)


def doc_to_text(data, ext):
    with tempfile.TemporaryDirectory() as work:
        directory = Path(work)
        src = directory / ("bill." + ext)
        src.write_bytes(data)
        if converter := shutil.which("textutil"):
            dst = directory / "bill.txt"
            command = [converter, "-convert", "txt", "-output", dst, src]
        elif converter := shutil.which("libreoffice") or shutil.which("soffice"):
            profile = (directory / "profile").as_uri()
            converted = directory / "converted"
            converted.mkdir()
            dst = converted / "bill.docx"
            command = [converter, f"-env:UserInstallation={profile}", "--headless",
                       "--convert-to", "docx", "--outdir", converted, src]
        else:
            print("Cannot read Word/RTF: install LibreOffice Writer (libreoffice or soffice on PATH) "
                  "or use macOS textutil.", file=sys.stderr)
            return None
        try:
            result = subprocess.run(command, capture_output=True, timeout=90)
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"Word/RTF conversion failed: {exc}", file=sys.stderr)
            return None
        if result.returncode or not dst.is_file():
            print(f"{converter} could not convert the .{ext} document.", file=sys.stderr)
            return None
        if dst.suffix == ".docx":
            try:
                return docx_text(dst)
            except (BadZipFile, ElementTree.ParseError, KeyError, ValueError) as exc:
                print(f"Cannot read converted Word document: {exc}", file=sys.stderr)
                return None
        return dst.read_text(encoding="utf-8-sig", errors="replace")


def has_verified_scope(url, bill_id):
    return bool(bill_page_range(url, bill_id) or has_word_scope(url, bill_id))


def bill_for_pdf(url):
    filename = os.path.basename(urllib.parse.urlparse(url).path)
    stem = os.path.splitext(filename)[0]
    # v1 cached transport failures as empty result sets.
    key = f"v2_docbill_{stem}.json"
    raw = cached(key, lambda: json.dumps(
        odata("KNS_DocumentBill", f"substringof('{stem}',FilePath)")).encode())
    rows = json.loads(raw)
    bill_ids = {
        row["BillID"] for row in rows
        if os.path.basename(urllib.parse.urlparse(row["FilePath"]).path).casefold() == filename.casefold()
    }
    if len(bill_ids) > 1:
        raise ValueError(f"Conflicting BillIDs for {filename}: {sorted(bill_ids)}")
    return next(iter(bill_ids), None)


def first_reading(bill_id):
    raw = cached(f"v2_bill_{bill_id}.json", lambda: json.dumps(
        {"bill": odata("KNS_Bill", f"BillID eq {bill_id}"),
         "docs": odata("KNS_DocumentBill", f"BillID eq {bill_id}")}).encode())
    d = json.loads(raw)
    bill = d["bill"][0] if d["bill"] else {}
    docs = [x for x in d["docs"] if "קריאה הראשונה" in (x.get("GroupTypeDesc") or "")]
    def kind(x):
        ext = os.path.splitext(x["FilePath"])[1].lower()
        return {".doc": 0, ".docx": 0, ".rtf": 1, ".pdf": 2}.get(ext)
    docs = sorted((x for x in docs if kind(x) is not None), key=kind)
    return bill, docs


def slug(s):
    return re.sub(r'[\\/:*?"<>|]', "", s).replace(" ", "_")


def indexed_notes(index):
    if not index.exists():
        return {}
    # Preserve curated labels such as OCR and parliamentary debate. Filenames
    # can contain parentheses, so delimit the cell with the table separator.
    cells = re.findall(r"\| (\[[^\]\n]+\]\(([^|\n]+\.md)\)) \|$",
                       index.read_text(encoding="utf-8"), re.M)
    return {name: cell for cell, name in cells}


def read_existing_note(note_file, label, cite, url):
    header, _, body = note_file.read_text(encoding="utf-8").partition("\n---\n")
    lines = header.splitlines()
    expected = f"- פרסום: {cite}" + (f" ([PDF]({url}))" if url else "")
    saved = [line for line in lines if line.startswith("- פרסום:")]
    if lines[:1] != [f"# דברי הסבר – {label}"] or saved != [expected]:
        raise ValueError(f"{note_file}: cannot reuse this note for {label}. "
                         f"Expected {expected!r}, found {saved!r}. "
                         "Check the saved note against the publication before relinking it.")
    return header, body.strip()


def recovered_cell(note_file, body):
    if body.startswith("*הטקסט לא חולץ"):
        label = "קישורים בלבד"
    elif body.startswith("> לא נמצאו דברי הסבר כתובים"):
        label = "הצגה בכנסת (קישורים)"
    elif "*טקסט שחולץ ב-OCR" in body:
        label = "קריאה (OCR)"
    else:
        label = "קריאה" if body else "מסמך"
    return f"[{label}]({note_file.name})"


def source_location(url, page_range):
    if not page_range:
        return url, ""
    first, last = page_range
    return f"{urllib.parse.urldefrag(url).url}#page={first}", f" (עמודי PDF {first}–{last})"


def read_research_manifests():
    entries, plenary = [], {}
    for source in sorted(Path("agent-results").glob("*.json")):
        batch = json.loads(source.read_text(encoding="utf-8"))
        if isinstance(batch, list):
            entries.extend(batch)
        elif isinstance(batch, dict) and isinstance(batch.get("plenary"), dict):
            plenary.update(batch["plenary"])
        else:
            raise ValueError(f"Unknown agent-results format: {source}")
    return entries, plenary


def research_entry_for_publication(entries, url, cite, law):
    stem = Path(urllib.parse.urlsplit(url or "").path).stem
    for entry in entries:
        if entry.get("pub") and entry["pub"] == stem:
            return entry
    return next((entry for entry in entries if not entry.get("pub")
                 and entry.get("cite") == cite and entry.get("law") == law), None)


def missing_primary_documents(header, entry):
    linked = set(re.findall(r"^\s*- <([^>]+)>", header, re.M))
    return [url for url in entry["docs"] if url not in linked]


def main():
    stats = {"existing": 0, "non_bill": 0, "ok": 0, "no_bill": 0, "no_doc": 0, "no_notes": 0, "unreadable": 0}
    entries, _ = read_research_manifests()
    targeted = {entry["pub"] for entry in entries if entry.get("pub") and
                (entry.get("pages") or entry.get("mixed_bills") or entry.get("verified_transcript"))}
    for path in sorted(sys.argv[1:] or glob.glob("laws/*.md")):
        fm = yaml.safe_load(open(path, encoding="utf-8").read().split("---\n")[1])
        law = os.path.splitext(os.path.basename(path))[0]
        law_dir = Path(OUT) / law
        index = law_dir / "README.md"
        existing_cells = indexed_notes(index)
        rows = []
        print(fm["title"])
        for a in fm.get("amendments") or []:
            url, label, cite = a.get("pdf"), a["label"], a["cite"]
            if label in ('ת"ט', "?"):
                continue  # correction notices have no bill
            prefix = cite.replace("״", '"').split(" ", 1)[0]
            if prefix in ('בג"ץ', 'י"פ'):
                status = "פסק דין" if prefix == 'בג"ץ' else "הודעה"
                rows.append((label, cite, url, status))
                stats["non_bill"] += 1
                continue
            note_file = law_dir / (slug(f"{cite} {label}") + ".md")
            if note_file.is_file():
                _, body = read_existing_note(note_file, label, cite, url)
                cell = existing_cells.get(note_file.name) or recovered_cell(note_file, body)
                rows.append((label, cite, url, cell))
                stats["existing"] += 1
                continue
            if url and Path(urllib.parse.urlsplit(url).path).stem in targeted:
                rows.append((label, cite, url, "ממתין לעיבוד מסמכי המקור"))
                continue
            bill_id = bill_for_pdf(url) if url and "_lsr_" in url and "_ec_" not in url else None
            if not bill_id:
                stats["no_bill"] += 1; status = "לא נמצאה הצעת חוק"
            else:
                bill, docs = first_reading(bill_id)
                # A parallel copy of a multi-bill booklet can include other
                # proposals. Prefer the documents with verified bill boundaries.
                scoped_docs = [doc for doc in docs if has_verified_scope(doc["FilePath"], bill_id)]
                docs = scoped_docs or docs
                text = None
                unreadable = False
                for doc in docs:
                    src = doc["FilePath"]
                    data = cached_document(src)
                    if not data:
                        unreadable = True
                        continue
                    ext = os.path.splitext(src)[1].lower().lstrip(".")
                    page_range = None
                    if ext == "pdf":
                        page_range = bill_page_range(src, bill_id)
                        with tempfile.NamedTemporaryFile(suffix=".pdf") as tf:
                            tf.write(data)
                            tf.flush()
                            try:
                                text = notes_from_pdf(tf.name, page_range=page_range)
                            except Exception as e:
                                print(f"Could not read {src}: {e}", file=sys.stderr)
                                unreadable = True
                    else:
                        document = doc_to_text(data, ext)
                        if document is None:
                            unreadable = True
                            continue
                        try:
                            text = notes_from_word(document, src, bill_id)
                        except ValueError as exc:
                            print(f"Could not identify the bill's Word text in {src}: {exc}", file=sys.stderr)
                            unreadable = True
                    if text:
                        break
                if not docs:
                    stats["no_doc"] += 1; status = "אין מסמך קריאה ראשונה"
                elif not text and unreadable:
                    stats["unreadable"] += 1; status = "לא ניתן היה לקרוא את מסמכי ההצעה במלואם"
                elif not text:
                    stats["no_notes"] += 1; status = "לא אותרו דברי הסבר במסמך"
                else:
                    stats["ok"] += 1
                    law_dir.mkdir(parents=True, exist_ok=True)
                    source_format = {"pdf": "PDF", "rtf": "RTF"}.get(ext, "Word")
                    status = f"[קריאה]({note_file.name})"
                    existing_cells[note_file.name] = status
                    source_url, page_label = source_location(src, page_range)
                    with atomic_output(note_file, "w", encoding="utf-8") as f:
                        f.write(f"# דברי הסבר – {label}\n\n"
                                f"- חוק: {fm['title']}\n- פרסום: {cite} ([PDF]({url}))\n"
                                f"- הצעת החוק: {bill.get('Name','')}\n"
                                f"- מקור: [{os.path.basename(src)}]({source_url}){page_label} "
                                f"(Knesset BillID {bill_id})\n\n"
                                f"> טקסט שחולץ אוטומטית מקובץ {source_format} של הצעת החוק; ייתכנו שגיאות עימוד. "
                                "הנוסח המחייב הוא זה שבפרסום הרשמי.\n\n---\n\n" + text + "\n")
            rows.append((label, cite, url, status))
        if rows:
            law_dir.mkdir(parents=True, exist_ok=True)
            with atomic_output(index, "w", encoding="utf-8") as f:
                f.write(f"# {fm['title']} – תיקונים ודברי הסבר\n\n| תיקון | פרסום | דברי הסבר |\n|---|---|---|\n")
                for label, cite, url, link in rows:
                    pub = f"[{cite}]({url})" if url else cite
                    f.write(f"| {label} | {pub} | {link} |\n")
    print(stats)


if __name__ == "__main__":
    main()
