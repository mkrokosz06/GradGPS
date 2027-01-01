#!/usr/bin/env python3
"""Generate the per-major SEO pages under website/majors/.

Usage:  python tools/site/majors.py

Each page combines, for one University Park major, the Suggested Academic Plan
(backend/sap_templates/) with its Entrance to Major gate
(backend/entrance_data/entrance_requirements.json) and real course titles
(backend/scripts/bulletin_courses.json). Gate courses are flagged inside the plan,
which is the part the bulletin itself doesn't show on one page.

Also writes website/majors/index.html and the majors block of sitemap.xml, then
runs build.py's chrome inlining over the new pages. Output is committed.

Only facts the data states unambiguously are published: a GPA floor appears only
when the bulletin names exactly one figure, and any gate condition we don't model
sends the reader to the official section instead of being paraphrased.
"""

from __future__ import annotations

import html
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import build

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "website"
OUT = SITE / "majors"
BACKEND = ROOT / "backend"

# Every University Park SAP template is published (the 5-major pilot got indexed and
# drew ~1.4K impressions in two months). A program with option templates gets one page
# per option plus an overview page; its base template is not shown, because for many
# programs it is just whichever option's grid was scraped first.
TEMPLATES = BACKEND / "sap_templates"

TERMS = {"FA": "Fall", "SP": "Spring", "SU": "Summer"}
YEARS = {1: "First year", 2: "Second year", 3: "Third year", 4: "Fourth year", 5: "Fifth year"}
GEN_ED = {
    "GA": "Arts", "GH": "Humanities", "GN": "Natural Sciences",
    "GS": "Social and Behavioral Sciences", "GHW": "Health and Wellness",
    "GQ": "Quantification", "US": "United States Cultures", "IL": "International Cultures",
}

esc = html.escape
OR = ' <span class="or">or</span> '


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


COURSES = load(BACKEND / "scripts" / "bulletin_courses.json")
ENTRANCE = load(BACKEND / "entrance_data" / "entrance_requirements.json")["programs"]


def title_of(code: str) -> str:
    for c in (code, re.sub(r"[WHMXY]$", "", code), code + "A"):
        if c in COURSES:
            return COURSES[c]["title"]
    return ""


def canon(code: str) -> str | None:
    """The bulletin's key for a plan code ('ETI 300W' stays, 'MATH 140H' -> 'MATH 140'
    only when the suffixed form isn't its own course), or None if it isn't listed."""
    for c in (code, re.sub(r"[WHMXY]$", "", code)):
        if c in COURSES:
            return c
    return None


def course_slug(code: str) -> str:
    """'CMPSC 131' -> 'cmpsc-131', 'A-I 100' -> 'a-i-100'."""
    return slugify(code)


def course_page_codes() -> set[str]:
    """Courses that get a page under /courses/: every bulletin course a University Park
    suggested plan or Entrance to Major gate names. tools/site/courses.py writes them;
    the major pages link to them."""
    codes = set()
    for f in TEMPLATES.glob("*.json"):
        for sem in load(f)["semesters"]:
            for slot in sem["slots"]:
                for c in ([slot["code"]] if slot["type"] == "course" else slot.get("codes") or []):
                    codes.add(c)
    for spec in ENTRANCE.values():
        codes |= gate_codes(spec)
    return {k for k in (canon(c) for c in codes) if k}


def fmt_cr(x: float) -> str:
    return f"{x:g}"


def slugify(name: str) -> str:
    name = re.sub(r"['’.]", "", name.lower())  # women's -> womens, B.A. -> ba
    return re.sub(r"[^a-z0-9]+", "-", name).strip("-")


_DEGREE_TAIL = re.compile(r",\s*(B\.[A-Za-z.]+)\s*(?:\((.*)\))?\s*$")


def short_name(program: str) -> str:
    """'Accounting, B.S. (Business)' -> 'Accounting'; keeps commas inside the name
    ("Women's, Gender, and Sexuality Studies")."""
    return _DEGREE_TAIL.sub("", program).strip()


def college_of(program: str) -> str:
    m = _DEGREE_TAIL.search(program)
    return (m.group(2) or "") if m else ""


def years_label(tpl: dict) -> str:
    n = max(s["year"] for s in tpl["semesters"])
    return f"{n}-year"


GATE_TAG = ' <span class="gate-tag">Entrance</span>'


_LINKED: set[str] | None = None


def course_html(code: str) -> str:
    global _LINKED
    if _LINKED is None:
        _LINKED = course_page_codes()
    t = title_of(code)
    title = f' <span class="c-title">{esc(t)}</span>' if t else ""
    key = canon(code)
    if key in _LINKED:
        return f'<a class="c-code" href="/courses/{course_slug(key)}">{esc(code)}</a>{title}'
    return f'<span class="c-code">{esc(code)}</span>{title}'


def slot_html(slot: dict, gate: set[str]) -> str:
    kind = slot["type"]
    # One tag per slot: "ENGL 15 or ENGL 30H or ..." is one entrance requirement.
    if kind == "course":
        return course_html(slot["code"]) + (GATE_TAG if slot["code"] in gate else "")
    if kind == "choose_one":
        tag = GATE_TAG if gate.intersection(slot["codes"]) else ""
        return OR.join(course_html(c) for c in slot["codes"]) + tag
    if kind == "gen_ed":
        cat = slot.get("category")
        label = f"General Education &mdash; {esc(GEN_ED.get(cat, cat))} ({esc(cat)})" if cat else "General Education"
        return f'<span class="c-generic">{label}</span>'
    return f'<span class="c-generic">{esc(slot.get("label") or "Elective")}</span>'


def gate_codes(spec: dict | None) -> set[str]:
    if not spec:
        return set()
    return {code for group in spec["groups"] for branch in group for code in branch}


def entrance_html(spec: dict | None, source: str) -> str:
    if not spec or not spec["groups"]:
        return (
            "<p>The bulletin doesn&rsquo;t list specific entrance courses for this major. "
            f'Check the <a href="{esc(source)}#howtogetintextcontainer">official page</a> for any other conditions.</p>'
        )
    items = []
    for group in spec["groups"]:
        branches = []
        for branch in group:
            parts = [esc(c) + (f' <span class="c-title">{esc(title_of(c))}</span>' if title_of(c) else "") for c in branch]
            branches.append(" <em>and</em> ".join(parts) if len(branch) == 1 else "(" + " <em>and</em> ".join(parts) + ")")
        lead = "" if len(group) == 1 else '<span class="one-of">One of:</span> '
        items.append(f"<li>{lead}{OR.join(branches)}</li>")

    facts = []
    if spec.get("min_grade"):
        facts.append(f"Each course needs a grade of <strong>{esc(spec['min_grade'])} or better</strong>.")
    if spec.get("gpa_min") and len(spec.get("gpa_candidates") or []) <= 1:
        facts.append(f"Minimum cumulative GPA: <strong>{spec['gpa_min']:.2f}</strong>.")
    elif spec.get("gpa_candidates"):
        facts.append("The bulletin gives more than one GPA figure depending on your situation, so check the official section for the one that applies to you.")
    if spec.get("has_unmodelled"):
        facts.append("There are other conditions too, such as credit windows, application deadlines or space limits, that aren&rsquo;t summarised here.")

    return (
        f'<ul class="gate-list">{"".join(items)}</ul>'
        + "".join(f"<p>{f}</p>" for f in facts)
        + f'<p><a href="{esc(source)}#howtogetintextcontainer">Read the full entrance section on the Penn State bulletin</a>.</p>'
    )


def plan_html(tpl: dict, gate: set[str]) -> str:
    out = []
    for sem in tpl["semesters"]:
        rows = "".join(
            f'<tr><td>{slot_html(s, gate)}</td><td class="cr">{fmt_cr(s["credits"])}</td></tr>'
            for s in sem["slots"]
        )
        total = sum(s["credits"] for s in sem["slots"])
        year = YEARS.get(sem["year"], "Year %d" % sem["year"])
        head = f'{year} &middot; {TERMS.get(sem["term_season"], sem["term_season"])}'
        out.append(
            f'<section class="sem"><h3>{head} <span class="sem-cr">{fmt_cr(total)} credit{"" if total == 1 else "s"}</span></h3>'
            f'<table><thead><tr><th scope="col">Course</th><th scope="col" class="cr">Credits</th></tr></thead>'
            f"<tbody>{rows}</tbody></table></section>"
        )
    return f'<div class="plan-grid">{"".join(out)}</div>'


def page(head: str, body_class: str, main: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<!--#include head-common-->
<!--#endinclude head-common-->
{head}
</head>
<body class="{body_class}">
<!--#include header-->
<!--#endinclude header-->

<main id="main">
{main}
</main>

<!--#include footer-->
<!--#endinclude footer-->
</body>
</html>
"""


def meta(title: str, desc: str, url: str, crumbs: list[tuple[str, str]]) -> str:
    ld = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": n, "item": u} for i, (n, u) in enumerate(crumbs)
        ],
    }
    return f"""<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}" />
<link rel="canonical" href="{url}" />
<meta property="og:title" content="{esc(title)}" />
<meta property="og:description" content="{esc(desc)}" />
<meta property="og:url" content="{url}" />
<meta property="og:image" content="https://gradgps.com/og.png" />
<meta property="og:image:type" content="image/png" />
<meta property="og:image:width" content="1200" />
<meta property="og:image:height" content="630" />
<meta property="og:image:alt" content="GradGPS — You are here. Graduation is that way." />
<script type="application/ld+json">
{json.dumps(ld, indent=2, ensure_ascii=False)}
</script>"""


CTA = """  <section class="cta">
    <div class="wrap">
      <img class="pin" src="/logo.png" width="68" height="68" alt="" aria-hidden="true" />
      <h2>Already partway through?</h2>
      <p>This plan assumes you start from zero. GradGPS reads your LionPATH transcript, checks off what you&rsquo;ve done, and reflows the rest of this plan around you, including AP, transfer credit and switched majors.</p>
      <a class="btn btn-navy" href="/download">Get the app</a>
      <p class="hero-note">Free &middot; iPhone &middot; not affiliated with Penn State</p>
    </div>
  </section>"""


def entrance_section(spec: dict | None, source: str) -> str:
    return f"""  <section class="block major-block">
    <div class="wrap">
      <h2>Entrance to Major</h2>
      <p class="section-lede">The courses you need before you can formally enter the major.</p>
      <div class="prose major-prose">{entrance_html(spec, source)}</div>
    </div>
  </section>"""


def entrance_summary(spec: dict | None) -> str:
    """'5 courses, C or better, 2.60 GPA' — only facts the spec states unambiguously."""
    if not spec:
        return ""
    bits = []
    if spec["groups"]:
        n = len(spec["groups"])
        bits.append(f"{n} course{'' if n == 1 else 's'}")
        if spec.get("min_grade"):
            bits.append(f"{spec['min_grade']} or better")
    if spec.get("gpa_min") and len(spec.get("gpa_candidates") or []) <= 1:
        bits.append(f"{spec['gpa_min']:.2f} GPA")
    return ", ".join(bits)


def snippet(tpl: dict, spec: dict | None, subject: str) -> str:
    """The meta description: concrete enough to answer the search in the snippet itself
    (first courses, credit total, entrance bar), because the generic one drew <1% CTR."""
    named = [s["code"] for sem in tpl["semesters"] for s in sem["slots"] if s["type"] == "course"]
    depts = Counter(c.rsplit(" ", 1)[0] for c in named)
    first = [s["code"] for s in tpl["semesters"][0]["slots"]
             if s["type"] == "course" and not s["code"].startswith(("PSU ", "LA 83", "LA 283"))]
    # The major's own subject first (ECON 102 before ENGL 15 for Economics).
    first = sorted(first, key=lambda c: -depts[c.rsplit(" ", 1)[0]])[:2]
    start = f" starting with {' and '.join(first)}" if first else ""
    ent = entrance_summary(spec)
    tail = f" Entrance to Major: {ent}." if ent else " Plus the Entrance to Major requirements."
    return (f"{subject} at Penn State, semester by semester: "
            f"{fmt_cr(tpl['total_credits'])} credits{start}.{tail}")


_PUBLISHED: set[str] | None = None


def subject_lists_section(tpl: dict) -> str:
    """Links to the /courses/<subject> lists for the subjects this plan names most,
    counted from the plan itself (distinct courses with a page)."""
    global _PUBLISHED
    if _PUBLISHED is None:
        _PUBLISHED = course_page_codes()
    seen: set[str] = set()
    for sem in tpl["semesters"]:
        for slot in sem["slots"]:
            if slot["type"] not in ("course", "choose_one"):
                continue
            for c in ([slot["code"]] if slot["type"] == "course" else slot.get("codes") or []):
                k = canon(c)
                if k and k in _PUBLISHED:
                    seen.add(k)
    counts: dict[str, int] = {}
    for k in seen:
        d = k.rsplit(" ", 1)[0]
        counts[d] = counts.get(d, 0) + 1
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:6]
    if not top:
        return ""
    items = "".join(
        f'<li><a href="/courses/{slugify(d)}">{esc(d)} courses at Penn State</a> '
        f'<span class="m-meta">{n} named in this plan</span></li>'
        for d, n in top
    )
    return f"""  <section class="block">
    <div class="wrap prose">
      <h2>Which subjects does this plan use most?</h2>
      <p>The plan draws most on these subjects. Each list shows every course in that subject that a University Park plan names, with credits and the majors that take it.</p>
      <ul class="major-list">{items}</ul>
    </div>
  </section>
"""


# Kinds of credit in a suggested plan, in the order the "at a glance" bar shows them.
REQ_KINDS = [
    ("named", "Courses named in the plan"),
    ("pick", "Pick one from a short list"),
    ("lists", "Chosen from the major&rsquo;s own lists"),
    ("ba", "World language"),
    ("gened", "General education"),
    ("elective", "Electives"),
]
LIST_POOLS = {"major_selection", "supporting", "major_elective", "dept_level", "application_focus", "business_breadth"}


def req_kind(slot: dict) -> str:
    kind = slot["type"]
    if kind == "course":
        return "named"
    if kind == "choose_one":
        return "pick"
    if kind == "gen_ed":
        return "gened"
    if kind == "pool":
        return "lists" if slot.get("ref") in LIST_POOLS else "ba"
    return "elective"


def requirements_section(tpl: dict, spec: dict | None, subject: str) -> str:
    """"<Major> major requirements at a glance": the plan's credits by kind, as a sentence,
    a stacked bar and a short list. Counted from the suggested plan only, nothing added."""
    credits = {k: 0.0 for k, _ in REQ_KINDS}
    slots = {k: 0 for k, _ in REQ_KINDS}
    gen_cats: Counter = Counter()
    doubles = 0.0
    labels: Counter = Counter()
    has_ba = False
    pick_eg: list[str] = []
    for sem in tpl["semesters"]:
        for slot in sem["slots"]:
            k = req_kind(slot)
            credits[k] += slot["credits"]
            slots[k] += 1
            if k == "gened":
                gen_cats[slot.get("category") or ""] += slot["credits"]
            elif slot.get("gen_ed") and k in ("named", "pick"):
                doubles += slot["credits"]
            if k == "ba" and slot.get("ref") == "ba_requirement":
                has_ba = True
            if k == "pick" and not pick_eg and 2 <= len(slot.get("codes") or []) <= 3:
                pick_eg = slot["codes"]
            if k == "lists":
                labels[re.sub(r"\s*\(.*?\)\s*$", "", slot.get("label") or "")] += 1
    total = sum(credits.values())
    if not total:
        return ""
    ba_label = "World language and B.A. requirements" if has_ba else "World language"
    kinds = [(k, ba_label if k == "ba" else label) for k, label in REQ_KINDS]
    words = {
        "named": "{c} credits of named courses",
        "pick": "{c} of pick-one choices",
        "lists": "{c} from the major&rsquo;s own lists",
        "ba": "{c} of " + ba_label.replace("W", "w", 1),
        "gened": "{c} of gen eds",
        "elective": "{c} of electives",
    }
    parts = [words[k].format(c=fmt_cr(credits[k])) for k, _ in REQ_KINDS if credits[k]]
    said = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    ent = entrance_summary(spec)
    if ent[:1].isdigit() and not spec["groups"]:
        ent = "a " + ent  # "a 2.00 GPA"
    ent_s = f" To enter the major you need {ent}." if ent else ""
    answer = (f"Penn State&rsquo;s suggested plan for the {esc(subject)} comes to {fmt_cr(tpl['total_credits'])} credits: "
              f"{said}.{ent_s}")

    segs, keys = [], []
    for k, label in kinds:
        if not credits[k]:
            continue
        pct = 100 * credits[k] / total
        segs.append(f'<span class="req-seg req-{k}" style="width:{pct:.1f}%"></span>')
        keys.append(f'<li><span class="req-key req-{k}"></span>{label} <span class="m-meta">{fmt_cr(credits[k])} cr</span></li>')
    aria = "; ".join(f"{re.sub('&rsquo;', chr(39), label)}: {fmt_cr(credits[k])} credits" for k, label in kinds if credits[k])

    items = []
    if slots["named"]:
        n = slots["named"]
        items.append(f"<li><strong>{n} named course{'' if n == 1 else 's'}</strong> ({fmt_cr(credits['named'])} credits), each listed by code in the plan below.</li>")
    if slots["pick"]:
        n = slots["pick"]
        items.append(f"<li><strong>{n} pick-one choice{'' if n == 1 else 's'}</strong> ({fmt_cr(credits['pick'])} credits)"
                     + (f", such as {' or '.join(esc(c) for c in pick_eg)}" if pick_eg else "") + ".</li>")
    if labels:
        top = ", ".join(f"{esc(l)}{f' &times; {c}' if c > 1 else ''}" for l, c in labels.most_common(3) if l)
        if top:
            items.append(f"<li><strong>Courses you choose</strong>: {top}. Your adviser and the bulletin list what counts.</li>")
    if credits["gened"]:
        cats = ", ".join(
            (f"{esc(GEN_ED[c])} ({esc(c)}) {fmt_cr(v)}" if c in GEN_ED else f"{esc(c)} {fmt_cr(v)}" if c else f"any category {fmt_cr(v)}")
            for c, v in sorted(gen_cats.items(), key=lambda kv: (kv[0] == "", -kv[1], kv[0]))
        )
        items.append(f"<li><strong>General education slots</strong>: {cats} credits.</li>")
    if doubles:
        items.append(f"<li><strong>{fmt_cr(doubles)} credits</strong> of the named and pick-one courses also count toward general education.</li>")

    return f"""  <section class="block major-block">
    <div class="wrap">
      <h2>{esc(subject)} major requirements at a glance</h2>
      <p class="section-lede">{answer}</p>
      <div class="req-bar" role="img" aria-label="Credits in the suggested plan by kind: {esc(aria)}">{"".join(segs)}</div>
      <ul class="req-keys">{"".join(keys)}</ul>
      <div class="prose major-prose"><ul>{"".join(items)}</ul>
      <p>These counts come from the suggested plan itself. The bulletin&rsquo;s degree requirements decide what finally counts, so check your degree audit and confirm with your academic adviser.</p></div>
    </div>
  </section>"""


# Title test, started Dec 30 2026: these 30 plan pages add "(4-Year)" (or 5-Year) to the title.
# "Suggested Academic Plan" stays first because it is what students search. The other plan pages are
# the comparison, so change nothing else about these titles until the test is judged.
TITLE_TEST = frozenset("""
    actuarial-science aerospace-engineering animal-science architectural-engineering architecture
    art-bfa chemistry civil-engineering computer-science digital-arts-and-media-design
    earth-sciences economics-ba electrical-engineering energy-engineering engineering english
    film-production finance food-science management marketing mathematics-ba musical-arts
    physics-computation political-science-ba political-science-bs premedicine psychology-bs
    theatre-ba theatre-bfa
""".split())


def major_page(tpl: dict, slug: str, parent: tuple[str, str] | None = None) -> str:
    """One plan page. `parent` = (overview slug, option name) for an option's plan."""
    program = tpl["program_name"]
    name = short_name(program)
    deg = tpl["degree"]
    spec = ENTRANCE.get(program)
    gate = gate_codes(spec)
    source = spec["source_url"] if spec else tpl["source"]
    url = f"https://gradgps.com/majors/{slug}"
    total = fmt_cr(tpl["total_credits"])
    n_sem = len(tpl["semesters"])
    yrs = years_label(tpl)

    if parent:
        parent_slug, option = parent
        subject = f"{name} {deg}, {option} Option"
        title = f"{name} ({option} Option) Suggested Academic Plan | Penn State"
        h1 = f"{esc(name)}, {esc(option)} Option: suggested academic plan"
        crumbs = [(name, f"https://gradgps.com/majors/{parent_slug}"), (option, url)]
        kicker = f'<a href="/majors/">Majors</a> &rsaquo; <a href="/majors/{parent_slug}">{esc(program)}</a> &rsaquo; {esc(option)} Option'
    else:
        subject = f"{name} {deg}"
        title = f"{name} Suggested Academic Plan | Penn State {deg}"
        college = college_of(program)
        if college and slug != re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") and slug.endswith(
                re.sub(r"[^a-z0-9]+", "-", college.lower()).strip("-")):
            # Same major offered by several colleges (Data Sciences): titles must differ.
            title = f"{name} ({college}) Suggested Academic Plan | Penn State {deg}"
        h1 = f"{esc(name)} at Penn State: suggested academic plan"
        crumbs = [(name, url)]
        kicker = f'<a href="/majors/">Majors</a> &rsaquo; {esc(program)}'

    if slug in TITLE_TEST:
        title = title.replace("Suggested Academic Plan", f"Suggested Academic Plan ({yrs.replace('year', 'Year')})")

    desc = snippet(tpl, spec, subject)
    head = meta(title, desc, url, [("Home", "https://gradgps.com/"), ("Majors", "https://gradgps.com/majors/")] + crumbs)
    gate_note = (
        f'<p class="legend"><span class="gate-tag">Entrance</span> marks a course that counts toward the Entrance to Major requirements.</p>'
        if gate else ""
    )
    main = f"""  <div class="wrap page-head">
    <p class="kicker">{kicker}</p>
    <h1>{h1}</h1>
    <p class="lede">
      Penn State&rsquo;s suggested {n_sem}-semester ({yrs}) route through the {esc(subject)} at University Park,
      {total} credits in all, with every course titled and the Entrance to Major courses marked.
    </p>
  </div>

{requirements_section(tpl, spec, subject)}

{entrance_section(spec, source)}

  <section class="block major-block">
    <div class="wrap">
      <h2>Semester-by-semester plan</h2>
      <p class="section-lede">The order Penn State suggests, so prerequisites come first and credit loads stay balanced.</p>
      {gate_note}
      {plan_html(tpl, gate)}
      <p class="source">
        Source: the Suggested Academic Plan in the
        <a href="{esc(tpl['source'])}">Penn State Undergraduate Bulletin</a>.
        GradGPS is an independent student project and isn&rsquo;t affiliated with Penn State.
        Requirements change, so confirm your plan with your adviser.
      </p>
    </div>
  </section>

{subject_lists_section(tpl)}
{CTA}"""
    return page(head, "page-major", main)


def options_page(base: dict, slug: str, options: list[tuple[str, str]]) -> str:
    """Overview for a program whose plan depends on the option: entrance + option links."""
    program = base["program_name"]
    name = short_name(program)
    deg = base["degree"]
    spec = ENTRANCE.get(program)
    source = spec["source_url"] if spec else base["source"]
    url = f"https://gradgps.com/majors/{slug}"
    title = f"{name} Suggested Academic Plans by Option | Penn State {deg}"
    desc = (
        f"Penn State's suggested academic plans for each {name} {deg} option at University Park, "
        f"semester by semester with every course titled, plus the Entrance to Major requirements."
    )
    head = meta(title, desc, url, [
        ("Home", "https://gradgps.com/"), ("Majors", "https://gradgps.com/majors/"), (name, url),
    ])
    items = "".join(f'<li><a href="/majors/{s}">{esc(o)} Option</a></li>' for o, s in options)
    main = f"""  <div class="wrap page-head">
    <p class="kicker"><a href="/majors/">Majors</a> &rsaquo; {esc(program)}</p>
    <h1>{esc(name)} at Penn State: suggested academic plans</h1>
    <p class="lede">
      The {esc(name)} {esc(deg)} at University Park has a different suggested plan for each option.
      Pick yours for the semester-by-semester route.
    </p>
  </div>

  <section class="block major-block">
    <div class="wrap">
      <h2>Plans by option</h2>
      <div class="prose major-prose"><ul class="major-list">{items}</ul>
      <p>Don&rsquo;t see your option? Penn State doesn&rsquo;t publish a separate plan for every one; check the
      <a href="{esc(base['source'])}">bulletin page</a>.</p></div>
    </div>
  </section>

{entrance_section(spec, source)}

{CTA}"""
    return page(head, "page-major", main)


# The hub answers the question students actually search ("suggested academic plan psu")
# before the list: answer engines quote the first paragraph under each question, so each
# one stands alone. Every number here is computed from the templates, never typed in.
EXAMPLE_PROGRAM = "Mechanical Engineering, B.S. (Engineering)"


def hub_faq(programs: list[dict], n_pages: int) -> list[tuple[str, str]]:
    """(question, plain-text first paragraph). Rendered visibly and as FAQPage JSON-LD
    from the same strings, so the markup always equals the visible text."""
    bases = [p["tpl"] for p in programs]
    sems = Counter(len(t["semesters"]) for t in bases)
    eight = sems.get(8, 0)
    credits = sorted(t["total_credits"] for t in bases)
    gated = sum(1 for p in programs if ENTRANCE.get(p["tpl"]["program_name"]))
    return [
        ("What is a Penn State suggested academic plan?",
         "A suggested academic plan is the semester-by-semester order of courses that Penn State's "
         "Undergraduate Bulletin recommends for a major, arranged so prerequisites come first and each "
         "semester's credit load stays balanced. It is a guide, not a contract: confirm your own plan "
         "with your academic adviser."),
        ("How long is a Penn State suggested academic plan?",
         f"{eight} of the {len(bases)} University Park plans here run eight semesters (four years); "
         f"the rest run {' or '.join(str(n) for n in sorted(k for k in sems if k != 8))} semesters. Totals range from {fmt_cr(credits[0])} to {fmt_cr(credits[-1])} "
         f"credits, and the most common total is "
         f"{fmt_cr(Counter(credits).most_common(1)[0][0])} credits."),
        ("What is Entrance to Major at Penn State?",
         "Entrance to Major is the set of courses, and sometimes a minimum grade or GPA, that the "
         f"bulletin says you must complete before you can formally enter a major. {gated} of the "
         f"{len(bases)} majors here list Entrance to Major courses; each major page lists them and "
         "marks them inside the plan."),
    ]


def example_semester() -> str:
    """One real semester from a real plan, so the hub shows what a plan looks like."""
    tpl = next((load(f) for f in sorted(TEMPLATES.glob("*.json"))
                if not load(f).get("subplan") and load(f)["program_name"] == EXAMPLE_PROGRAM), None)
    if not tpl:
        return ""
    gate = gate_codes(ENTRANCE.get(tpl["program_name"]))
    first = dict(tpl, semesters=tpl["semesters"][:1])
    slug = slugify(short_name(EXAMPLE_PROGRAM))
    return f"""      <p>For example, here is the first semester of the
        <a href="/majors/{slug}">{esc(short_name(EXAMPLE_PROGRAM))} plan</a>:</p>
      <p class="legend"><span class="gate-tag">Entrance</span> marks a course that counts toward the Entrance to Major requirements.</p>
      {plan_html(first, gate)}"""


def index_page(programs: list[dict], n_pages: int = 0) -> str:
    url = "https://gradgps.com/majors/"
    title = "Penn State Suggested Academic Plans: Every University Park Major"
    desc = ("Semester-by-semester suggested academic plans and Entrance to Major requirements for "
            f"{len(programs)} Penn State University Park majors, with course titles and credits.")
    faq = hub_faq(programs, n_pages)
    faq_ld = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
            for q, a in faq
        ],
    }
    head = meta(title, desc, url, [("Home", "https://gradgps.com/"), ("Majors", url)]) + f"""
<script type="application/ld+json">
{json.dumps(faq_ld, indent=2, ensure_ascii=False)}
</script>"""
    items = []
    for p in sorted(programs, key=lambda p: p["program"].lower()):
        if p["options"]:
            sub = "".join(f'<li><a href="/majors/{s}">{esc(o)} Option</a></li>' for o, s in p["options"])
            n = len(p["options"])
            items.append(f'<li class="has-options"><a href="/majors/{p["slug"]}">{esc(p["program"])}</a> '
                         f'<span class="m-meta">{n} option plan{"" if n == 1 else "s"}</span>'
                         f'<ul class="opt-list">{sub}</ul></li>')
        else:
            items.append(f'<li><a href="/majors/{p["slug"]}">{esc(p["program"])}</a> '
                         f'<span class="m-meta">{fmt_cr(p["tpl"]["total_credits"])} credits</span></li>')
    (q1, a1), (q2, a2), (q3, a3) = faq
    gen_eds = " &middot; ".join(
        f'<a href="/courses/gen-ed-{slugify(name)}">{esc(name)}</a>'
        for code, name in GEN_ED.items() if (SITE / "courses" / f"gen-ed-{slugify(name)}.html").exists()
    )
    main = f"""  <div class="wrap page-head">
    <h1>Penn State majors, planned out.</h1>
    <p class="lede">
      The suggested academic plan, semester by semester, and the Entrance to Major courses for
      every University Park major with a published plan, each on one page.
    </p>
  </div>

  <div class="wrap faq-list">
    <div class="faq-item">
      <h2>{esc(q1)}</h2>
      <p>{esc(a1)}</p>
    </div>
    <div class="faq-item">
      <h2>{esc(q2)}</h2>
      <p>{esc(a2)}</p>
    </div>
  </div>

  <section class="block major-block">
    <div class="wrap">
      <h2 id="all-majors">Find your major</h2>
      <p class="section-lede">{len(programs)} University Park majors, {n_pages} plan pages counting each option. Pick yours for its full plan.</p>
      <div class="prose">
        <ul class="major-list">{"".join(items)}</ul>
      </div>
    </div>
  </section>

  <section class="block major-block">
    <div class="wrap">
      <h2>How do I read a suggested academic plan?</h2>
      <p class="section-lede">Each major page lists every semester as a table of courses and credits, in the order the bulletin suggests.</p>
      <div class="prose major-prose">
      <ul>
        <li><strong>Course codes</strong> link to a page with that course&rsquo;s prerequisites and the plans that schedule it.</li>
        <li><strong>General Education</strong> rows are open slots: you choose a course with that gen-ed attribute. Browse them by category: {gen_eds}.</li>
        <li><strong>A course with &ldquo;or&rdquo;</strong> means the plan accepts any one of those courses.</li>
      </ul>
      <p>Want the plan rebuilt around the classes you&rsquo;ve already taken? The
        <a href="/four-year-plan">GradGPS 4-year plan generator</a> starts from the same suggested plan.</p>
{example_semester()}
      </div>
    </div>
  </section>

  <div class="wrap faq-list">
    <div class="faq-item">
      <h2>{esc(q3)}</h2>
      <p>{esc(a3)}</p>
      <p class="source">Plans and Entrance to Major rules come from the
        <a href="https://bulletins.psu.edu/undergraduate/">Penn State Undergraduate Bulletin</a>.
        GradGPS is an independent student project and isn&rsquo;t affiliated with Penn State.
        Requirements change, so confirm your plan with your adviser.</p>
    </div>
  </div>

{CTA}"""
    return page(head, "page-majors", main)


def update_sitemap(urls: list[str], marker: str = "majors") -> None:
    path = SITE / "sitemap.xml"
    xml = path.read_text(encoding="utf-8")
    today = date.today().isoformat()
    block = f"  <!-- {marker} -->\n" + "".join(
        f"  <url><loc>{u}</loc><lastmod>{today}</lastmod></url>\n" for u in urls
    ) + f"  <!-- /{marker} -->\n"
    if f"<!-- {marker} -->" in xml:
        old = re.search(rf"  <!-- {marker} -->\n.*?  <!-- /{marker} -->\n", xml, re.DOTALL).group(0)
        # Keep lastmod stable when the URL list hasn't changed.
        if re.sub(r"<lastmod>[^<]*</lastmod>", "", old) == re.sub(r"<lastmod>[^<]*</lastmod>", "", block):
            return
        xml = xml.replace(old, block)
    else:
        xml = xml.replace("</urlset>", block + "</urlset>")
    path.write_text(xml, encoding="utf-8")
    print(f"updated website/sitemap.xml ({marker})")


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.write_text(build.render(path), encoding="utf-8")


def unique_slugs(programs: list[str]) -> dict[str, str]:
    """Shortest unambiguous slug: name, then + degree, then + college.
    'Accounting' stays 'accounting' (the pilot URLs are indexed); the two Psychology
    degrees become 'psychology-ba' / 'psychology-bs'."""
    def levels(p):
        name, m = short_name(p), _DEGREE_TAIL.search(p)
        deg = m.group(1) if m else ""
        return [slugify(name), slugify(f"{name} {deg}"), slugify(f"{name} {deg} {college_of(p)}")]
    out = {}
    for p in programs:
        for cand in levels(p):
            if sum(1 for q in programs if cand in levels(q)) == 1:
                out[p] = cand
                break
        else:
            raise SystemExit(f"no unique slug for {p}")
    return out


def main() -> int:
    bases, options = {}, defaultdict(list)
    for f in sorted(TEMPLATES.glob("*.json")):
        tpl = load(f)
        if tpl.get("subplan"):
            options[tpl["program_name"]].append(tpl)
        else:
            bases[tpl["program_name"]] = tpl

    slug_of = unique_slugs(sorted(bases))
    programs, pages = [], {}
    for program, base in bases.items():
        slug = slug_of[program]
        opts = sorted(options.get(program, []), key=lambda t: t["subplan"].lower())
        opt_links = []
        for t in opts:
            oslug = f"{slug}-{slugify(t['subplan'])}"
            opt_links.append((t["subplan"], oslug))
            pages[oslug] = major_page(t, oslug, parent=(slug, t["subplan"]))
        pages[slug] = options_page(base, slug, opt_links) if opts else major_page(base, slug)
        programs.append({"program": program, "slug": slug, "tpl": base, "options": opt_links})

    if len(pages) != len(bases) + sum(len(v) for v in options.values()):
        raise SystemExit("slug collision between pages")
    missing = set(options) - set(bases)
    if missing:
        raise SystemExit(f"option templates without a base template: {sorted(missing)}")

    for slug, text in pages.items():
        write(OUT / f"{slug}.html", text)
    write(OUT / "index.html", index_page(programs, len(pages)))
    # Drop pages for programs no longer published.
    for old in OUT.glob("*.html"):
        if old.stem != "index" and old.stem not in pages:
            old.unlink()
            print(f"removed {old.relative_to(ROOT)}")

    update_sitemap(["https://gradgps.com/majors/"] + [f"https://gradgps.com/majors/{s}" for s in sorted(pages)])
    print(f"wrote {len(pages)} major page(s) ({len(bases)} programs) + index to {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
