"""Scan, verify, arbitrate, blind-recheck and explicitly adopt a revision without a project."""

import json
import re
from dataclasses import replace

from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.document import Chapter, Segment
from wenyi_core.models.glossary import GlossaryTerm
from wenyi_core.review.models import text_hash
from wenyi_core.sdk.prompts import PromptStage, with_prompts
from wenyi_core.sdk.review import (
    ConsistencyClaim,
    ReviewEvidence,
    adopt_changes,
    arbitrate_recommendations,
    candidates_from_scan,
    propose_fix,
    recheck_change,
    verify_candidate,
)
from wenyi_core.sdk.tasks import ModelTasks


def main() -> None:
    old = "Ana tocó el timbre."
    proposed = "Ann tocó el timbre."
    terms = [GlossaryTerm("Ann", "Ann")]
    chapter = Chapter(
        index=0,
        segments=[
            Segment(index=0, source="Ann rang the bell.", target=old),
            Segment(index=1, source="Ann arrived.", target="Ana llegó."),
        ],
    )
    evidence = ReviewEvidence.from_chapters([chapter], glossary_terms=terms, source_lang="en")
    first, second = evidence.passages
    config = Config.model_validate(
        {"source_lang": "en", "target_lang": "es", "llm": {"preset": "fake"}}
    )
    recheck_instruction = "Use the supplied evidence; do not infer earlier revisions."

    def reply(messages, operation, _json_mode):
        user = messages[-1]["content"]
        final = {"action": "final", "complete": True}
        if operation == "review.scan":
            scan_issue = {
                "index": 0,
                "type": "terminology",
                "detail": "Se cambió el nombre Ann.",
                "suggestion": "Conserva Ann.",
            }
            if old not in user:
                assert recheck_instruction in messages[0]["content"]
            response = {
                "issues": [scan_issue] if old in user else [],
                "reviewed_segments": 1,
                "complete": True,
            }
        elif operation == "autofix.verify":
            decision = {
                "candidate_id": "ch0-base0-candidate0",
                "verdict": "confirmed",
                "consistency": {"kind": "term", "subject_source": "Ann", "proposed_value": "Ann"},
            }
            response = {**final, "decisions": [decision]}
        elif operation == "review.arbitrate":
            match = re.search(r'"conflict_id": "([^"]+)"', user)
            assert match
            response = {
                **final,
                "conflict_id": match[1],
                "status": "suggested",
                "recommended_value": "Ann",
                "reason": "El glosario conserva Ann.",
            }
        elif operation == "autofix.fix":
            response = {
                "complete": True,
                "segment_ref": first.id,
                "before_hash": text_hash(old),
                "issue_ids": [issue.issue_id],
                "replacement": proposed,
            }
        else:
            raise AssertionError(operation)
        return json.dumps(response)

    fake = FakeClient(reply, config=config.llm)
    use = {"config": config, "client": fake}
    scan = ModelTasks(config, client=fake).scan_chunk([first])
    (issue,) = candidates_from_scan(scan)
    print("Evidence:", evidence.query("glossary_term", term="Ann")["term"]["target"])
    checked = verify_candidate(evidence, issue, **use, operation="autofix.verify")
    assert checked.status == "confirmed"

    competing = replace(
        checked.candidate,
        passage=second,
        issue_id="editor-2",
        consistency=ConsistencyClaim("term", "Ann", "Ana"),
    )
    advice = arbitrate_recommendations(evidence, [checked.candidate, competing], **use)
    print("Arbitration advice:", advice.recommended_value)
    # The caller chooses which recommendation to fix; the arbiter changes neither passage.
    shadow = propose_fix(evidence, [checked.candidate], **use, operation="autofix.fix")
    assert shadow is not None
    alternative = propose_fix(
        evidence, [checked.candidate], editor=lambda *_: "Ann hizo sonar el timbre."
    )
    assert alternative is not None

    def recheck_prompt(request):
        messages = [dict(message) for message in request.default_messages]
        messages[0]["content"] += f"\n{recheck_instruction}"
        return messages

    client = with_prompts(fake, {PromptStage.REVIEW_RECHECK: recheck_prompt})
    print("Blind recheck:", recheck_change(evidence, shadow, config=config, client=client).status)
    proposed_changes = [shadow, alternative]
    assert adopt_changes(evidence, proposed_changes).accepted == ()
    decisions = adopt_changes(
        evidence, proposed_changes, accept=[shadow.id], reject=[alternative.id]
    )
    print("Accepted target candidate:", decisions.accepted[0].replacement)
    assert chapter.segments[0].target == old  # Still the original; no publication.


if __name__ == "__main__":
    main()
