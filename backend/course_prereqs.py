"""
Course prerequisites and corequisites, read from the PSU bulletin.

The timeline orders courses by where PSU's plan puts them (SAP path) or by course
level (Layer 1), and neither is enough on its own: re-packing a partly-complete
student's plan split ARCH 203 from its corequisites AE 421 / ARCH 231, and put
FIN 301 in the same term as the ACCTG 211 it needs. This module supplies the
facts that ordering has to respect.

Data: `scripts/bulletin_prereqs.json`, written by `scripts/scrape_bulletin_courses.py`
from each course block's "Enforced Prerequisite at Enrollment:" / "Concurrent at
Enrollment:" lines. Stored parsed, as

    {"FIN 301": {"pre": [["ENGL 15", "ENGL 30H", ...], ["ACCTG 211", ...]],
                 "co":  [...]}}

Each inner list is ONE clause — take any one of its courses — and every clause
must be met. `pre` clauses must be finished in an earlier term; `co` clauses may
be taken in the same term (or earlier).

The parse is deliberately conservative. A clause that can be met some other way
(placement exam, instructor permission, "or equivalent", semester standing) is
dropped, which can only make a constraint weaker, never invent one — being wrong
here schedules a course too early, never later than it needs to be.

"A or (B and C)" is stored exactly, as the two clauses "A or B" and "A or C": a
student holding only B still owes C. `readable()` folds them back for display.
"""

import json
import re
from functools import lru_cache
from pathlib import Path

DATA_FILE = Path(__file__).parent / "scripts" / "bulletin_prereqs.json"

_CODE = re.compile(r"\b([A-Z]{2,6}(?:-[A-Z]{1,4})?)\s?(\d{1,3}[A-Z]?)\b")

# The headings PSU uses inside a course block. One <p> can glue several together
# ("... Enforced Concurrent at Enrollment: ARCH 231"), so text is split on them.
_HEADING = re.compile(
    r"((?:Enforced\s+|Recommended\s+)?"
    r"(?:Prerequisites?|Corequisites?|Concurrents?|Concurrent\s+Courses?|Preparations?)"
    r"(?:\s+or\s+Concurrent)?(?:\s+at\s+Enrollment)?\s*:)",
    re.I,
)

# A clause mentioning any of these can be met without taking a listed course.
_ESCAPES = ("placement", "permission", "consent", "approval", "equivalent",
            "standing", "score", "exam", "instructor")

# "a grade of C or better in" — the "or" here is not an alternative.
_GRADE_PHRASE = re.compile(
    r"(?:a\s+)?(?:grade\s+of\s+)?\b[A-D][+-]?\s+or\s+(?:better|higher|above)", re.I)


def norm(code: str) -> str:
    """'MATH 140H' -> 'MATH 140', 'SPLED395W' -> 'SPLED 395'. Section letters stay
    (CAS 100A, ENGL 202C); the honors/writing/seminar suffixes are the same course."""
    code = re.sub(r"\s+", " ", (code or "").replace("\xa0", " ").strip().upper())
    m = _CODE.fullmatch(code)
    if m:
        code = f"{m.group(1)} {m.group(2).lstrip('0') or '0'}"      # "IT 002" is IT 2
    return re.sub(r"(\d)[HWMXYNS]$", r"\1", code)


def _split_top(body: str, word: str = "and") -> list[str]:
    """Split on ' and ' (and ';'), or on ' or ', outside parentheses."""
    parts, buf, depth, i = [], "", 0, 0
    sep = re.compile(rf"\s+{word}\s+|(?<=\))\s*{word}\s+|\s+{word}(?=\()" + (r"|;" if word == "and" else ""), re.I)
    while i < len(body):
        ch = body[i]
        if depth == 0 and (m := sep.match(body, i)):
            parts.append(buf); buf = ""; i = m.end(); continue
        depth = depth + 1 if ch == "(" else max(0, depth - 1) if ch == ")" else depth
        buf += ch
        i += 1
    parts.append(buf)
    return parts


def _unwrap(text: str) -> str:
    """'( A or B )' -> 'A or B', only when one pair of brackets holds all of it."""
    text = text.strip(" .,")
    while text.startswith("(") and text.endswith(")"):
        depth = 0
        for i, ch in enumerate(text):
            depth += (ch == "(") - (ch == ")")
            if depth == 0:
                break
        if i != len(text) - 1:
            break
        text = text[1:-1].strip(" .,")
    return text


def _codes(text: str) -> list[str]:
    codes: list[str] = []
    for a, b in _CODE.findall(text):
        c = norm(f"{a} {b}")
        if c not in codes:
            codes.append(c)
    # Shorthand: "CMPSC 131 or 132".
    first = _CODE.search(text)
    if first:
        for n in re.findall(r"\bor\s+(\d{2,3}[A-Z]?)\b", text):
            c = norm(f"{first.group(1)} {n}")
            if c not in codes:
                codes.append(c)
    return codes


# Stands for "met some other way" while a clause is being built; a clause holding it is dropped.
_OTHER = "*"


def _cnf(text: str, in_or: bool = False) -> list[list[str]]:
    """Every clause that must hold, each a list of alternatives."""
    text = _unwrap(text)
    parts = _split_top(text)
    if len(parts) > 1:
        return [c for p in parts for c in _cnf(p, in_or)]
    alts = _split_top(text, "or")
    if len(alts) > 1 and any(len(_split_top(_unwrap(a))) > 1 for a in alts):
        # "A or (B and C)" -> (A or B) and (A or C)
        out: list[list[str]] = [[]]
        for a in alts:
            branch = _cnf(a, True)
            if branch:
                out = [x + [c for c in y if c not in x] for x in out for y in branch]
        return [c for c in out if c]
    codes = _codes(text)
    # "PHIL 200 or 6 credits of philosophy" can be met without any listed course too.
    uncoded = len(alts) > 1 and codes and any(
        re.search(r"[A-Za-z]{2}", a) and not _codes(a) for a in alts)
    if uncoded or any(w in text.lower() for w in _ESCAPES):
        return [codes + [_OTHER]]
    if not codes:
        # As one branch of an "or" it is an alternative we can't check; alone it is just prose.
        return [[_OTHER]] if in_or and re.search(r"[A-Za-z]{2}", text) else []
    if in_or or re.search(r"\bor\b", text, re.I):
        return [codes]
    # "SPLED 395, SPLED 401, SPLED 425" with no "or" is a list of requirements.
    return [[c] for c in codes]


def _minimal(clauses: list[list[str]]) -> list[list[str]]:
    """Drop repeats and any clause a narrower one already implies."""
    keep: list[list[str]] = []
    for c in clauses:
        if any(set(k) <= set(c) for k in keep):
            continue
        keep = [k for k in keep if not set(c) <= set(k)] + [c]
    return keep


def _clauses(body: str) -> list[tuple[list[str], bool]]:
    """-> [(alternatives, mentions_concurrent)]."""
    out = []
    for part in _split_top(body):
        text = _GRADE_PHRASE.sub(" ", part.replace("\xa0", " "))
        conc = "concurrent" in text.lower()
        out.extend((c, conc) for c in _minimal([c for c in _cnf(text) if _OTHER not in c]))
    return out


def readable(clauses: list[list[str]]) -> list[list[list[str]]]:
    """Fold clauses back into how the bulletin writes them: each result is one
    requirement, a list of branches, each branch the courses it needs together.
    [[A, B], [A, C]] -> [[[A], [B, C]]], i.e. "A or (B and C)"."""
    out: list[list[list[str]]] = []
    rest = [list(c) for c in clauses]
    while rest:
        c = rest.pop(0)
        best = None
        for d in rest:
            shared = [x for x in c if x in d]
            if shared and len(shared) == len(c) - 1 == len(d) - 1:
                best = shared
                break
        if best is None:
            out.append([[x] for x in c])
            continue
        extra = lambda k: [x for x in k if x not in best]
        group = [k for k in rest if set(best) <= set(k) and len(k) == len(best) + 1]
        rest = [k for k in rest if k not in group]
        out.append([[x] for x in best] + [[extra(k)[0] for k in [c] + group]])
    return out


def parse(paragraphs: list[str]) -> dict[str, list[list[str]]]:
    """Bulletin requisite paragraphs -> {"pre": [...], "co": [...]}."""
    segs: list[tuple[str, str]] = []
    for p in paragraphs:
        p = re.sub(r"\s+", " ", p.replace("\xa0", " "))
        p = re.sub(r"\s*;\s*or\b", " or", p, flags=re.I)     # "FR 331 ; or FR 332"
        head = ""
        for piece in _HEADING.split(p):
            if _HEADING.fullmatch(piece.strip() or "x"):
                head = piece
            elif head:
                segs.append((head, piece))

    # "MATH 230 or Concurrent: MATH 232" — a dangling "or" joins the next segment
    # into one disjunction, which the weaker (concurrent) reading covers.
    merged: list[tuple[str, str]] = []
    for head, body in segs:
        if merged and re.search(r"\bor\s*$", merged[-1][1], re.I):
            merged[-1] = ("Concurrent:", merged[-1][1] + " " + body)
        else:
            merged.append((head, body))

    pre: list[list[str]] = []
    co: list[list[str]] = []
    for head, body in merged:
        hl = head.lower()
        if "recommended" in hl or "preparation" in hl:
            continue
        head_co = "concurrent" in hl or "corequisite" in hl
        for codes, conc in _clauses(body):
            dest = co if head_co or conc else pre
            if codes not in dest:
                dest.append(codes)
    out = {}
    if pre:
        out["pre"] = pre
    if co:
        out["co"] = co
    return out


@lru_cache(maxsize=1)
def _data() -> dict[str, dict]:
    try:
        raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}     # no data -> no constraints -> the timeline behaves as before
    out: dict[str, dict] = {}
    # A suffixed twin (MATH 140H) is keyed under its base code only when the base
    # course itself has no entry — the exact course's own rule wins.
    for code in sorted(raw, key=lambda k: norm(k) == k.strip().upper()):
        out[norm(code)] = raw[code]
    return out


def constraints(code: str) -> tuple[list[frozenset], list[frozenset]]:
    """(prerequisite clauses, corequisite clauses) for a course, each clause the
    set of courses any one of which meets it. A course never requires itself."""
    code = norm(code)
    rec = _data().get(code) or {}
    def _sets(key):
        return [s for s in (frozenset(c) - {code} for c in rec.get(key, [])) if s]
    return _sets("pre"), _sets("co")
