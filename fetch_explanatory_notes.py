#!/usr/bin/env python3
"""Add דברי הסבר (explanatory notes) for every amendment of the Basic Laws.

For each amendment in a law's front-matter, the official PDF link
(fs.knesset.gov.il/.../X_lsr_NNNN.pdf) is matched to its bill in the Knesset
OData API (KNS_DocumentBill). The first-reading bill (הצעת חוק לקריאה הראשונה)
is downloaded as Word, converted with macOS `textutil`, and everything from
the "דברי הסבר" heading on is saved to explanatory-notes/<law>/.

Usage (from the repo root, macOS):  python3 fetch_explanatory_notes.py
"""
import glob, json, os, re, subprocess, sys, tempfile, time, urllib.parse, urllib.request
import yaml
from pdf_notes import notes_from_pdf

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
    d = get(url)
    return d["value"] if d else []


def cached(key, fn):
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, re.sub(r"[^\w.-]", "_", key))
    if os.path.exists(p):
        return open(p, "rb").read()
    data = fn()
    if data:
        open(p, "wb").write(data)
    return data


def doc_to_text(data, ext):
    with tempfile.TemporaryDirectory() as d:
        src, dst = os.path.join(d, "in." + ext), os.path.join(d, "out.txt")
        open(src, "wb").write(data)
        r = subprocess.run(["textutil", "-convert", "txt", "-output", dst, src],
                           capture_output=True)
        return open(dst, encoding="utf-8", errors="replace").read() if r.returncode == 0 else ""


def notes_section(text):
    m = re.search(r"^\s*דברי\s*-?\s*הסבר\s*$", text, flags=re.M) or re.search(r"דברי\s*-?\s*הסבר", text)
    if not m:
        return None
    body = text[m.end():]
    body = re.sub(r"[ \t ]+", " ", body)
    body = "\n".join(l.strip() for l in body.splitlines())
    return re.sub(r"\n{3,}", "\n\n", body).strip()


def bill_for_pdf(url):
    stem = os.path.splitext(os.path.basename(urllib.parse.urlparse(url).path))[0]
    key = f"docbill_{stem}.json"
    raw = cached(key, lambda: json.dumps(
        odata("KNS_DocumentBill", f"substringof('{stem}',FilePath)")).encode())
    rows = json.loads(raw)
    return rows[0]["BillID"] if rows else None


def first_reading(bill_id):
    raw = cached(f"bill_{bill_id}.json", lambda: json.dumps(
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


def main():
    stats = {"ok": 0, "no_bill": 0, "no_doc": 0, "no_notes": 0}
    for path in sorted(sys.argv[1:] or glob.glob("laws/*.md")):
        fm = yaml.safe_load(open(path, encoding="utf-8").read().split("---\n")[1])
        law = os.path.splitext(os.path.basename(path))[0]
        rows = []
        print(fm["title"])
        for a in fm.get("amendments") or []:
            url, label, cite = a.get("pdf"), a["label"], a["cite"]
            status, note_file = "", None
            bill_id = bill_for_pdf(url) if url and "_lsr_" in url and "_ec_" not in url else None
            if label in ('ת"ט', "?"):
                continue  # corrections notices have no bill
            if not bill_id:
                stats["no_bill"] += 1; status = "לא נמצאה הצעת חוק"
            else:
                bill, docs = first_reading(bill_id)
                text = None
                for doc in docs:
                    data = cached(os.path.basename(doc["FilePath"]),
                                  lambda: get(doc["FilePath"], binary=True))
                    if data:
                        ext = os.path.splitext(doc["FilePath"])[1].lower().lstrip(".")
                        if ext == "pdf":
                            with tempfile.NamedTemporaryFile(suffix=".pdf") as tf:
                                tf.write(data); tf.flush()
                                try:
                                    text = notes_from_pdf(tf.name)
                                except Exception as e:
                                    print("  pdf error:", e, file=sys.stderr); text = None
                        else:
                            text = notes_section(doc_to_text(data, ext))
                        if text:
                            src = doc["FilePath"]; break
                if not docs:
                    stats["no_doc"] += 1; status = "אין מסמך קריאה ראשונה"
                elif not text:
                    stats["no_notes"] += 1; status = "לא אותרו דברי הסבר במסמך"
                else:
                    stats["ok"] += 1
                    os.makedirs(os.path.join(OUT, law), exist_ok=True)
                    note_file = os.path.join(OUT, law, slug(f"{cite} {label}") + ".md")
                    with open(note_file, "w", encoding="utf-8") as f:
                        f.write(f"# דברי הסבר – {label}\n\n"
                                f"- חוק: {fm['title']}\n- פרסום: {cite} ([PDF]({url}))\n"
                                f"- הצעת החוק: {bill.get('Name','')}\n"
                                f"- מקור: [{os.path.basename(src)}]({src}) "
                                f"(Knesset BillID {bill_id})\n\n"
                                "> טקסט שחולץ אוטומטית מקובץ Word של הצעת החוק; ייתכנו שגיאות עימוד. "
                                "הנוסח המחייב הוא זה שבפרסום הרשמי.\n\n---\n\n" + text + "\n")
            rows.append((label, cite, url, note_file, status))
        if rows:
            os.makedirs(os.path.join(OUT, law), exist_ok=True)
            with open(os.path.join(OUT, law, "README.md"), "w", encoding="utf-8") as f:
                f.write(f"# {fm['title']} – תיקונים ודברי הסבר\n\n| תיקון | פרסום | דברי הסבר |\n|---|---|---|\n")
                for label, cite, url, nf, st in rows:
                    link = f"[קריאה]({os.path.basename(nf)})" if nf else st
                    pub = f"[{cite}]({url})" if url else cite
                    f.write(f"| {label} | {pub} | {link} |\n")
    print(stats)


if __name__ == "__main__":
    main()
