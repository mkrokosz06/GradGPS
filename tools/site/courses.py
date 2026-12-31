#!/usr/bin/env python3
"""Generate the per-course SEO pages under website/courses/.

Usage:  python tools/site/courses.py      (after majors.py, which links to these)

One page for every Penn State course a University Park Suggested Academic Plan or
Entrance to Major gate names (majors.course_page_codes()). Each page answers what the
bulletin's course entry doesn't on one page: which majors' plans include the course
and in which semester, which entrance gates it counts toward, which courses need it
first, and its General Education categories.

Also writes:
  /courses/                index (departments + gen-ed categories)
  /courses/<dept>          the published courses in one subject
  /courses/gen-ed-<cat>    every course carrying one gen-ed attribute
and the courses block of sitemap.xml.

PSU's course descriptions are deliberately not reproduced; each page links to the
bulletin entry instead. Prerequisites come from backend/scripts/bulletin_prereqs.json,
which drops any clause with an escape hatch (placement, permission, standing), so the
page says so rather than presenting the list as complete.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote

import majors as M

OUT = M.SITE / "courses"
esc = M.esc

sys.path.append(str(M.BACKEND))
from course_prereqs import readable  # noqa: E402

PREREQS = M.load(M.BACKEND / "scripts" / "bulletin_prereqs.json")
GEN_ED_RAW = M.load(M.BACKEND / "scripts" / "gen_ed_courses.json")
GEN_ED_SLUG = {
    "GA": "arts", "GH": "humanities", "GN": "natural-sciences",
    "GS": "social-and-behavioral-sciences", "GHW": "health-and-wellness",
    "GQ": "quantification", "US": "united-states-cultures", "IL": "international-cultures",
}
ORDINAL = {1: "1st", 2: "2nd", 3: "3rd", 4: "4th", 5: "5th"}

COURSE_CTA = """  <section class="cta">
    <div class="wrap">
      <img class="pin" src="/logo.png" width="68" height="68" alt="" aria-hidden="true" />
      <h2>Planning when to take it?</h2>
      <p>GradGPS reads your LionPATH transcript and lays out every semester you have left, with each course placed after its prerequisites, including AP, transfer credit and switched majors.</p>
      <a class="btn btn-navy" href="/download">Get the app</a>
      <p class="hero-note">Free &middot; iPhone &middot; not affiliated with Penn State</p>
    </div>
  </section>"""


HUB_CTA = """  <section class="cta">
    <div class="wrap">
      <img class="pin" src="/logo.png" width="68" height="68" alt="" aria-hidden="true" />
      <h2>Which of these do you still need?</h2>
      <p>GradGPS reads your LionPATH transcript, runs a degree audit for your major and lays out every semester you have left, with each course placed after its prerequisites.</p>
      <a class="btn btn-navy" href="/download">Get the app</a>
      <p class="hero-note">Free &middot; iPhone &middot; not affiliated with Penn State</p>
    </div>
  </section>"""


def bulletin_url(code: str) -> str:
    return f"https://bulletins.psu.edu/search/?P={quote(code)}"


def credits_label(code: str) -> str:
    c = M.COURSES[code]
    lo, hi = c.get("credits"), c.get("credits_max")
    if lo is None:
        return ""
    if hi and hi != lo:
        return f"{M.fmt_cr(lo)}-{M.fmt_cr(hi)} credits"
    return f"{M.fmt_cr(lo)} credit{'' if lo == 1 else 's'}"


def dept_of(code: str) -> str:
    return code.rsplit(" ", 1)[0]


def course_num(code: str) -> tuple[int, str]:
    m = re.match(r"(\d+)(\w*)", code.rsplit(" ", 1)[1])
    return (int(m.group(1)), m.group(2)) if m else (0, "")


# ── Where each course sits in the published plans ──────────────────────────────

def plan_pages() -> list[tuple[str, str, dict]]:
    """(page slug, display name, template) for every published plan page, using the
    same slugs majors.py writes."""
    bases, options = {}, defaultdict(list)
    for f in sorted(M.TEMPLATES.glob("*.json")):
        tpl = M.load(f)
        if tpl.get("subplan"):
            options[tpl["program_name"]].append(tpl)
        else:
            bases[tpl["program_name"]] = tpl
    slug_of = M.unique_slugs(sorted(bases))
    out = []
    for program, base in bases.items():
        slug = slug_of[program]
        opts = options.get(program, [])
        if opts:
            for t in opts:
                out.append((f"{slug}-{M.slugify(t['subplan'])}", f"{program}, {t['subplan']} Option", t))
        else:
            out.append((slug, program, base))
    return out


def placements(published: set[str]) -> dict[str, list[dict]]:
    """course -> [{slug, name, year, season, alternatives}] across every plan page."""
    out: dict[str, list[dict]] = defaultdict(list)
    for slug, name, tpl in plan_pages():
        seen = set()
        for sem in tpl["semesters"]:
            for slot in sem["slots"]:
                codes = [slot["code"]] if slot["type"] == "course" else (slot.get("codes") or [])
                if slot["type"] not in ("course", "choose_one"):
                    continue
                for code in codes:
                    key = M.canon(code)
                    if key not in published or (key, slug) in seen:
                        continue
                    seen.add((key, slug))
                    out[key].append({
                        "slug": slug, "name": name,
                        "year": sem["year"], "season": sem["term_season"],
                        "alternatives": [c for c in codes if M.canon(c) != key],
                    })
    return out


def gates(published: set[str]) -> dict[str, list[tuple[str, str]]]:
    """course -> [(program, page slug or "")] whose Entrance to Major names it. A program
    with options links its overview page, not one option; one without a plan, no page."""
    bases = {}
    for f in M.TEMPLATES.glob("*.json"):
        tpl = M.load(f)
        if not tpl.get("subplan"):
            bases[tpl["program_name"]] = tpl
    overview = M.unique_slugs(sorted(bases))
    out: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for program, spec in M.ENTRANCE.items():
        for code in M.gate_codes(spec):
            key = M.canon(code)
            # Only majors with a published page: the spec also holds branch-campus and
            # plan-less programs (and a few names the scrape cut short).
            if key in published and program in overview and all(p != program for p, _ in out[key]):
                out[key].append((program, overview.get(program, "")))
    return out


def prereq_clauses(code: str, key: str = "pre") -> list[list[str]]:
    rec = PREREQS.get(code) or PREREQS.get(re.sub(r"[WHMXY]$", "", code)) or {}
    return [c for c in rec.get(key, []) if c]


def leads_to(published: set[str]) -> dict[str, set[str]]:
    """course -> courses that list it as a prerequisite."""
    out: dict[str, set[str]] = defaultdict(set)
    for code, rec in PREREQS.items():
        target = M.canon(code)
        if not target:
            continue
        for clause in rec.get("pre", []):
            for c in clause:
                k = M.canon(c)
                if k and k != target:
                    out[k].add(target)
    return out


def prereq_phrase(code: str, key: str = "pre", max_clauses: int = 4, max_opts: int = 3) -> str:
    """Plain-text summary of the listed prerequisites, e.g. "EE 210 or EE 315; and MATH 230"."""
    clauses = readable(prereq_clauses(code, key))
    bits = []
    for rule in clauses[:max_clauses]:
        opts = [b[0] if len(b) == 1 else " and ".join(b) if len(rule) == 1 else f"({' and '.join(b)})" for b in rule]
        if len(opts) > max_opts:
            shown = max(1, max_opts - 1)
            extra = len(opts) - shown
            bits.append(" or ".join(opts[:shown]) + f" or {extra} other option{'' if extra == 1 else 's'}")
        else:
            bits.append(" or ".join(opts))
    rest = len(clauses) - len(bits)
    if rest > 0:
        bits.append(f"{rest} more requirement{'' if rest == 1 else 's'}")
    if len(bits) <= 1:
        return "".join(bits)
    return "; ".join(bits[:-1]) + "; and " + bits[-1] if any(" or " in b for b in bits) else ", ".join(bits[:-1]) + " and " + bits[-1]


def course_desc(code: str, title: str, cr: str, n: int, when: str | None) -> str:
    """Meta description that states the facts (credits, listed prerequisites, plans), under ~160 chars."""
    base = (f"{code} ({cr})" if cr else code) + f" at Penn State: {title}."
    if n:
        plan_full = f"In {n} major{chr(39) + 's' if n == 1 else 's' + chr(39)} suggested plan{'' if n == 1 else 's'}" + (f", {when}." if when else ".")
        plan_short = plan_full.split(",")[0].rstrip(".") + "."
    else:
        plan_full = plan_short = "Counts toward Entrance to Major."
    tries = []
    if prereq_clauses(code):
        for mc, mo in ((2, 3), (2, 2), (1, 2), (1, 1)):
            pre = f"Prerequisites: {prereq_phrase(code, max_clauses=mc, max_opts=mo)}."
            tries += [f"{base} {pre} {plan_full}", f"{base} {pre} {plan_short}"]
        tries += [f"{base} {plan_full} Prerequisites and what it unlocks.", f"{base} {plan_full}", f"{base} {plan_short}"]
    else:
        tries += [f"{base} {plan_full} See which majors take it and when, and what it unlocks.",
                  f"{base} {plan_full}", f"{base} {plan_short}"]
    for t in tries:
        if len(t) <= 160:
            return t
    return tries[-1]


def gen_ed_of(code: str) -> list[str]:
    rec = GEN_ED_RAW.get(code) or GEN_ED_RAW.get(re.sub(r"[WHMXY]$", "", code))
    return [a for a in (rec or {}).get("attrs", []) if a in GEN_ED_SLUG]


# ── HTML ──────────────────────────────────────────────────────────────────────

def link(code: str, published: set[str]) -> str:
    key = M.canon(code)
    if key in published:
        return f'<a class="c-code" href="/courses/{M.course_slug(key)}">{esc(code)}</a>'
    return f'<span class="c-code">{esc(code)}</span>'


def link_titled(code: str, published: set[str]) -> str:
    t = M.title_of(code)
    return link(code, published) + (f' <span class="c-title">{esc(t)}</span>' if t else "")


def section(title: str, lede: str, body: str) -> str:
    lede_html = f'<p class="section-lede">{lede}</p>' if lede else ""
    return f"""  <section class="block major-block">
    <div class="wrap">
      <h2>{title}</h2>
      {lede_html}
      <div class="prose major-prose">{body}</div>
    </div>
  </section>"""


def when_label(p: dict) -> str:
    return f'{ORDINAL.get(p["year"], str(p["year"]) + "th")} year, {M.TERMS.get(p["season"], p["season"])}'


def typical_year(places: list[dict]) -> str | None:
    if not places:
        return None
    year, n = Counter(p["year"] for p in places).most_common(1)[0]
    word = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth"}.get(year)
    if not word or n * 2 < len(places):
        return None
    return f"usually in the {word} year"


def plan_rows(rows_in: list[dict], published: set[str]) -> str:
    rows = []
    for p in sorted(rows_in, key=lambda p: (p["year"], p["season"] != "FA", p["name"].lower())):
        alt = ""
        if p["alternatives"]:
            alt = '<span class="m-meta"> or ' + ", ".join(link(c, published) for c in p["alternatives"]) + "</span>"
        rows.append(f'<tr><td><a href="/majors/{p["slug"]}">{esc(p["name"])}</a>{alt}</td>'
                    f'<td class="cr">{when_label(p)}</td></tr>')
    return (f'<div class="sem course-sem"><table><thead><tr><th scope="col">Major</th><th scope="col" class="cr">When</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


SEASON_ORDER = {"FA": 0, "SP": 1, "SU": 2}


def when_chart(code: str, places: list[dict], req: list[dict]) -> str:
    """Bar chart (a table with CSS bars) of the semester plans schedule the course in."""
    req_ids = {id(p) for p in req}
    by: dict[tuple[int, str], list[int]] = defaultdict(lambda: [0, 0])
    for p in places:
        by[(p["year"], p["season"])][0 if id(p) in req_ids else 1] += 1
    top = max(a + b for a, b in by.values())
    mixed = bool(req) and len(req) < len(places)
    rows = []
    for (year, season), (a, b) in sorted(by.items(), key=lambda kv: (kv[0][0], SEASON_ORDER.get(kv[0][1], 3))):
        label = when_label({"year": year, "season": season})
        bars = ""
        if a:
            bars += f'<span class="bar-req" style="width:{100 * a / top:.1f}%"></span>'
        if b:
            bars += f'<span class="bar-opt" style="width:{100 * b / top:.1f}%"></span>'
        count = f"{a + b}" + (f' <span class="m-meta">({a} required)</span>' if mixed else "")
        rows.append(f'<tr><td>{label}</td><td class="bar-cell" aria-hidden="true">{bars}</td><td class="cr">{count}</td></tr>')
    key = ('<p class="chart-key"><span class="key-req"></span> required by name '
           '<span class="key-opt"></span> one of the options</p>') if mixed else ""
    return (f'<h3>When plans schedule {esc(code)}</h3>{key}'
            f'<div class="sem course-sem when-chart"><table><thead><tr><th scope="col">Semester</th>'
            f'<th scope="col" class="bar-cell"><span class="sr-only">Share</span></th><th scope="col" class="cr">Plans</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


def need_section(code: str, places: list[dict], req: list[dict], opt: list[dict], published: set[str]) -> str:
    n = len(places)
    plans = lambda k: f"{k} University Park major plan{'' if k == 1 else 's'}"
    if req and opt:
        answer = (f"{esc(code)} is required by name in {plans(len(req))}, and in {len(opt)} more it is one of "
                  f"the courses you can choose from.")
    elif req:
        answer = f"{esc(code)} is required by name in {plans(len(req))}."
    else:
        answer = (f"No University Park major plan requires {esc(code)} by name; in {plans(len(opt))} it is one "
                  f"of the courses you can choose from.")
    sem, k = Counter((p["year"], p["season"]) for p in places).most_common(1)[0]
    if n >= 3:
        answer += (f" Plans most often schedule it in {M.TERMS.get(sem[1], sem[1])} of year {sem[0]} "
                   f"({k} of {n}).")
    answer += " Your adviser confirms what your own plan needs."
    body = when_chart(code, places, req) if n >= 3 else ""
    if req:
        body += f'<h3>Required by name ({len(req)})</h3>' + plan_rows(req, published)
    if opt:
        body += (f'<h3>One of the options ({len(opt)})</h3><p>The plan lets you take another course instead; '
                 f'the alternatives are listed next to each major.</p>') + plan_rows(opt, published)
    return section(f"Which majors need {esc(code)}?", answer,
                   f"<p>From each major&rsquo;s Penn State suggested academic plan.</p>{body}")


def course_page(code: str, published: set[str], places: list[dict], gate_list: list[tuple[str, str]],
                unlocks: set[str]) -> str:
    title = M.COURSES[code]["title"]
    cr = credits_label(code)
    slug = M.course_slug(code)
    url = f"https://gradgps.com/courses/{slug}"
    dept = dept_of(code)
    cats = gen_ed_of(code)
    n = len(places)

    when = typical_year(places)
    req = [p for p in places if not p["alternatives"]]
    opt = [p for p in places if p["alternatives"]]
    if n:
        reach = f"It appears in {n} University Park major plan{'' if n == 1 else 's'}" + (f", {when}" if when else "") + "."
        if req and opt:
            reach += f" Of those, {len(req)} require it by name and {len(opt)} list it as one of the options."
        elif opt:
            reach += f" In {'that plan' if n == 1 else 'each'} it is one of the options, not required by name."
    else:
        reach = "It counts toward the Entrance to Major for the programs below."
    pre_txt, co_txt = prereq_phrase(code), prereq_phrase(code, "co")
    if pre_txt:
        reach += f" Listed prerequisites: {esc(pre_txt)}."
    if co_txt:
        reach += f" Can be taken alongside: {esc(co_txt)}."
    if unlocks:
        reach += f" It is a prerequisite for {len(unlocks)} course{'' if len(unlocks) == 1 else 's'}."
    page_title = f"{code}: {title} | Penn State"
    if len(page_title) > 65:
        page_title = f"{code}: {title}"
    desc = course_desc(code, title, cr, n, when)

    head = M.meta(page_title, desc, url, [
        ("Home", "https://gradgps.com/"), ("Courses", "https://gradgps.com/courses/"),
        (dept, f"https://gradgps.com/courses/{M.slugify(dept)}"), (code, url),
    ])

    facts = [esc(cr)] if cr else []
    facts += [f'<a href="/courses/gen-ed-{GEN_ED_SLUG[c]}">{esc(M.GEN_ED[c])} ({c})</a>' for c in cats]

    parts = []
    if places:
        parts.append(need_section(code, places, req, opt, published))
    if gate_list:
        items = "".join(
            f'<li><a href="/majors/{s}">{esc(p)}</a></li>' if s else f"<li>{esc(p)}</li>"
            for p, s in sorted(gate_list, key=lambda x: x[0].lower())
        )
        parts.append(section(
            "Counts toward Entrance to Major",
            f"These majors list {esc(code)} (or it as one of the options) among the courses to finish before entering the major.",
            f'<ul class="major-list">{items}</ul>',
        ))

    pre, co = prereq_clauses(code), prereq_clauses(code, "co")
    if pre or co:
        lines = []
        def one(rule: list[list[str]]) -> str:
            # A branch of several courses ("ACCTG 201 and ACCTG 202") needs all of them.
            return M.OR.join(
                link_titled(b[0], published) if len(b) == 1
                else "both " * (len(b) == 2) + "all of " * (len(b) > 2)
                     + " and ".join(link_titled(c, published) for c in b)
                for b in rule)

        for rule in readable(pre):
            lines.append("<li>" + one(rule) + "</li>")
        for rule in readable(co):
            lines.append("<li>" + one(rule)
                         + ' <span class="m-meta">(can be taken at the same time)</span></li>')
        body = (f'<ul class="req-list">{"".join(lines)}</ul>'
                f'<p>Some prerequisites can also be met by placement, permission or class standing, and those aren&rsquo;t listed here. '
                f'<a href="{bulletin_url(code)}">Check the bulletin</a> for the full rule.</p>')
        parts.append(section("Before you take it", "Each line is one requirement; any "
                             + ("option" if any(len(b) > 1 for r in readable(pre) + readable(co) for b in r) else "course")
                             + " on the line meets it.", body))

    if unlocks:
        items = "".join(f"<li>{link_titled(c, published)}</li>"
                        for c in sorted(unlocks, key=lambda c: (dept_of(c), course_num(c))))
        parts.append(section("What it leads to", f"Courses that list {esc(code)} as a prerequisite.",
                             f'<ul class="req-list">{items}</ul>'))

    main = f"""  <div class="wrap page-head">
    <p class="kicker"><a href="/courses/">Courses</a> &rsaquo; <a href="/courses/{M.slugify(dept)}">{esc(dept)}</a> &rsaquo; {esc(code)}</p>
    <h1>{esc(code)}: {esc(title)}</h1>
    <p class="lede">{" &middot; ".join(facts)}{"<br />" if facts else ""}{reach}</p>
    <p class="source">Course description and full details: <a href="{bulletin_url(code)}">{esc(code)} in the Penn State Undergraduate Bulletin</a>.
    GradGPS is an independent student project and isn&rsquo;t affiliated with Penn State.</p>
  </div>

{chr(10).join(parts)}

{COURSE_CTA}"""
    return M.page(head, "page-major page-course", main)


def list_page(slug: str, title: str, h1: str, lede: str, desc: str, crumbs: list[tuple[str, str]],
              codes: list[str], published: set[str], extra: str = "") -> str:
    url = f"https://gradgps.com/courses/{slug}" if slug else "https://gradgps.com/courses/"
    head = M.meta(title, desc, url, [("Home", "https://gradgps.com/"), ("Courses", "https://gradgps.com/courses/")] + crumbs)
    items = "".join(
        f'<li><span>{link_titled(c, published)}</span> <span class="m-meta">{esc(credits_label(c))}</span></li>'
        for c in codes
    )
    kicker = '<a href="/courses/">Courses</a> &rsaquo; ' + esc(crumbs[-1][0]) if crumbs else ""
    main = f"""  <div class="wrap page-head">
    <p class="kicker">{kicker}</p>
    <h1>{h1}</h1>
    <p class="lede">{lede}</p>
  </div>

  <div class="wrap prose">
    <ul class="major-list course-list">{items}</ul>
  </div>
{extra}
{M.CTA}"""
    return M.page(head, "page-majors", main)


def subject_majors(codes: list[str], where: dict[str, list[dict]]) -> list[tuple[str, str, int]]:
    """(plan slug, plan name, how many of `codes` the plan names), most first."""
    n: dict[str, int] = defaultdict(int)
    names: dict[str, str] = {}
    for c in codes:
        for p in where.get(c, []):
            n[p["slug"]] += 1
            names[p["slug"]] = p["name"]
    return [(s, names[s], k) for s, k in sorted(n.items(), key=lambda kv: (-kv[1], names[kv[0]]))]


def subject_majors_section(d: str, ranked: list[tuple[str, str, int]]) -> str:
    if not ranked:
        return ""
    items = "".join(
        f'<li><a href="/majors/{s}">{esc(name)}</a> <span class="m-meta">{k} {esc(d)} course{"" if k == 1 else "s"}</span></li>'
        for s, name, k in ranked[:10]
    )
    return f"""
  <div class="wrap prose">
    <h2>Which majors take the most {esc(d)} courses?</h2>
    <p>Counted from each University Park suggested academic plan. Open a major to see the semester each course falls in.</p>
    <ul class="major-list">{items}</ul>
  </div>
"""


def attrs_of(key: str) -> set[str]:
    """Every gen-ed / cultures attribute the bulletin gives a course, across its suffixed forms."""
    return {a for c, r in GEN_ED_RAW.items() if M.canon(c) == key for a in r.get("attrs", [])}


def gen_ed_faq(cat: str, name: str, n: int, n_sub: int, also: list[tuple[str, int]],
               top: list[tuple[str, int]]) -> list[tuple[str, str]]:
    """(question, plain-text answer) pairs, rendered visibly and as FAQPage JSON-LD, word for word."""
    faq = [(f"What does {cat} mean at Penn State?",
            f"{cat} is the course attribute for the {name} category of Penn State General Education. "
            f"A course marked {cat} in the bulletin counts toward that category. "
            f"{n} courses in {n_sub} subjects carry it.")]
    if top:
        names = [f"{c} ({M.title_of(c)})" if M.title_of(c) else c for c, _ in top[:3]]
        faq.append((f"Which {cat} courses do Penn State majors take most?",
                    f"Counted across University Park suggested academic plans, the {name} ({cat}) courses "
                    f"named by the most plans are {', '.join(names[:-1])} and {names[-1]}." if len(names) > 1 else
                    f"Counted across University Park suggested academic plans, the {name} ({cat}) course "
                    f"named by the most plans is {names[0]}."))
    if also:
        parts = [f"{k} carry {M.GEN_ED[a]} ({a})" for a, k in also]
        faq.append((f"Do any {cat} courses also carry another attribute?",
                    "Yes. Of the " + str(n) + f" {cat} courses, " + (", ".join(parts[:-1]) + " and " + parts[-1]
                    if len(parts) > 1 else parts[0]) + ". How a course counts in your degree is set by your "
                    "program, so check your degree audit and confirm with your adviser."))
    faq.append((f"Where does Penn State publish the list of {cat} courses?",
                f"In the Penn State Undergraduate Bulletin. This page is built from the bulletin's course "
                f"attributes. Course offerings change, so check the bulletin and LionPATH before you enroll."))
    return faq


def gen_ed_page(cat: str, s: str, codes: list[str], published: set[str], where: dict[str, list[dict]]) -> str:
    name = M.GEN_ED[cat]
    slug = f"gen-ed-{s}"
    url = f"https://gradgps.com/courses/{slug}"
    n = len(codes)
    by_dept: dict[str, list[str]] = defaultdict(list)
    for c in codes:
        by_dept[dept_of(c)].append(c)
    n_sub = len(by_dept)
    big = sorted(by_dept.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:5]
    other = Counter(a for c in codes for a in attrs_of(c) if a != cat and a in GEN_ED_SLUG)
    also = [(a, other[a]) for a in ("US", "IL") if a != cat and other[a]]
    plans = {c: len({p["slug"] for p in where.get(c, [])}) for c in codes}
    top = sorted(((c, k) for c, k in plans.items() if k), key=lambda ck: (-ck[1], dept_of(ck[0]), course_num(ck[0])))[:10]
    lv = Counter(min(course_num(c)[0] // 100, 3) for c in codes)
    cr = Counter(credits_label(c) for c in codes).most_common(1)

    title = f"Penn State {cat} Courses: All {n} {name} Gen Eds | GradGPS"
    if len(title) > 65:
        title = f"Penn State {cat} Courses: All {n} {name} Gen Eds"
    desc = (f"Every Penn State course with the {name} ({cat}) gen ed attribute: {n} courses by subject, "
            f"the ones major plans name most" + (", and which also carry " + " or ".join(a for a, _ in also) if also else "") + ".")
    faq = gen_ed_faq(cat, name, n, n_sub, also, top)
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage",
              "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                             for q, a in faq]}
    head = M.meta(title, desc, url, [("Home", "https://gradgps.com/"), ("Courses", "https://gradgps.com/courses/"),
                                     (f"{name} ({cat})", url)]) + f"""
<script type="application/ld+json">
{M.json.dumps(faq_ld, indent=2, ensure_ascii=False)}
</script>"""

    facts = [f"<li><strong>{n}</strong> courses in <strong>{n_sub}</strong> subjects</li>",
             "<li>By course number: " + " &middot; ".join(f"<strong>{lv[k]}</strong> {lab}" for k, lab in
                ((0, "under 100"), (1, "in the 100s"), (2, "in the 200s"), (3, "at 300 or higher")) if lv[k]) + "</li>"]
    if cr:
        facts.append(f"<li>Most common size: <strong>{esc(cr[0][0])}</strong> ({cr[0][1]} courses)</li>")
    facts.append("<li>Largest subjects: " + ", ".join(
        f'<a href="#{M.slugify(d)}">{esc(d)}</a> ({len(v)})' for d, v in big) + "</li>")
    for a, k in also:
        facts.append(f'<li><strong>{k}</strong> also carry <a href="/courses/gen-ed-{GEN_ED_SLUG[a]}">{esc(M.GEN_ED[a])} ({a})</a></li>')

    top_html = ""
    if top:
        items = "".join(
            f'<li><span>{link_titled(c, published)}</span> <span class="m-meta">{k} plan{"" if k == 1 else "s"}</span></li>'
            for c, k in top)
        top_html = f"""
  <div class="wrap prose">
    <h2>Which {esc(cat)} courses do major plans name most?</h2>
    <p>Counted across every University Park suggested academic plan page: how many plans name each course. Open a course to see which majors take it and in which semester.</p>
    <ul class="major-list course-list">{items}</ul>
  </div>
"""
    jump = " &middot; ".join(f'<a href="#{M.slugify(d)}">{esc(d)}</a>' for d in sorted(by_dept))
    groups = "".join(
        f'\n    <h3 id="{M.slugify(d)}">{esc(d)} <span class="m-meta">{len(v)}</span></h3>\n    <ul class="major-list course-list">'
        + "".join(f'<li><span>{link_titled(c, published)}</span> <span class="m-meta">{esc(credits_label(c))}</span></li>' for c in v)
        + "</ul>"
        for d, v in sorted(by_dept.items()))
    faq_html = "".join(f"""
    <div class="faq-item">
      <h3>{esc(q)}</h3>
      <p>{esc(a)}</p>
    </div>""" for q, a in faq)
    main = f"""  <div class="wrap page-head">
    <p class="kicker"><a href="/courses/">Courses</a> &rsaquo; {esc(name)} ({esc(cat)})</p>
    <h1>Penn State {esc(name)} ({esc(cat)}) courses</h1>
    <p class="lede">{esc(cat)} is Penn State&rsquo;s General Education attribute for {esc(name)}. {n} courses in {n_sub} subjects carry it in the Penn State bulletin; all of them are listed below by subject, with credits.</p>
  </div>

  <div class="wrap prose">
    <h2>{esc(name)} ({esc(cat)}) at a glance</h2>
    <ul>{"".join(facts)}</ul>
    <p>This list is a guide. Your program decides how gen eds count toward your degree, so check your degree audit and confirm with your academic adviser.</p>
  </div>
{top_html}
  <div class="wrap prose">
    <h2>Every {esc(name)} ({esc(cat)}) course, by subject</h2>
    <p>Jump to a subject: {jump}</p>{groups}
  </div>

  <div class="wrap prose faq-list">
    <h2>{esc(name)} ({esc(cat)}) questions</h2>{faq_html}
    <p class="source">Course attributes come from the <a href="https://bulletins.psu.edu/undergraduate/">Penn State Undergraduate Bulletin</a>. GradGPS is an independent student project and isn&rsquo;t affiliated with Penn State.</p>
  </div>

{COURSE_CTA}"""
    return M.page(head, "page-majors", main)


# Plan codes the bulletin's course list has under another number: the title comes from there.
RENUMBERED = {"LA 283": "LA 83"}


def required_counts() -> tuple[Counter, dict[str, float]]:
    """(course -> plan pages that require it by name, course -> credits the plan gives it).
    Counts every code a plan names, including the few with no course page (LA 283)."""
    req: Counter = Counter()
    plan_cr: dict[str, float] = {}
    for _, _, tpl in plan_pages():
        named = {M.canon(s["code"]) or s["code"]: s.get("credits")
                 for sem in tpl["semesters"] for s in sem["slots"] if s["type"] == "course"}
        req.update(named.keys())
        for c, cr in named.items():
            plan_cr.setdefault(c, cr)
    return req, plan_cr


def index_page(depts: dict[str, list[str]]) -> str:
    url = "https://gradgps.com/courses/"
    n = sum(len(v) for v in depts.values())
    title = "Penn State Course List by Subject, With Prerequisites | GradGPS"
    n_sub = len(depts)
    desc = (f"{n:,} Penn State courses in {n_sub} subjects, each with credits, listed prerequisites and the "
            "majors whose suggested plans include it, plus gen ed lists.")
    # The hub answers "penn state course list" first: what this list is (and isn't), the
    # courses the most plans name, then the browse lists. Every number is computed.
    published = {c for v in depts.values() for c in v}
    # Count only plans that require the course by name: a "pick one of" slot (first-year writing,
    # speech) would otherwise rank every alternative, honors sections included.
    req, plan_cr = required_counts()
    top = sorted(req, key=lambda c: (-req[c], dept_of(c), course_num(c)))[:12]

    def top_title(c: str) -> str:
        return M.title_of(c) or M.title_of(RENUMBERED.get(c, c)) or ""

    def top_credits(c: str) -> str:
        if c in M.COURSES:
            return credits_label(c)
        cr = plan_cr.get(c)
        return f"{M.fmt_cr(cr)} credit{'' if cr == 1 else 's'}" if cr else ""

    def top_cell(c: str) -> str:
        if c in published:
            return link_titled(c, published)
        return f'<span class="c-code">{esc(c)}</span> <span class="c-title">{esc(top_title(c))}</span>'

    named = [f"{c} ({top_title(c)})" if top_title(c) else c for c in top[:3]]
    faq = [
        ("Is this the complete Penn State course catalog?",
         f"No. It lists the {n:,} courses that University Park suggested academic plans or Entrance to Major "
         "requirements name, in " + str(n_sub) + " subjects. The Penn State Undergraduate Bulletin publishes every "
         "course with its full description; each course page here links to its bulletin entry."),
    ]
    if len(named) == 3:
        faq.append(("Which Penn State courses do the most majors require?",
                    "Counted across University Park suggested academic plans, the courses the most plans require "
                    f"by name are {named[0]}, {named[1]} and {named[2]}. Choices such as first-year writing and "
                    f"speech, where a plan lets you pick one of several courses, aren't counted. The table on this "
                    f"page lists the top {len(top)}."))
    faq.append(("Where do the prerequisites on these pages come from?",
                "From the prerequisites the Penn State Undergraduate Bulletin lists for each course. Rules that can "
                "also be met by placement, permission or class standing are left out, so check the bulletin for "
                "the full rule and confirm your plan with your academic adviser."))
    faq_ld = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                       for q, a in faq],
    }
    head = M.meta(title, desc, url, [("Home", "https://gradgps.com/"), ("Courses", url)]) + f"""
<script type="application/ld+json">
{json.dumps(faq_ld, indent=2, ensure_ascii=False)}
</script>"""
    faq_html = "".join(f"""
    <div class="faq-item">
      <h2>{esc(q)}</h2>
      <p>{esc(a)}</p>
    </div>""" for q, a in faq)
    gen = "".join(f'<li><a href="/courses/gen-ed-{s}">{esc(M.GEN_ED[c])} ({c})</a></li>' for c, s in GEN_ED_SLUG.items())
    dl = "".join(
        f'<li><a href="/courses/{M.slugify(d)}">{esc(d)}</a> <span class="m-meta">{len(v)} course{"" if len(v) == 1 else "s"}</span></li>'
        for d, v in sorted(depts.items())
    )
    rows = "".join(
        f'<tr><td>{top_cell(c)}</td><td class="cr">{esc(top_credits(c))}</td>'
        f'<td class="cr">{req[c]}</td></tr>' for c in top
    )
    top_html = f"""
  <section class="block major-block">
    <div class="wrap">
      <h2>Which courses do the most majors require?</h2>
      <p class="section-lede">The {len(top)} courses the most University Park suggested academic plans require by name, counting each major and option plan once. Slots where you pick one of several courses aren&rsquo;t counted.</p>
      <div class="sem course-sem"><table><thead><tr><th scope="col">Course</th><th scope="col" class="cr">Credits</th><th scope="col" class="cr">Plans</th></tr></thead>
      <tbody>{rows}</tbody></table></div>
    </div>
  </section>
""" if top else ""
    main = f"""  <div class="wrap page-head">
    <h1>Penn State course list by subject</h1>
    <p class="lede">
      {n:,} Penn State courses in {n_sub} subjects: every course a University Park suggested academic plan or
      Entrance to Major requirement names. Open one to see its credits, listed prerequisites, which majors take it
      and in which semester, and what it unlocks.
    </p>
    <p class="source">Looking for a major&rsquo;s semester-by-semester plan? See <a href="/majors/">suggested academic plans for every major</a>.
    For every Penn State course and its description, search the <a href="https://bulletins.psu.edu/undergraduate/">Penn State Undergraduate Bulletin</a>.
    GradGPS is an independent student project and isn&rsquo;t affiliated with Penn State.</p>
  </div>
{top_html}
  <div class="wrap prose">
    <h2 id="gen-ed">General Education courses by category</h2>
    <ul class="major-list">{gen}</ul>
    <h2 id="subjects">Courses by subject</h2>
    <ul class="major-list">{dl}</ul>
  </div>

  <div class="wrap faq-list">{faq_html}
  </div>

{HUB_CTA}"""
    return M.page(head, "page-majors", main)


def main() -> int:
    published = M.course_page_codes()
    where = placements(published)
    gate_map = gates(published)
    unlock = leads_to(published)

    pages: dict[str, str] = {}
    depts: dict[str, list[str]] = defaultdict(list)
    for code in sorted(published, key=lambda c: (dept_of(c), course_num(c))):
        pages[M.course_slug(code)] = course_page(code, published, where.get(code, []), gate_map.get(code, []),
                                                 unlock.get(code, set()))
        depts[dept_of(code)].append(code)

    for d, codes in depts.items():
        slug = M.slugify(d)
        if slug in pages:
            raise SystemExit(f"department slug collides with a course page: {slug}")
        ranked = subject_majors(codes, where)
        n = len(codes)
        lede = (f"{n} {esc(d)} course{'' if n == 1 else 's'} appear{'s' if n == 1 else ''} in University Park "
                f"suggested academic plans or Entrance to Major requirements.")
        if ranked:
            top = []
            for _, name, _ in ranked:
                base = M.short_name(name.rsplit(", ", 1)[0] if name.endswith(" Option") else name)
                if esc(base) not in top:
                    top.append(esc(base))
                if len(top) == 3:
                    break
            lede += (" The major that names the most is " + top[0] + "." if len(top) == 1 else
                     " The majors whose plans name the most are " + ", ".join(top[:-1]) + " and " + top[-1] + ".")
        lede += " Open a course to see which majors take it and when."
        pages[slug] = list_page(
            slug, f"{d} Courses at Penn State: Majors, Prerequisites | GradGPS",
            f"{esc(d)} courses at Penn State", lede,
            f"{len(codes)} Penn State {d} courses with credits, the majors whose suggested plans include each, and prerequisites.",
            [(d, f"https://gradgps.com/courses/{slug}")], codes, published,
            extra=subject_majors_section(d, ranked),
        )

    for cat, s in GEN_ED_SLUG.items():
        codes = sorted({k for k in (M.canon(c) for c, r in GEN_ED_RAW.items() if cat in r.get("attrs", [])) if k},
                       key=lambda c: (dept_of(c), course_num(c)))
        pages[f"gen-ed-{s}"] = gen_ed_page(cat, s, codes, published, where)

    for slug, text in pages.items():
        M.write(OUT / f"{slug}.html", text)
    M.write(OUT / "index.html", index_page(depts))
    for old in OUT.glob("*.html"):
        if old.stem != "index" and old.stem not in pages:
            old.unlink()
            print(f"removed {old.relative_to(M.ROOT)}")

    M.update_sitemap(["https://gradgps.com/courses/"] + [f"https://gradgps.com/courses/{s}" for s in sorted(pages)],
                     marker="courses")
    print(f"wrote {len(published)} course pages, {len(depts)} subject pages, {len(GEN_ED_SLUG)} gen-ed pages + index")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
