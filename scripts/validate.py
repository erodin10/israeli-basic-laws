#!/usr/bin/env python3
"""Validate the checked-in data: front-matter parses, pdf links well-formed,
notes tables point at files that exist. Run from repo root: python3 scripts/validate.py
Used by CI (.github/workflows/validate.yml) to keep the repo self-consistent.
"""
import glob, os, re, sys
import yaml

fails = 0


def fail(msg):
    global fails
    print("FAIL:", msg)
    fails += 1


# laws/
for path in sorted(glob.glob("laws/*.md")):
    t = open(path, encoding="utf-8").read()
    m = re.match(r"^---\n(.*?)\n---\n", t, re.S)
    if not m:
        fail(f"{path}: missing front-matter")
        continue
    try:
        fm = yaml.safe_load(m.group(1))
    except yaml.YAMLError as e:
        fail(f"{path}: front-matter yaml error: {e}")
        continue
    if not fm.get("title"):
        fail(f"{path}: no title")
    if "source" not in fm:
        fail(f"{path}: no source")
    for a in fm.get("amendments") or []:
        for bad in ("{{=", "}}"):
            if bad in (a.get("pdf") or "") or bad in (a.get("label") or ""):
                fail(f"{path}: wikitext remnant {bad!r} in amendment {a}")

# explanatory-notes/
for path in sorted(glob.glob("explanatory-notes/*/README.md")):
    law_dir = os.path.dirname(path)
    t = open(path, encoding="utf-8").read()
    for link in re.findall(r"\]\(([^)[\]\s]+\.md)\)", t):
        if not os.path.exists(os.path.join(law_dir, link)):
            fail(f"{path}: broken link to {link}")

# no stray files (tracked, not local build artifacts)
tracked = set()
try:
    import subprocess
    tracked = set(subprocess.run(["git", "ls-files"], capture_output=True, text=True).stdout.split())
except Exception:
    pass
for path in sorted(tracked):
    if path.startswith("__pycache__/") or path.endswith(".pyc"):
        fail(f"{path}: should not be committed")

print("OK" if not fails else f"{fails} problem(s)")
sys.exit(1 if fails else 0)
