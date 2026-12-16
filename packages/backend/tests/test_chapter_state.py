"""A chapter shows the latest review's findings until a later manual change."""

from wenyi_backend.chapter_state import review_is_current

REVIEW = {"status": "completed", "finished_at": "2026-01-02T00:00:00Z"}


def test_findings_stay_current_without_a_later_change():
    assert review_is_current(REVIEW, {})
    assert review_is_current(REVIEW, {"review_invalidated_at": "2026-01-01T00:00:00Z"})


def test_a_later_edit_makes_the_findings_stale():
    assert not review_is_current(REVIEW, {"review_invalidated_at": "2026-01-03T00:00:00+00:00"})


def test_a_legacy_manual_mark_still_dismisses_the_findings_it_covered():
    assert not review_is_current(REVIEW, {"manual_reviewed_at": "2026-01-02T00:00:00Z"})
    assert review_is_current(REVIEW, {"manual_reviewed_at": "2026-01-01T00:00:00Z"})


def test_without_a_review_there_are_no_current_findings():
    assert not review_is_current(None, {})
    assert not review_is_current({}, {"review_invalidated_at": "2026-01-03T00:00:00Z"})


def test_unreadable_timestamps_are_ignored():
    assert review_is_current(REVIEW, {"review_invalidated_at": "yesterday"})
    assert review_is_current({"status": "running", "started_at": 7}, {})
