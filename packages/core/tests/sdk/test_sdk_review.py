"""Standalone evidence review uses real agents with deterministic provider replies."""

from __future__ import annotations

import json
import re
from dataclasses import replace

import pytest
from wenyi_core.agents.review_fixer import ReviewFixerProtocolError
from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.document import Chapter, Segment
from wenyi_core.models.glossary import GlossaryTerm
from wenyi_core.review.models import text_hash
from wenyi_core.sdk.review import (
    ConsistencyClaim,
    ReviewCandidate,
    ReviewEvidence,
    TargetCandidate,
    Verification,
    adopt_changes,
    arbitrate_recommendations,
    candidates_from_scan,
    propose_fix,
    recheck_change,
    verify_candidate,
)
from wenyi_core.sdk.steps import Passage
from wenyi_core.sdk.tasks import ChunkIssue, ChunkScan


@pytest.fixture
def sample():
    passage = Passage("bell", "Ann rang the bell.", "Ana tocó el timbre.")
    other = Passage("arrival", "Ann arrived earlier.", "Ana llegó antes.")
    terms = [GlossaryTerm("Ann", "Ann", aliases=["Annie"])]
    evidence = ReviewEvidence([passage, other], source_lang="en", glossary_terms=terms)
    issue = ReviewCandidate(
        "name-1",
        passage,
        "terminology",
        "Ann became Ana.",
        "Keep Ann's name.",
        consistency=ConsistencyClaim("term", "Ann", "Ann"),
    )
    config = Config.model_validate(
        {"source_lang": "en", "target_lang": "es", "llm": {"preset": "fake"}}
    )
    return evidence, issue, config


def _final(**fields):
    return json.dumps({"action": "final", "complete": True, **fields})


@pytest.mark.parametrize("operation", ["review.verify", "autofix.verify"])
def test_verify_exposes_only_snapshot_evidence_and_preserves_caller_identity(sample, operation):
    evidence, issue, config = sample
    candidate_id = "ch0-base0-candidate0"

    def respond(messages, stage, json_mode):
        assert stage == operation and json_mode
        if len(messages) == 2:
            assert issue.passage.source in messages[1]["content"]
            return json.dumps(
                {
                    "action": "request_evidence",
                    "complete": False,
                    "requests": [
                        {
                            "request_id": "term-1",
                            "tool": "term_occurrences",
                            "arguments": {"term": "Ann", "selectors": ["last"]},
                        }
                    ],
                }
            )
        assert "Ann arrived earlier." in messages[-1]["content"]
        return _final(
            decisions=[
                {
                    "candidate_id": candidate_id,
                    "verdict": "confirmed",
                    "detail": "The supplied evidence uses the same name twice.",
                    "evidence_refs": ["ch0:text1:seg1"],
                    "consistency": {
                        "kind": "term",
                        "subject_source": "Ann",
                        "proposed_value": "Ann",
                    },
                }
            ],
            new_issues=[],
        )

    client = FakeClient(respond, config=config.llm)
    verified = verify_candidate(evidence, issue, config=config, client=client, operation=operation)
    assert verified.status == "confirmed"
    assert verified.candidate.issue_id == issue.issue_id
    assert verified.candidate.passage == issue.passage
    assert verified.candidate.evidence_refs == ("ch0:text0:seg0", "ch0:text1:seg1")
    assert verified.candidate.consistency == issue.consistency
    assert len(client.calls) == 2


def test_verify_dismisses_or_reports_inconclusive_without_replaying_prior_verdict(sample):
    evidence, issue, config = sample
    wrong_citation = False

    def respond(messages, stage, json_mode):
        return _final(
            decisions=[
                {
                    "candidate_id": "ch0-base0-candidate0",
                    "verdict": "dismissed",
                    "reason": "The supplied style permits it.",
                    "evidence_refs": ["ch0:text1:seg1"] if wrong_citation else [],
                }
            ]
        )

    client = FakeClient(respond, config=config.llm)
    first = verify_candidate(evidence, issue, config=config, client=client)
    assert first.status == "dismissed"
    assert first.reason == "The supplied style permits it."
    wrong_citation = True
    second = verify_candidate(evidence, issue, config=config, client=client)
    assert second == Verification(issue, "inconclusive", "unknown_evidence_ref")
    assert len(client.calls) == 2


def test_arbitration_uses_canonical_subject_and_rejects_unsupplied_recommendations(sample):
    evidence, issue, config = sample
    competitor = replace(
        issue,
        issue_id="name-2",
        passage=evidence.passages[1],
        consistency=ConsistencyClaim("term", "Annie", "Ana"),
    )
    recommendation = "Ann"

    def respond(messages, operation, json_mode):
        assert operation == "review.arbitrate" and json_mode
        prompt = messages[-1]["content"]
        assert "Ann rang the bell." in prompt and "Ann arrived earlier." in prompt
        conflict_id = re.search(r'"conflict_id": "([^"]+)"', prompt)
        assert conflict_id
        return _final(
            conflict_id=conflict_id[1],
            status="suggested",
            recommended_value=recommendation,
            reason="Use the original name.",
            evidence_refs=["ch0:text0:seg0"],
        )

    client = FakeClient(respond, config=config.llm)
    advice = arbitrate_recommendations(evidence, [issue, competitor], config=config, client=client)
    assert advice.status == "suggested" and advice.recommended_value == "Ann"
    assert advice.supported_issue_ids == (issue.issue_id,)
    assert advice.rejected_issue_ids == (competitor.issue_id,)
    assert advice.evidence_refs == ("ch0:text0:seg0",)

    recommendation = "Anne"
    unresolved = arbitrate_recommendations(
        evidence, [issue, competitor], config=config, client=client
    )
    assert unresolved.status == "unresolved" and unresolved.recommended_value == ""
    assert unresolved.conflict_id == advice.conflict_id
    assert "recommended_value_not_proposed" in unresolved.reason

    ambiguous = ReviewEvidence(
        evidence.passages,
        glossary_terms=[
            GlossaryTerm("Ann", "Ann", aliases=["Annie"]),
            GlossaryTerm("Anne", "Anne", aliases=["Annie"]),
        ],
    )
    with pytest.raises(ValueError, match="Ambiguous consistency subject"):
        arbitrate_recommendations(ambiguous, [issue, competitor], config=config, client=client)
    with pytest.raises(ValueError, match="Duplicate issue ID"):
        arbitrate_recommendations(evidence, [issue, issue], config=config, client=client)
    assert len(client.calls) == 2


@pytest.mark.parametrize("operation", ["review.fix", "autofix.fix"])
def test_real_fixer_validates_replies_and_returns_only_shadow_text(sample, operation):
    evidence, issue, config = sample
    assert issue.passage.target is not None
    before_hash = text_hash(issue.passage.target)

    def respond(messages, stage, json_mode):
        assert stage == operation and json_mode
        assert "Ann arrived earlier." in messages[-1]["content"]
        return json.dumps(
            {
                "segment_ref": "ch0:text0:seg0",
                "before_hash": before_hash,
                "issue_ids": [issue.issue_id],
                "replacement": "Ann tocó el timbre.",
                "complete": True,
            }
        )

    client = FakeClient(respond, config=config.llm)
    change = propose_fix(evidence, [issue], config=config, client=client, operation=operation)
    assert change == TargetCandidate(issue.passage, "Ann tocó el timbre.", issue_ids=("name-1",))
    assert evidence.passages[0].target == "Ana tocó el timbre."
    before_hash = text_hash("wrong")
    with pytest.raises(ReviewFixerProtocolError, match="before_hash_mismatch"):
        propose_fix(evidence, [issue], config=config, client=client, operation=operation)


def test_recheck_does_not_show_old_target_and_requires_receipt(sample):
    evidence, issue, config = sample
    change = TargetCandidate(issue.passage, "Ann tocó el timbre.", issue_ids=(issue.issue_id,))
    count = 1

    def respond(messages, operation, json_mode):
        assert operation == "review.scan" and json_mode
        prompt = messages[-1]["content"]
        assert change.replacement in prompt
        assert change.passage.target not in prompt
        assert issue.detail not in prompt
        return json.dumps({"issues": [], "reviewed_segments": count, "complete": True})

    client = FakeClient(respond, config=config.llm)
    report = recheck_change(evidence, change, config=config, client=client)
    assert report.status == "no_issues_reported" and report.change_id == change.id
    count = 0
    failed = recheck_change(evidence, change, config=config, client=client)
    assert (failed.status, failed.reason) == ("inconclusive", "reviewed_segments_mismatch")
    assert adopt_changes(evidence, [change]).pending == (change,)


def test_custom_review_editor_and_blind_recheck_are_regular_functions(sample):
    evidence, issue, _ = sample

    def review(snapshot, candidate):
        assert snapshot.query("glossary_term", term="Ann")["term"]["target"] == "Ann"
        return Verification(candidate, "confirmed")

    verified = verify_candidate(evidence, issue, reviewer=review)
    change = propose_fix(evidence, [verified.candidate], editor=lambda *_: "Ann tocó el timbre.")
    assert change is not None

    def check(shadow, revised):
        assert revised.target == change.replacement
        assert shadow.passages == (revised, evidence.passages[1])
        segment = shadow.query("segment_context", chapter=0, index=0)["segments"][0]
        assert segment["target"] == revised.target and "baseline_target" not in segment
        return [ReviewCandidate("new", revised, "terminology", "Check verb.", "Consider sonó.")]

    report = recheck_change(evidence, change, reviewer=check)
    assert report.status == "issues_found"
    assert report.issues[0].passage == replace(issue.passage, target=change.replacement)
    assert propose_fix(evidence, [issue], editor=lambda *_: None) is None
    with pytest.raises(ValueError, match="Stale source or target"):
        recheck_change(evidence, change, reviewer=lambda *_: [issue])
    with pytest.raises(ValueError, match="verdict for the supplied issue"):
        verify_candidate(
            evidence,
            issue,
            reviewer=lambda _, row: Verification(replace(row, issue_id="fake"), "confirmed"),
        )
    conflict = replace(issue, issue_id="other", consistency=ConsistencyClaim("term", "Ann", "Ana"))
    with pytest.raises(ValueError, match="Select a recommendation"):
        propose_fix(evidence, [issue, conflict], editor=lambda *_: pytest.fail("must not run"))


def test_adoption_requires_exact_text_explicit_ids_and_one_change_per_passage(sample):
    evidence, issue, _ = sample
    accepted = TargetCandidate(issue.passage, "Ann tocó el timbre.")
    other = TargetCandidate(issue.passage, "Ann hizo sonar el timbre.")
    later = TargetCandidate(evidence.passages[1], "Ann llegó antes.")
    changes = [other, accepted, later]
    assert adopt_changes(evidence, changes).accepted == ()
    decisions = adopt_changes(evidence, changes, accept=[accepted.id], reject=[other.id])
    assert decisions.accepted == (accepted,)
    assert decisions.rejected == (other,)
    assert decisions.pending == (later,)
    assert evidence.passages[0] == issue.passage

    with pytest.raises(ValueError, match="Duplicate accepted passage ID"):
        adopt_changes(evidence, changes, accept=[other.id, accepted.id])
    with pytest.raises(ValueError, match="Duplicate target candidate ID"):
        adopt_changes(evidence, [accepted, replace(accepted, issue_ids=("different",))])
    with pytest.raises(ValueError, match="Duplicate accepted ID"):
        adopt_changes(evidence, changes, accept=[accepted.id, accepted.id])
    with pytest.raises(ValueError, match="both accepted and rejected"):
        adopt_changes(evidence, changes, accept=accepted.id, reject=accepted.id)
    with pytest.raises(ValueError, match="Unknown target candidate ID"):
        adopt_changes(evidence, [other], accept=accepted.id)

    for updated in (
        replace(issue.passage, source="Different source"),
        replace(issue.passage, target="Different target"),
        replace(issue.passage, target=None),
    ):
        with pytest.raises(ValueError, match="Stale source or target"):
            adopt_changes(ReviewEvidence([updated]), [accepted], accept=accepted.id)

    with pytest.raises(ValueError, match="Unknown passage ID"):
        adopt_changes(ReviewEvidence([evidence.passages[1]]), [accepted], accept=accepted.id)


def test_snapshot_preserves_empty_targets_and_chapter_positions_without_retaining_templates():
    term = GlossaryTerm("Name", "Nombre", aliases=["Alias"])
    chapter = Chapter(
        index=3,
        segments=[
            Segment(index=0, source="  "),
            Segment(index=5, source="Name", target=""),
            Segment(index=9, source="Untranslated"),
        ],
        meta={"source_digest": "digest"},
        template="not evidence",
    )
    evidence = ReviewEvidence.from_chapters([chapter], glossary_terms=[term])
    chapter.segments[1].source = "New name"
    chapter.segments[1].target = "New target"
    term.target = "New glossary value"
    term.aliases.clear()
    assert evidence.passages == (
        Passage("ch3:text0:seg5", "Name", ""),
        Passage("ch3:text1:seg9", "Untranslated", None),
    )
    assert evidence.query("book_context", section="chapter_digest", chapter=3)["value"] == "digest"
    lookup = evidence.query("glossary_term", term="Alias")
    assert lookup["term"]["target"] == "Nombre"
    lookup["term"]["aliases"].clear()
    assert evidence.query("glossary_term", term="Alias")["term"]["aliases"] == ["Alias"]

    change = TargetCandidate(evidence.passages[0], "Nombre")
    assert adopt_changes(evidence, [change], accept=change.id).accepted == (change,)
    with pytest.raises(ValueError, match="Duplicate chapter index"):
        ReviewEvidence.from_chapters([chapter, chapter])
    with pytest.raises(ValueError, match="Duplicate passage ID"):
        ReviewEvidence([evidence.passages[0], evidence.passages[0]])


def test_chapter_based_replacements_cannot_add_or_drop_known_immutable_markers():
    marker = "〘object:eq1〙"
    source = "See the equation."
    chapter = Chapter(
        index=0,
        segments=[
            Segment(
                index=0,
                source=source,
                target=f"Consulta {marker}.",
                meta={
                    "annotations": {
                        "source_length": len(source),
                        "items": [
                            {
                                "relation": "inline_object",
                                "target_key": "eq1",
                                "marker": marker,
                                "source_start": 7,
                                "source_end": 7,
                                "object_source": "x + y",
                            }
                        ],
                    }
                },
            )
        ],
    )
    for old, bad, good in (
        (f"Consulta {marker}.", "Consulta la fórmula.", f"Véase {marker}."),
        ("Consulta la fórmula.", f"Consulta {marker}.", "Véase la fórmula."),
    ):
        chapter.segments[0].target = old
        evidence = ReviewEvidence.from_chapters([chapter])
        passage = evidence.passages[0]
        issue = ReviewCandidate("edit", passage, "mistranslation", "Check wording", "Use Véase.")
        with pytest.raises(ValueError, match="immutable object marker count"):
            propose_fix(evidence, [issue], editor=lambda *_: bad)
        invalid = TargetCandidate(passage, bad)
        with pytest.raises(ValueError, match="immutable object marker count"):
            adopt_changes(evidence, [invalid], accept=invalid.id)
        assert adopt_changes(evidence, [invalid], reject=invalid.id).rejected == (invalid,)
        valid = propose_fix(evidence, [issue], editor=lambda *_: good)
        assert valid is not None
        assert adopt_changes(evidence, [valid], accept=valid.id).accepted == (valid,)


def test_chunk_scan_rows_bind_exact_input_not_current_location(sample):
    evidence, issue, _ = sample
    row: ChunkIssue = {
        "index": 1,
        "passage_id": issue.passage.id,
        "type": issue.type,
        "detail": issue.detail,
        "suggestion": issue.suggestion,
    }
    scan = ChunkScan(passages=tuple(reversed(evidence.passages)), issues=(row,))
    (candidate,) = candidates_from_scan(scan)
    assert candidate.passage == issue.passage
    assert (
        verify_candidate(
            evidence, candidate, reviewer=lambda _, item: Verification(item, "confirmed")
        ).status
        == "confirmed"
    )
    with pytest.raises(ValueError, match="Stale source or target"):
        verify_candidate(
            ReviewEvidence([replace(candidate.passage, target="Changed")]),
            candidate,
            reviewer=lambda *_: pytest.fail("must not review a stale candidate"),
        )
    with pytest.raises(ValueError, match="passage ID does not match"):
        candidates_from_scan(replace(scan, issues=({**row, "index": 0},)))
    with pytest.raises(ValueError, match="Duplicate issue ID"):
        candidates_from_scan(replace(scan, issues=(row, row)))
