#!/usr/bin/env python3
"""Build a git repo tracking the text history of Israel's Basic Laws (חוקי יסוד).

Source: the Open Law Book (ספר החוקים הפתוח) on Hebrew Wikisource.
Every Wikisource revision is converted to Markdown; a commit is made only when
the rendered text or its amendment citations change.
Commits from all laws are replayed in chronological order.

Usage:  python3 build_basic_laws.py [output_dir]
"""
import json, os, re, subprocess, sys, tempfile, time, urllib.parse, urllib.request

API = "https://he.wikisource.org/w/api.php"
UA = "basic-laws-git-prototype/0.1 (research script)"
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache")
JUDICIARY_AMENDMENT_4 = "https://fs.knesset.gov.il/25/law/25_lsr_6165425.pdf"
JUDICIARY_AMENDMENT_4_REPEAL = "https://fs.knesset.gov.il/26/law/26_lsr_17014982.pdf"
JUDICIARY_AMENDMENT_4_REPEAL_CITE = 'ס"ח תשפ"ז, 2'
JUDICIARY_AMENDMENT_4_REPEAL_LABEL = "תיקון מס' 4 (ביטול)"
JUDICIARY_AMENDMENT_4_HISTORY = (
    "https://github.com/erodin10/israeli-basic-laws/blob/"
    "10f787a16462714478b8006a32fce7f3bb428084/laws/"
    "%D7%94%D7%A9%D7%A4%D7%99%D7%98%D7%94.md"
)


def api(**params):
    params |= {"format": "json", "formatversion": "2"}
    url = API + "?" + urllib.parse.urlencode(params)
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception as e:
            print("  retry:", e, file=sys.stderr)
            time.sleep(10 * (attempt + 1))
    raise RuntimeError("API failed: " + url)


def list_basic_laws():
    d = api(action="query", list="prefixsearch", pssearch="חוק-יסוד:", pslimit=100)
    return sorted(p["title"] for p in d["query"]["prefixsearch"]
                  if p["title"].startswith("חוק-יסוד:"))


def fetch_revisions(title):
    os.makedirs(CACHE, exist_ok=True)
    cache = os.path.join(CACHE, re.sub(r'[\\/:*?"<>| ]', "_", title) + ".json")
    try:
        with open(cache, encoding="utf-8") as f:
            cached = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        cached = []
    if cached:
        data = api(action="query", prop="revisions", titles=title, redirects=1,
                   rvprop="ids", rvdir="older", rvlimit=1)
        latest = data["query"]["pages"][0].get("revisions", [])
        if latest and latest[0]["revid"] == cached[-1]["id"]:
            return cached
    revs, cont = [], {}
    while True:
        d = api(action="query", prop="revisions", titles=title, rvslots="main",
                rvprop="ids|timestamp|user|comment|content", rvlimit=50,
                rvdir="newer", redirects=1, **cont)
        page = d["query"]["pages"][0]
        for r in page.get("revisions", []):
            revs.append({"id": r["revid"], "ts": r["timestamp"], "user": r.get("user", ""),
                         "comment": r.get("comment", ""),
                         "text": r.get("slots", {}).get("main", {}).get("content", "")})
        if "continue" not in d:
            break
        cont = d["continue"]
        time.sleep(1.5)
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        snapshot = os.path.join(tmp, "revisions.json")
        with open(snapshot, "w", encoding="utf-8") as f:
            json.dump(revs, f, ensure_ascii=False)
        os.replace(snapshot, cache)
    return revs


# ---------- wikitext -> markdown ----------

def split_args(inner):
    """Split template body on top-level pipes."""
    parts, depth, buf, i = [], 0, "", 0
    while i < len(inner):
        two = inner[i:i + 2]
        if two in ("{{", "[["):
            depth += 1; buf += two; i += 2; continue
        if two in ("}}", "]]"):
            depth -= 1; buf += two; i += 2; continue
        if inner[i] == "|" and depth == 0:
            parts.append(buf); buf = ""
        else:
            buf += inner[i]
        i += 1
    parts.append(buf)
    return [p.strip() for p in parts]


def positional(args):
    return [a for a in args if not re.match(r"^[\w\-]+=", a)]


def render_template(name, args):
    name = name.strip().replace("_", " ")
    pos = positional(args)
    if name == "ח:כותרת":
        return f"\n# {pos[0]}\n" if pos else ""
    if name in ("ח:סעיף", "ח:סעיף*", "ח:סעיף מבוטל"):
        num = pos[0] if pos else ""
        head = pos[1] if len(pos) > 1 else ""
        t = f"\n### סעיף {num}" + (f" – {head}" if head else "")
        if name == "ח:סעיף מבוטל" or "בוטל" in head:
            t += " *(בוטל)*"
        return t + "\n"
    if name in ("ח:קטע", "ח:קטע2", "ח:קטע3"):
        return f"\n## {pos[1] if len(pos) > 1 else (pos[0] if pos else '')}\n"
    if name == "ח:ת":
        return "\n"
    m = re.match(r"ח:(ת+)$", name)
    if m:  # ח:תת, ח:תתת ... sub-clauses
        depth = len(m.group(1)) - 2
        # The template can combine the first entry at several levels, e.g.
        # {{ח:תת|(ב)|(1)|(א)}}. Only the deepest label owns the following text.
        labels = pos[:1] or [""]
        if re.fullmatch(r"\([0-9א-ת]+\)", labels[0]):
            for label in pos[1:]:
                if not re.fullmatch(r"\([0-9א-ת]+\)", label):
                    break
                labels.append(label)
        return "".join("\n" + "  " * (depth + i) + "- " + label
                       for i, label in enumerate(labels)) + " "
    if name == "ח:חתימות":
        return "\n---\n" + (pos[0] if pos else "") + "\n"
    if name in ("ח:פנימי", "ח:חיצוני", "ח:הערה"):
        return pos[1] if len(pos) > 1 else (pos[0] if pos else "")
    if name == "ח:תיבה":
        return pos[0] if pos else ""
    if name in ("ח:הגדרה", "ח:מונח"):
        return f"**{pos[0]}**" if pos else ""
    return ""  # drop all other templates (navboxes, categories, layout)


def expand_templates(text):
    out, i = "", 0
    while True:
        start = text.find("{{", i)
        if start < 0:
            return out + text[i:]
        out += text[i:start]
        depth, j = 0, start
        while j < len(text):
            if text.startswith("{{", j): depth += 1; j += 2
            elif text.startswith("}}", j):
                depth -= 1; j += 2
                if depth == 0: break
            else: j += 1
        inner = text[start + 2:j - 2]
        args = split_args(inner)
        rendered_args = [expand_templates(a) for a in args[1:]]
        out += render_template(args[0], rendered_args)
        i = j


def wiki_to_md(text):
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"<noinclude>.*?</noinclude>", "", text, flags=re.S)
    text = re.sub(r"</?(includeonly|onlyinclude|span|div|center|small|big)[^>]*>", "", text)
    text = re.sub(r"<br\s*/?>", " ", text)
    text = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>", "", text, flags=re.S)
    # Only the clause templates set Markdown list depth.
    text = re.sub(r"^[ \t]+", "", text, flags=re.M)
    text = expand_templates(text)
    text = re.sub(r"\[\[(?:קטגוריה|Category|File|קובץ|תמונה):[^\]]*\]\]", "", text)
    text = re.sub(r"\[\[[^\]|]*\|([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"\[https?://\S+ ([^\]]*)\]", r"\1", text)
    text = re.sub(r"'''(.*?)'''", r"**\1**", text)
    text = re.sub(r"''(.*?)''", r"*\1*", text)
    text = re.sub(r"^(=+)\s*(.*?)\s*\1\s*$", lambda m: "#" * len(m.group(1)) + " " + m.group(2),
                  text, flags=re.M)
    text = re.sub(r"^__\w+__$", "", text, flags=re.M)
    # normalize: Hebrew maqaf/geresh variants, whitespace
    text = text.replace("־", "-").replace("״", '"').replace("׳", "'")
    lines = []
    for line in text.splitlines():
        indent = re.match(r"^ +(?=- )", line)
        content = re.sub(r"[ \t]+", " ", line.strip())
        lines.append((indent[0] if indent else "") + content)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n")
    return text + "\n"


def amendments(wikitext):
    """Structured citations from the header box.

    {{ח:תיבה|תשנ״א, 86|תיקון מס׳ 5|URL}}, {{ח:תיבה|90|...}} -> page 90 inherits year תשנ״א.
    Returns a list of dicts: cite (ס"ח <year>, <page>), label, url.
    """
    head = wikitext.split("{{ח:סוגר}}")[0]
    # wikitext escapes '=' as {{=}} inside template args (e.g. URLs); unescape
    # first, otherwise the arg regex truncates the URL at the first "}}".
    head = head.replace("{{=}}", "=")
    out, journal, year = [], 'ס"ח', ""
    page = r"(?:[0-9]+|[IVXLCDM]+)"
    publication = re.compile(
        rf'(?:(ס"ח|י"פ|ק"ת)\s+)?(?:(ה?ת[א-ת"\']*)\s*,\s*)?'
        rf'((?:עמ[\'.]?\s+)?{page}(?:\s*,\s*{page})*)'
    )
    for m in re.finditer(r"\{\{ח:תיבה\|([^|}]*)\|?([^|}]*)\|?([^|}]*)\}\}", head):
        ref = m.group(1).strip().replace("״", '"').replace("׳", "'")
        citation = ref
        match = publication.fullmatch(ref)
        if match:
            new_journal, new_year, pages = match.groups()
            if new_journal and new_journal != journal:
                journal, year = new_journal, ""
            year = new_year or year
            if year:
                citation = f"{journal} {year}, {pages}"
        label = m.group(2).strip().replace("־", "-").replace("״", '"').replace("׳", "'")
        url = m.group(3).strip().replace("&amp;", "&")
        url = re.sub(r"^http://fs\.knesset\.gov\.il/", "https://fs.knesset.gov.il/", url)
        out.append({"cite": citation, "label": label or "?", "url": url})
    return out


def amendment_key(a):
    return (a["cite"], a["label"])


def judiciary_amendment_4_overlay(md):
    """Restore material absent from Wikisource revision 3019763."""
    previous = "- (ג) הועדה רשאית לפעול אף אם פחת מספר חבריה, כל עוד לא פחת משבעה."
    start = "(החל מיום תחילת כהונתה של הכנסת העשרים ושש):"
    current = f"- (ג) {start} " + previous.removeprefix("- (ג) ")[:-1]
    current += ", והמניין החוקי בישיבותיה הוא חמישה חברים."
    transition = (
        f"> **[תיקון מס' 4, סעיף 3 — תחילה ותחולה]({JUDICIARY_AMENDMENT_4}#page=4):** "
        "תחילתו של חוק-יסוד זה ביום תחילת כהונתה של הכנסת העשרים ושש; מהמועד "
        "האמור ועד להקמת ועדה לבחירת שופטים לפי הוראות חוק-יסוד זה, תמשיך לכהן "
        "הוועדה לבחירת שופטים שהוקמה לפני תחילתו של חוק-יסוד זה, ויחולו עליה הוראות "
        "חוק היסוד כנוסחו ערב תחילתו של חוק-יסוד זה, ובלבד שהוועדה לא תבחר שופטים, "
        "והחלטות אחרות שלה בתקופה כאמור יתקבלו על דעת כל החברים המכהנים בוועדה."
    )
    replacements = {
        f"- {start}\n\n  - (1) הוועדה תהיה של תשעה חברים": (
            f"- (ב) {start}\n\n  - (1) הוועדה תהיה של תשעה חברים"
        ),
        previous: (
            previous + f"\n\n{current}\n\n"
            f"> מקור לתוספת בדבר המניין החוקי: [תיקון מס' 4, סעיף 1(2)]"
            f"({JUDICIARY_AMENDMENT_4}#page=2)."
        ),
        "### סעיף 5 – אזרחות": transition + "\n\n### סעיף 5 – אזרחות",
    }
    for old, new in replacements.items():
        if md.count(old) != 1:
            raise ValueError("Unexpected text in the pinned Judiciary revision")
        md = md.replace(old, new, 1)
    return md


def render_revision(title, wikitext, *, revision_id=None):
    md = wiki_to_md(wikitext)
    cites = amendments(wikitext)
    if title == "חוק-יסוד: השפיטה" and revision_id == 3019763:
        md = judiciary_amendment_4_overlay(md)
    if title == "חוק-יסוד: השפיטה":
        for entry in cites:
            if (entry["label"], entry["cite"]) == (
                JUDICIARY_AMENDMENT_4_REPEAL_LABEL, JUDICIARY_AMENDMENT_4_REPEAL_CITE
            ):
                entry["url"] = JUDICIARY_AMENDMENT_4_REPEAL
        if revision_id == 3107932:
            heading = "## תוכן עניינים"
            note = (
                "> **הערת ארכיון:** [ביטול תיקון מס' 4]"
                f"({JUDICIARY_AMENDMENT_4_REPEAL}#page=2) פורסם ונכנס לתוקף "
                "ב־13 בדצמבר 2026 (ספר החוקים 3580, עמ׳ 2). "
                "סעיף 2 לחוק המבטל השיב את ההוראות לנוסחן ערב תחילת תיקון מס׳ 4. "
                f"[הנוסח ההיסטורי]({JUDICIARY_AMENDMENT_4_HISTORY}) "
                "מתעד את תיקון מס׳ 4, שתחילתו ב־10 בנובמבר 2026, "
                "ואת הוראת המעבר שבסעיף 3 לתיקון. חלון התוקף אינו מעיד "
                "שהוקמה ועדה לפי התיקון או שנעשה שימוש במניין החוקי שנקבע בו."
            )
            if md.count(heading) != 1:
                raise ValueError("Unexpected heading in the pinned Judiciary repeal revision")
            md = md.replace(heading, note + "\n\n" + heading, 1)
    if title == "חוק-יסוד: לימוד תורה":
        # The original Wikisource citation gives the booklet number as the page.
        # The gazette lists booklet 3543, page 752. Keep the wiki revision as source.
        for entry in cites:
            if entry["label"] == title and entry["cite"] == 'ס"ח תשפ"ו, 3543':
                entry["cite"] = 'ס"ח תשפ"ו, 752'
                entry["url"] = "https://fs.knesset.gov.il/25/law/25_lsr_14112739.pdf"
                md = re.sub(r'^ס"ח תשפ"ו, 3543\b', entry["cite"], md, count=1, flags=re.M)
    return md, cites


def slug(title):
    s = title.replace("חוק-יסוד:", "").strip()
    return re.sub(r'[\\/:*?"<>|]', "", s).replace(" ", "_") + ".md"


# ---------- git replay ----------

def git(repo, *args, env=None):
    subprocess.run(["git", "-C", repo, *args], check=True, env=env,
                   stdout=subprocess.DEVNULL)


def main():
    repo = os.path.realpath(sys.argv[1] if len(sys.argv) > 1 else "basic-laws")
    if os.path.exists(repo) and (not os.path.isdir(repo) or os.listdir(repo)):
        sys.exit(f"Choose a new or empty output directory: {repo}")

    events = []
    for title in list_basic_laws():
        print("fetching", title)
        revs = fetch_revisions(title)
        last = None
        for r in revs:
            if r["text"].lstrip().upper().startswith("#REDIRECT") or r["text"].startswith("#הפניה"):
                continue
            md, cites = render_revision(title, r["text"], revision_id=r["id"])
            if (md, cites) == last or len(md) < 80:
                continue
            last = (md, cites)
            events.append((r["ts"], title, r, md, cites))
        print(f"  {len(revs)} wiki revisions -> {sum(1 for e in events if e[1]==title)} text changes")

    events.sort(key=lambda e: e[0])
    parent = os.path.dirname(repo)
    os.makedirs(parent, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as temp:
        staged = os.path.join(temp, "archive")
        stats = write_history(staged, events)
        try:
            # POSIX rename replaces an empty directory atomically and refuses
            # a populated one, including a repository created during the fetch.
            if os.path.isdir(repo):
                os.chmod(staged, os.stat(repo).st_mode)
                if os.name == "nt":
                    os.rmdir(repo)  # Windows rename requires an absent destination.
            os.rename(staged, repo)
        except OSError as exc:
            sys.exit(f"Could not publish the rebuilt repository at {repo}: {exc}")
    print(f"\nDone: {len(events)} commits in {repo} {stats}")


def write_history(repo, events):
    os.makedirs(os.path.join(repo, "laws"))
    git(repo, "init", "-q", "-b", "main")
    seen = {}          # title -> set of amendment keys already committed
    stats = {"amend": 0, "edit": 0, "init": 0}
    for ts, title, r, md, cites in events:
        path = os.path.join(repo, "laws", slug(title))
        front = "---\n" + f"title: {json.dumps(title, ensure_ascii=False)}\n" + \
                f"source: https://he.wikisource.org/w/index.php?oldid={r['id']}\n"
        if cites:
            front += "amendments:\n" + "".join(
                f"  - cite: {json.dumps(c['cite'], ensure_ascii=False)}\n    label: {json.dumps(c['label'], ensure_ascii=False)}\n" +
                (f"    pdf: {json.dumps(c['url'])}\n" if c["url"] else "") for c in cites)
        front += "---\n"
        with open(path, "w", encoding="utf-8") as f:
            f.write(front + md)
        git(repo, "add", "--", path)
        comment = re.sub(r"\[\[[^\]|]*\|([^\]]*)\]\]", r"\1", r["comment"]).strip() or "(no edit summary)"
        prev = seen.get(title)
        new = [c for c in cites if prev is not None and amendment_key(c) not in prev]
        seen[title] = (prev or set()) | {amendment_key(c) for c in cites}
        trailers = f"Wikisource-Revision: {r['id']}\nWikisource-Editor: {r['user']}\n"
        if prev is None:
            stats["init"] += 1
            subject = f"{title}: נוסח ראשון" + (f" (כולל {len(cites)} פרסומים, אחרון: {cites[-1]['label']} – {cites[-1]['cite']})" if cites else "")
        elif new:
            stats["amend"] += 1
            subject = f"{title}: " + "; ".join(f"{c['label']} ({c['cite']})" for c in new)
            trailers += "".join(f"Amendment: {c['label']} | {c['cite']} | {c['url']}\n" for c in new)
        else:
            stats["edit"] += 1
            subject = f"{title}: עריכת נוסח (ללא תיקון חדש)"
        msg = f"{subject}\n\nWikisource edit summary: {comment}\n\n{trailers}"
        env = os.environ | {"GIT_AUTHOR_DATE": ts, "GIT_COMMITTER_DATE": ts,
                            "GIT_AUTHOR_NAME": r["user"] or "unknown",
                            "GIT_AUTHOR_EMAIL": "wikisource@invalid",
                            "GIT_COMMITTER_NAME": "basic-laws-bot",
                            "GIT_COMMITTER_EMAIL": "bot@invalid"}
        subprocess.run(["git", "-C", repo, "commit", "-q", "--allow-empty-message", "-F", "-"],
                       input=msg.encode(), env=env, check=True)

    readme = """# חוקי היסוד – היסטוריית נוסח ב-git

Each file in `laws/` tracks a Basic Law. The reconstructed history records
changes to its text and amendment citations from the Open Law Book on Hebrew
Wikisource (ספר החוקים הפתוח), dated by the Wikisource edit time.

**Not an official source.** The binding text is the one published in רשומות.
Commit dates are wiki edit dates, not publication/effective dates; see the
`amendments` list in each file's front-matter for the ס"ח citations.

    git log --follow -p laws/הכנסת.md                # every change to one law
    git blame laws/הממשלה.md                         # who/when for each line
    git show $(git rev-list -1 --before=2015-01-01 main):laws/הממשלה.md
"""
    open(os.path.join(repo, "README.md"), "w", encoding="utf-8").write(readme)
    git(repo, "add", "README.md")
    git(repo, "-c", "user.name=basic-laws-bot", "-c", "user.email=bot@invalid",
        "commit", "-q", "-m", "Add README")
    return stats


if __name__ == "__main__":
    main()
