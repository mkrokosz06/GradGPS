"""Finishing by senior spring at a full-time load (graduation.py + the timeline pass).

Runs under pytest or plain `python`. Uses the real bulletin requisites:
ETI 302 -> ETI 420 -> ETI 421 and IST 256 -> ETI 300W -> ETI 461.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import graduation as g  # noqa: E402
import routers.timeline as tl  # noqa: E402

DONE = {"IST 210", "IST 220", "IST 242", "ETI 200", "ETI 301"}


def _c(code, cr=3.0, **kw):
    return dict({"course_code": code, "credits_earned": cr, "slot_key": f"course:{code}",
                 "slot_kind": "course"}, **kw)


def _ph(i, cr=3.0, **kw):
    return _c("General Education", cr, slot_key=f"gened:GENERAL#{i}", slot_kind="gen_ed",
              is_pool=True, **kw)


def _sem(term, *courses):
    return {"term": term, "label": tl._term_label(term), "status": "upcoming",
            "credits": tl._semester_credits(list(courses)), "courses": list(courses)}


def _tx(*terms, **kw):
    return [dict({"course_code": f"X {i}", "term": t, "status": "done", "credits_earned": 3}, **kw)
            for i, t in enumerate(terms)]


# Fall 2024 start, sixth semester in progress: senior spring is SP 2028.
SIX = _tx("FA 2024", "SP 2025", "FA 2025", "SP 2026", "FA 2026", "SP 2027")


def _run(future, tx=SIX, base="SP 2027", done=DONE, gate=None, locked=lambda c: False,
         cal="FA 2026", template=None, projected=False):
    return tl._graduation_pass(future, tx, base, template, "B.S.", done, None, gate, locked,
                               6, cal, projected)


def _where(future):
    return {c["slot_key"]: s["term"] for s in future for c in s["courses"]}


def _loads(future):
    return {s["term"]: s["credits"] for s in future}


# ── Target ───────────────────────────────────────────────────────────────────

def test_target_is_the_eighth_semester_from_the_first():
    assert g.target_term(SIX, "SP 2027") == ("SP 2028", False)
    assert g.target_term(_tx("SP 2025"), "SP 2025")[0] == "FA 2028"          # spring start
    assert g.target_term(SIX, "SP 2027", plan_terms=10)[0] == "SP 2029"      # five-year major
    assert g.target_term(_tx("SU 2024", "FA 2024"), "FA 2024")[0] == "SP 2028"  # summer first


def test_time_off_does_not_count_but_a_stale_transcript_does():
    assert g.target_term(_tx("FA 2024", "FA 2025"), "FA 2025")[0] == "FA 2028"
    assert g.target_term(_tx("FA 2024", "SP 2025"), "FA 2025")[0] == "SP 2028"


def test_no_target_once_it_has_passed():
    nine = SIX + _tx("FA 2027", "SP 2028", "FA 2028")
    assert g.target_term(nine, "FA 2028")[0] is None


def _transfer(cr, **kw):
    return [dict({"course_code": "T 1", "status": "transfer", "credits_earned": cr, "term": ""}, **kw)]


def test_transfer_year_is_estimated_but_ap_is_not_counted():
    first = _tx("FA 2026")
    assert g.target_term(first + _transfer(30, test_credit=True), "FA 2026") == ("SP 2030", False)
    assert g.target_term(first + _transfer(12, test_credit=False), "FA 2026") == ("SP 2030", False)
    assert g.target_term(first + _transfer(58, test_credit=False), "FA 2026") == ("SP 2028", True)
    # Saved before AP and transfer credit were told apart: we can't tell.
    assert g.target_term(first + _transfer(30), "FA 2026")[0] is None
    assert g.target_term(first + _transfer(12), "FA 2026")[0] == "SP 2030"


# ── Fitting ──────────────────────────────────────────────────────────────────

def test_plan_that_meets_both_rules_is_untouched():
    plan = [_sem("FA 2027", *[_ph(i) for i in range(5)]),
            _sem("SP 2028", *[_ph(i) for i in range(5, 9)])]
    out, info = _run(plan)
    assert out is plan and info["on_time"] is True
    assert not any("below_full_time" in s for s in out)


def test_overrun_is_pulled_back_to_senior_spring():
    out, info = _run([_sem("FA 2027", *[_ph(i) for i in range(4)]),
                      _sem("SP 2028", *[_ph(i) for i in range(4, 8)]),
                      _sem("FA 2028", _ph(8), _ph(9))])
    assert _loads(out) == {"FA 2027": 15, "SP 2028": 15}
    assert info["on_time"] and "reason" not in info


def test_light_semester_is_filled():
    out, _ = _run([_sem("FA 2027", _ph(0), _ph(1), _ph(2)),
                   _sem("SP 2028", *[_ph(i) for i in range(3, 9)])])
    assert min(_loads(out).values()) >= 12


def test_unavoidable_light_last_semester_gets_a_notice():
    out, info = _run([_sem("FA 2027", *[_ph(i) for i in range(4)]),
                      _sem("SP 2028", _ph(4), _ph(5), _ph(6))])
    assert out[-1]["below_full_time"] == {"minimum": 12, "needed": 3.0}
    assert "below_full_time" not in out[0] and info["on_time"]


def test_pinned_class_never_moves():
    pin = _c("BLAW 243", pinned=True)
    out, info = _run([_sem("FA 2027", *[_ph(i) for i in range(6)]),
                      _sem("FA 2028", pin)])
    assert _where(out)["course:BLAW 243"] == "FA 2028"
    assert info["on_time"] is False
    assert info["reason"] == {"kind": "pinned", "courses": ["BLAW 243"], "pinned_label": "Fall 2028"}
    assert info["unpin"]["slot_key"] == "course:BLAW 243" and "summer" not in info


def test_major_only_class_stays_after_the_entrance_class():
    gate = {"groups": [{"status": "missing", "options": ["BLAW 243"]}]}
    out, _ = _run([_sem("FA 2027", _c("BLAW 243"), _ph(0)),
                   _sem("SP 2028", _c("ETI 302"), *[_ph(i) for i in range(1, 7)])],
                  gate=gate, locked=lambda c: c["course_code"] == "ETI 302")
    w = _where(out)
    assert g.t_num(w["course:BLAW 243"]) < g.t_num(w["course:ETI 302"])
    assert gate.get("major_courses_from") == "SP 2028"


def test_term_under_way_is_frozen():
    out, _ = _run([_sem("SP 2027", _ph(0), _ph(1)), _sem("FA 2027", *[_ph(i) for i in range(2, 5)]),
                   _sem("SP 2028", *[_ph(i) for i in range(5, 11)])],
                  tx=SIX[:5], base="FA 2026", cal="SP 2027", projected=True)
    assert [c["slot_key"] for c in out[0]["courses"]] == ["gened:GENERAL#0", "gened:GENERAL#1"]
    assert "below_full_time" not in out[0]
    assert min(s["credits"] for s in out[1:]) >= 12


def test_no_transcript_keeps_psus_plan():
    plan = [_sem("FA 2026", _ph(0)), _sem("SP 2027", *[_ph(i) for i in range(1, 6)])]
    out, _ = _run(plan, tx=[], base="SP 2026")
    assert out is plan


def test_student_teaching_semester_obeys_the_cap():
    # A 10-credit "internship" in a Fall/Spring term is an ordinary class.
    out, _ = _run([_sem("FA 2027", *[_ph(i) for i in range(5)]),
                   _sem("SP 2028", _ph(5), _ph(6)),
                   _sem("FA 2028", _c("AEE 495", 10.0))])
    assert max(_loads(out).values()) <= 18
    assert _where(out)["course:AEE 495"] == "SP 2028"


# ── Summer ───────────────────────────────────────────────────────────────────

def _two_chains():
    """The reported ETI plan: two three-semester chains with two semesters left."""
    return [_sem("FA 2027", _c("IST 256"), _c("ETI 302"), _ph(0), _ph(1), _ph(2)),
            _sem("SP 2028", _c("ETI 300W"), _c("ETI 420"), _ph(3), _ph(4)),
            _sem("SU 2028", _c("IST 495", 1.0)),
            _sem("FA 2028", _c("ETI 461"), _c("ETI 421"))]


def test_two_long_chains_need_two_summer_classes():
    _, info = _run(_two_chains())
    assert info["on_time"] is False and info["terms_late"] == 1
    assert info["reason"]["kind"] == "chain" and len(info["reason"]["courses"]) == 3
    assert sorted(info["reason"]["chains"]) == [["ETI 302", "ETI 420", "ETI 421"],
                                                ["IST 256", "ETI 300W", "ETI 461"]]
    s = info["summer"]
    assert {c["name"] for c in s["courses"]} == {"IST 256", "ETI 302"}
    assert {c["term"] for c in s["courses"]} == {"SU 2027"}
    assert s["graduates_label"] == "Spring 2028" and s["with_internship"]


def test_accepting_the_summer_classes_graduates_on_time():
    pins = {"course:IST 256": "SU 2027", "course:ETI 302": "SU 2027"}
    out, info = _run(tl._apply_pins(_two_chains(), pins, "SP 2027"))
    w = _where(out)
    assert w["course:IST 256"] == w["course:ETI 302"] == "SU 2027"
    assert w["course:IST 495"] == "SU 2027"            # the summer before senior year
    assert info["on_time"] and info["term"] == "SP 2028"
    assert min(s["credits"] for s in out if not s["term"].startswith("SU")) >= 12


def test_a_summer_that_has_started_is_not_offered():
    _, info = _run(_two_chains(), cal="FA 2027")
    assert info["on_time"] is False and "summer" not in info


def test_past_summer_pin_moves_to_the_next_semester():
    out = tl._apply_pins(_two_chains(), {"course:ETI 302": "SU 2027"}, "SU 2027")
    assert _where(out)["course:ETI 302"] == "FA 2027"


def test_summer_class_shows_its_own_term_as_a_chip():
    out = tl._apply_pins(_two_chains(), {"course:ETI 302": "SU 2027"}, "SP 2027")
    tl._mark_movable_terms(out, DONE, None)
    c = next(c for s in out for c in s["courses"] if c["slot_key"] == "course:ETI 302")
    assert c["movable_terms"][0] == "SU 2027"


def test_too_many_credits_suggests_gen_eds():
    # 14 classes, 12 seats before graduation.
    out, info = _run([_sem("FA 2027", *[_ph(i) for i in range(6)]),
                      _sem("SP 2028", *[_ph(i) for i in range(6, 12)]),
                      _sem("FA 2028", _ph(12), _ph(13))])
    assert info["reason"]["kind"] == "credits"
    assert [c["name"] for c in info["summer"]["courses"]] == ["a gen ed", "a gen ed"]


def test_slots_sharing_a_key_are_not_suggested():
    out, info = _run([_sem("FA 2027", _ph(0), _ph(0), *[_ph(i) for i in range(1, 5)]),
                      _sem("SP 2028", *[_ph(i) for i in range(5, 11)]),
                      _sem("FA 2028", _ph(11))])
    assert [c["slot_key"] for c in info["summer"]["courses"]] == ["gened:GENERAL#1"]


def test_test_credit_is_flagged_by_the_parser():
    import transcript_parser as tp
    text = ["2024 as\nMATH 140 CALC ANLY GEOM I 4.000 TR\n"
            "ENGL 15 RHETORIC AND COMP 3.000 3.000 TR 0.000"]
    got = {c["course_code"]: c["test_credit"] for c in tp.parse_transcript(b"", pages_text=text)}
    assert got == {"MATH 140": True, "ENGL 15": False}


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
