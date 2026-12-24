"""Tell Bing (and other IndexNow engines) which pages changed in a push.

    python tools/site/indexnow.py <before-sha> <after-sha> [--dry-run]

Run by deploy-website.yml after Pages deploys. Changed or added pages are
submitted by their canonical URL; noindex pages are skipped; deleted pages
are submitted by their clean URL so the engine drops them. The key file is
website/<KEY>.txt. A failure only prints: it never fails the deploy.
"""
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

HOST = "gradgps.com"
KEY = "8ea081344238c853d85f785a83f7b275"
ENDPOINT = "https://api.indexnow.org/indexnow"
ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "website"
CANON = re.compile(r'<link rel="canonical" href="([^"]+)"')
NOINDEX = re.compile(r'<meta name="robots" content="[^"]*noindex', re.I)
NULL_SHA = "0" * 40


def changed(before, after):
    """(status, path) for website/*.html between two commits."""
    if not before or before == NULL_SHA:
        before = after + "~1"
    out = subprocess.run(
        ["git", "diff", "--name-status", "--no-renames", before, after, "--", "website"],
        cwd=ROOT, capture_output=True, text=True, check=True).stdout
    for line in out.splitlines():
        status, path = line.split("\t", 1)
        if path.endswith(".html"):
            yield status[0], path


def clean_url(path):
    rel = Path(path).relative_to("website").as_posix()
    if rel == "404.html":
        return None
    if rel.endswith("index.html"):
        rel = rel[: -len("index.html")]
    else:
        rel = rel[: -len(".html")]
    return f"https://{HOST}/{rel}"


def urls(before, after):
    out = []
    for status, path in changed(before, after):
        if status == "D":
            url = clean_url(path)
        else:
            html = (ROOT / path).read_text(encoding="utf-8", errors="replace")
            if NOINDEX.search(html):
                continue
            m = CANON.search(html)
            url = m.group(1) if m else clean_url(path)
        if url and url.startswith(f"https://{HOST}/"):
            out.append(url)
    return sorted(set(out))


def submit(batch):
    body = json.dumps({"host": HOST, "key": KEY,
                       "keyLocation": f"https://{HOST}/{KEY}.txt",
                       "urlList": batch}).encode()
    req = urllib.request.Request(ENDPOINT, data=body, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8",
                                          "User-Agent": "gradgps-site-deploy/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry-run" in sys.argv
    before = args[0] if args else ""
    after = args[1] if len(args) > 1 else "HEAD"
    found = urls(before, after)
    print(f"IndexNow: {len(found)} changed URL(s)")
    for u in found[:20]:
        print("  ", u)
    if dry or not found:
        return
    for i in range(0, len(found), 10000):
        try:
            print("IndexNow response:", submit(found[i:i + 10000]))
        except Exception as e:  # never fail the deploy
            print("IndexNow submit failed:", e)


if __name__ == "__main__":
    main()
