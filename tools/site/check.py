#!/usr/bin/env python3
"""Validate the generated website before a change ships.

Usage:  python tools/site/check.py

Run AFTER regenerating (majors.py, courses.py, build.py). Exits non-zero on any
error, so it can gate a pull request (the nightly SEO agent runs it as its test
command). It reads files only; it never edits the site.

Checks:
  - shared chrome is current (build.py --check)
  - every page: one <title>, a meta description, one <h1>; indexable pages carry a
    canonical equal to their own clean URL
  - no two indexable pages share a title or a meta description
  - every internal href resolves to a file in website/
  - sitemap.xml parses; every <loc> resolves; every indexable page is listed
  - every JSON-LD block parses
  - copy rules: no wording that implies Penn State affiliation or endorsement
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "website"
ORIGIN = "https://gradgps.com"
NOINDEX = re.compile(r'<meta name="robots" content="[^"]*noindex', re.I)

# Phrases that would claim a relationship with PSU. "not affiliated with" is fine.
BANNED = [
    re.compile(r"(?<!not )(?<!n't )\bofficial(ly)? (Penn State|PSU)\b(?! (bulletin|transcript|suggested|plan|course|catalog|website|site|page))", re.I),
    re.compile(r"(?<!not )\b(endorsed|approved|sponsored) by (Penn State|PSU|the university)\b", re.I),
    re.compile(r"(?<!not )(?<!or )\bpartner(ed|ship)? with (Penn State|PSU)\b", re.I),
]


def url_of(page: Path) -> str:
    rel = page.relative_to(SITE).as_posix()
    if rel == "index.html":
        return ORIGIN + "/"
    if rel.endswith("/index.html"):
        return f"{ORIGIN}/{rel[: -len('index.html')]}"
    return f"{ORIGIN}/{rel[: -len('.html')]}"


def resolves(path: str) -> bool:
    path = path.split("#")[0].split("?")[0]
    if path in ("", "/"):
        return (SITE / "index.html").exists()
    p = SITE / path.lstrip("/")
    return p.is_file() or p.with_suffix(".html").is_file() or (p / "index.html").is_file() \
        or Path(str(p).rstrip("/") + ".html").is_file()


def main() -> int:
    errors: list[str] = []
    warns: list[str] = []

    r = subprocess.run([sys.executable, str(ROOT / "tools/site/build.py"), "--check"],
                       capture_output=True, text=True)
    if r.returncode:
        errors.append("shared chrome is stale: run tools/site/build.py\n" + (r.stdout + r.stderr)[-800:])

    pages = sorted(SITE.rglob("*.html"))
    titles: dict[str, list[str]] = defaultdict(list)
    descs: dict[str, list[str]] = defaultdict(list)
    indexable: set[str] = set()

    for page in pages:
        rel = page.relative_to(SITE).as_posix()
        html = page.read_text(encoding="utf-8")
        noindex = bool(NOINDEX.search(html))

        t = re.findall(r"<title>(.*?)</title>", html, re.S)
        if len(t) != 1 or not t[0].strip():
            errors.append(f"{rel}: needs exactly one non-empty <title> (found {len(t)})")
        d = re.findall(r'<meta name="description" content="([^"]*)"', html)
        if not noindex:
            if len(d) != 1 or not d[0].strip():
                errors.append(f"{rel}: needs exactly one meta description")
            elif not 50 <= len(d[0]) <= 175:
                warns.append(f"{rel}: meta description is {len(d[0])} chars (aim for 50-175)")
            h1 = len(re.findall(r"<h1[\s>]", html))
            if h1 != 1:
                errors.append(f"{rel}: needs exactly one <h1> (found {h1})")
            c = re.findall(r'<link rel="canonical" href="([^"]+)"', html)
            if c != [url_of(page)]:
                errors.append(f"{rel}: canonical should be {url_of(page)} (found {c})")
            indexable.add(url_of(page))
            if t:
                titles[t[0].strip()].append(rel)
            if d:
                descs[d[0].strip()].append(rel)

        for href in re.findall(r'(?:href|src)="(/[^"]*)"', html):
            if href.startswith("//"):
                continue
            if not resolves(href):
                errors.append(f"{rel}: broken internal link {href}")

        for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S):
            try:
                json.loads(block)
            except ValueError as e:
                errors.append(f"{rel}: JSON-LD does not parse ({e})")

        text = re.sub(r"<[^>]+>", " ", html)
        for rx in BANNED:
            for m in rx.finditer(text):
                if re.search(r"\bnot\b|n't\b", text[max(0, m.start() - 60):m.start()], re.I):
                    continue
                errors.append(f"{rel}: copy rule, implies PSU affiliation: \"{m.group(0)}\"")
                break

    for title, where in titles.items():
        if len(where) > 1:
            errors.append(f"duplicate <title> \"{title[:60]}\" on {len(where)} pages: {', '.join(where[:3])}")
    for desc, where in descs.items():
        if len(where) > 1:
            warns.append(f"duplicate meta description on {len(where)} pages: {', '.join(where[:3])}")

    try:
        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        locs = [e.text.strip() for e in ET.parse(SITE / "sitemap.xml").getroot().findall("s:url/s:loc", ns)]
    except (ET.ParseError, OSError) as e:
        errors.append(f"sitemap.xml does not parse: {e}")
        locs = []
    for loc in locs:
        if not loc.startswith(ORIGIN) or not resolves(loc[len(ORIGIN):]):
            errors.append(f"sitemap lists a page that does not exist: {loc}")
    if len(set(locs)) != len(locs):
        errors.append("sitemap lists a URL more than once")
    for missing in sorted(indexable - set(locs))[:20]:
        errors.append(f"indexable page missing from sitemap: {missing}")

    for w in warns[:30]:
        print("WARN ", w)
    if len(warns) > 30:
        print(f"WARN  ...and {len(warns) - 30} more warnings")
    for e in errors[:100]:
        print("ERROR", e)
    if len(errors) > 100:
        print(f"ERROR ...and {len(errors) - 100} more")
    print(f"\n{len(pages)} pages, {len(locs)} sitemap URLs: {len(errors)} errors, {len(warns)} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
