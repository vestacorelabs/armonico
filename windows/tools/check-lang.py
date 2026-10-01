#!/usr/bin/env python3
"""Checks Lang.vb: every key in one table only, every T("key") the code asks for exists,
every Hebrew text starts with a Hebrew word, and both languages fill the same {0} places.
Run from anywhere: python3 tools/check-lang.py"""
import re, sys, pathlib
app = pathlib.Path(__file__).resolve().parent.parent
lang = (app / "Lang.vb").read_text(encoding="utf-8")
keys = re.findall(r'^\s*\{"([A-Za-z0-9_]+)", \{', lang, re.M)
seen, dup = set(), set()
for k in keys:
    (dup if k in seen else seen).add(k)
used = set()
for f in app.glob("*.vb"):
    if f.name == "Lang.vb": continue
    used |= set(re.findall(r'\bT\("([A-Za-z0-9_]+)"\s*[,)]', f.read_text(encoding="utf-8")))
missing = sorted(used - seen)

# The Hebrew of each text: when it has Hebrew in it, it starts with a Hebrew word, because
# Windows sets a notification, a tray menu or a Jump List line by its first letter; and
# English and Hebrew use the same {0}, {1} places.
pair = re.compile(r'^\s*\{"([A-Za-z0-9_]+)", \{"((?:[^"]|"")*)"(?: & vbLf & "(?:[^"]|"")*")*, "((?:[^"]|"")*)"', re.M)
heb = lambda c: "\u0590" <= c <= "\u05ff"
latin_first, holes = [], []
for m in pair.finditer(lang):
    k, en, he = m.groups()
    first = next((c for c in he if c.isalpha()), None)
    if any(heb(c) for c in he) and first and not heb(first):
        latin_first.append(k)
    if sorted(set(re.findall(r"\{\d\}", en))) != sorted(set(re.findall(r"\{\d\}", he))):
        holes.append(k)

print(f"{len(keys)} texts, {len(seen)} keys, {len(dup)} repeated, {len(missing)} asked for but missing, "
      f"{len(latin_first)} Hebrew starting in English, {len(holes)} with different {{0}} places")
for k in sorted(dup): print("  repeated:", k)
for k in missing: print("  missing:", k)
for k in latin_first: print("  Hebrew starts in English:", k)
for k in holes: print("  different {0} places:", k)
sys.exit(1 if dup or missing or latin_first or holes else 0)
