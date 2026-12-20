"""A transcript from an earlier term: the plan picks up from today's term.

Runs under pytest or plain `python`.
"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routers.timeline import (  # noqa: E402
    _stale_transcript_term, _prev_term, _mark_projected_current,
)
from self_report import current_term  # noqa: E402


def test_calendar_term():
    assert current_term(date(2027, 1, 10)) == "SP 2027"
    assert current_term(date(2026, 12, 20)) == "FA 2026"
    assert current_term(date(2027, 6, 1)) == "FA 2027"     # summer plans the fall


def test_fall_transcript_is_stale_in_january():
    assert _stale_transcript_term(["SP 2026", "FA 2026"], "SP 2027") == "FA 2026"


def test_current_transcript_is_not_stale():
    assert _stale_transcript_term(["FA 2026", "SP 2027"], "SP 2027") is None
    assert _stale_transcript_term(["FA 2026"], "FA 2026") is None
    # Uploaded in December with spring already registered.
    assert _stale_transcript_term(["FA 2026", "SP 2027"], "FA 2026") is None


def test_summer_counts_toward_the_fall():
    assert _stale_transcript_term(["SP 2027", "SU 2027"], "FA 2027") is None
    assert _stale_transcript_term(["SP 2027"], "FA 2027") == "SP 2027"


def test_unknown_and_empty_terms_are_ignored():
    assert _stale_transcript_term(["FA 2026", "Unknown"], "SP 2027") == "FA 2026"
    assert _stale_transcript_term(["Unknown"], "SP 2027") is None
    assert _stale_transcript_term([], "SP 2027") is None


def test_prev_term():
    assert _prev_term("SP 2027") == "FA 2026"
    assert _prev_term("FA 2027") == "SP 2027"


def test_projected_current_and_no_moves_into_it():
    future = [
        {"term": "SP 2027", "status": "upcoming",
         "courses": [{"course_code": "A", "movable_terms": ["SP 2027", "FA 2027"]}]},
        {"term": "FA 2027", "status": "upcoming",
         "courses": [{"course_code": "B", "movable_terms": ["SP 2027", "FA 2027"]}]},
    ]
    _mark_projected_current(future, "SP 2027")
    assert future[0]["status"] == "current" and future[0]["projected"]
    assert future[1]["status"] == "upcoming" and "projected" not in future[1]
    assert future[1]["courses"][0]["movable_terms"] == ["FA 2027"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
