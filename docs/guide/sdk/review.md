# Python SDK: review candidate changes

Use `wenyi_core.sdk.review` to inspect drafts from any source, propose a
replacement, and record a decision without opening a project. A scan finding
isn't a verified issue; a verified issue isn't an edit; a proposed edit isn't
an accepted or published translation.

Run the Python blocks in order. They use an in-memory snapshot and fixed
model replies. For a full runnable version:
[`examples/sdk/review_changes.py`](../../../examples/sdk/review_changes.py)
(`uv run python examples/sdk/review_changes.py`).

## Freeze the evidence

```python
import json
from dataclasses import replace

from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.glossary import GlossaryTerm
from wenyi_core.sdk.review import ReviewEvidence
from wenyi_core.sdk.steps import Passage

first = Passage("bell", "Ann rang the bell.", "Ana tocó el timbre.")
second = Passage("arrival", "Ann arrived earlier.", "Ana llegó antes.")
terms = [GlossaryTerm("Ann", "Ann", aliases=["Annie"])]
evidence = ReviewEvidence(
    [first, second], glossary_terms=terms, source_lang="en",
    book_synopsis="Ann visits the station.", style_guide="Keep original names.",
)
config = Config(source_lang="en", target_lang="es", llm={"preset": "fake"})

assert evidence.query("glossary_term", term="Annie")["term"]["target"] == "Ann"
assert evidence.query("term_occurrences", term="Ann", selectors=["last"])["total_matches"] == 2
assert evidence.query("segment_context", chapter=0, index=0)["segments"][0]["target"] == first.target
assert evidence.query("book_context", section="style_guide")["value"] == "Keep original names."
```

Use unique passage IDs and nonblank sources. The snapshot preserves passage
order and distinguishes `None` (pending) from `""` (a saved blank).
Queries are bounded and detached, and return structured `ok` or `error`
results; they can see only supplied evidence. In `segment_context`, `index`
is a zero-based text position, not the caller's passage ID or a segment's
original index. Plain passages form one chapter numbered zero.

If you already have rich chapters, use `from_chapters` to keep chapter and
segment references. It captures nonblank source segments, their targets,
and supported read-only object context, not the document template:

```python
from wenyi_core.models.document import Chapter, Segment

chapter = Chapter(index=3, segments=[Segment(index=5, source="Ann.", target="")],
                  meta={"source_digest": "Ann waits."})
chapter_evidence = ReviewEvidence.from_chapters(
    [chapter], glossary_terms=terms, source_lang="en", annotation_context_registry={},
)
assert chapter_evidence.passages == (Passage("ch3:text0:seg5", "Ann.", ""),)
assert chapter_evidence.query("book_context", section="chapter_digest", chapter=3)["value"]
```

## Bind findings or bring your own

```python
from wenyi_core.sdk.review import (
    ConsistencyClaim, ReviewCandidate, TargetCandidate, candidates_from_scan,
)
from wenyi_core.sdk.tasks import ModelTasks

scan_client = FakeClient(lambda *_: json.dumps({
    "complete": True, "reviewed_segments": 1,
    "issues": [{"index": 0, "type": "terminology", "detail": "Ann became Ana.",
                "suggestion": "Keep Ann's name."}],
}))
scan = ModelTasks(config, client=scan_client).scan_chunk([first], glossary_terms=terms)
[candidate] = candidates_from_scan(scan)
assert candidate.passage == first

manual_issue = ReviewCandidate(
    "editor-name", first, "terminology", "Ann became Ana.", "Keep Ann's name.",
    consistency=ConsistencyClaim("term", "Ann", "Ann"),
)
manual_edit = TargetCandidate(first, "Ann hizo sonar el timbre.", issue_ids=("editor-name",))
```

`candidates_from_scan` checks the issue's zero-based index against its ID
and binds it to the **exact source and target in the scan**. It rejects
inconsistent or duplicate issues. Glossary alerts are contextual findings,
not fix candidates. For manual reports, supply your own unique `issue_id`;
a `TargetCandidate` from a human or another system bypasses the issue
stage and contains a **complete** replacement, not a diff. Both kinds of
candidate require an existing old target; a blank is allowed, a pending
target isn't. See [model tasks](models.md) for scan inputs and receipts.

## Verify a candidate

Use the official verifier with explicit `config=` and `client=`, or pass a
regular Python `reviewer=` instead. You can
[bring your own model](../python-sdk.md#custom-model) as the client. Here the
fake verifier asks for one piece of evidence before confirming the issue:

```python
from wenyi_core.sdk.prompts import PromptStage, PromptTurn, with_prompts
from wenyi_core.sdk.review import Verification, verify_candidate

def verify_reply(messages, _operation, _json_mode):
    if len(messages) == 2:
        return json.dumps({
            "action": "request_evidence", "complete": False,
            "requests": [{"request_id": "last-ann", "tool": "term_occurrences",
                          "arguments": {"term": "Ann", "selectors": ["last"]}}],
        })
    return json.dumps({
        "action": "final", "complete": True,
        "decisions": [{
            "candidate_id": "ch0-base0-candidate0", "verdict": "confirmed",
            "detail": "Ann is referenced again.", "evidence_refs": ["ch0:text1:seg1"],
            "consistency": {"kind": "term", "subject_source": "Ann", "proposed_value": "Ann"},
        }],
        "new_issues": [],
    })

def verify_prompt(request):
    if request.turn_kind is PromptTurn.TOOL:
        assert "Ann arrived earlier." in request.default_messages[-1]["content"]
    return None

verify_client = with_prompts(FakeClient(verify_reply), {PromptStage.REVIEW_VERIFY: verify_prompt})
verified = verify_candidate(evidence, candidate, config=config, client=verify_client)
assert verified.status == "confirmed" and verified.candidate.issue_id == candidate.issue_id

def editorial_check(snapshot, issue):
    if snapshot.query("glossary_term", term="Ann")["ok"]:
        return Verification(issue, "confirmed")
    return Verification(issue, "inconclusive", "No glossary evidence was supplied.")

assert verify_candidate(evidence, manual_issue, reviewer=editorial_check).status == "confirmed"
```

Check for `confirmed`, `dismissed`, or `inconclusive` and retain
`additional_issues` for inspection. A fallback is inconclusive, not
confirmation. A custom verdict must refer to the same issue and exact
passage, and give a reason if not confirmed. A `TOOL` prompt turn sees the
read-only results from the snapshot. The alternate
`operation="autofix.verify"` selects the Autofix model route only:

```python
alternate = verify_candidate(
    evidence, candidate, config=config, client=FakeClient(verify_reply), operation="autofix.verify",
)
assert alternate.status == "confirmed"
```

## Arbitrate conflicting recommendations

Use arbitration only when you have distinct proposed values for the same
term, pronoun, or fixed expression. Alias resolution uses the supplied
glossary. Ambiguous subjects, unrelated claims, and duplicate issue IDs are
rejected. The result is advice (`suggested` or `unresolved`), not a glossary
edit or approval to change text.

```python
import re

from wenyi_core.sdk.review import arbitrate_recommendations

other = ReviewCandidate(
    "name-alternative", second, "terminology", "Prefer a localized name.", "Use Ana.",
    consistency=ConsistencyClaim("term", "Annie", "Ana"),
)

def arbiter_reply(messages, _operation, _json_mode):
    match = re.search(r'"conflict_id": "([^"]+)"', messages[-1]["content"])
    assert match
    return json.dumps({
        "action": "final", "complete": True, "conflict_id": match[1],
        "status": "suggested", "recommended_value": "Ann", "reason": "Follow the glossary.",
        "evidence_refs": ["ch0:text0:seg0"],
    })

claims = [verified.candidate, other]
advice = arbitrate_recommendations(evidence, claims, config=config, client=FakeClient(arbiter_reply))
assert advice.status == "suggested" and advice.recommended_value == "Ann"
selected = [issue for issue in claims if issue.issue_id in advice.supported_issue_ids]
```

## Propose a fix, then blind recheck it

Select the issues you want to address for **one** passage. `propose_fix`
does not verify them. The official Fixer requires a nonblank old target and
checks the response's segment reference, old-target hash, issue IDs and
completion marker. An invalid patch raises an error; the alternate
`autofix.fix` operation doesn't publish anything. A custom `editor=` may
return replacement text (including a blank) or `None` to decline.

```python
from hashlib import sha256

from wenyi_core.sdk.review import propose_fix, recheck_change

def fixer_reply(*_):
    assert first.target is not None
    return json.dumps({
        "segment_ref": "ch0:text0:seg0", "before_hash": sha256(first.target.encode()).hexdigest(),
        "issue_ids": [selected[0].issue_id], "replacement": "Ann tocó el timbre.",
        "complete": True,
    })

fixer = FakeClient(fixer_reply)
for route in ("review.fix", "autofix.fix"):
    change = propose_fix(evidence, selected, config=config, client=fixer, operation=route)
    assert change is not None

custom = propose_fix(evidence, selected, editor=lambda *_: "Ann tocó la campana.")
assert custom is not None
assert propose_fix(evidence, selected, editor=lambda *_: None) is None
```

The blind check sees the proposed replacement, not the previous target,
earlier issues, or adoption decisions. A custom rechecker receives a new
shadow snapshot and can report issues only for the replacement passage.
The official recheck uses the `review.scan` route at the `REVIEW_RECHECK`
prompt stage. `no_issues_reported` is not proof of correctness;
`issues_found` includes glossary alerts, and invalid scan output is
`inconclusive`.

```python
def blind_reply(messages, _operation, _json_mode):
    assert change.replacement in messages[-1]["content"]
    assert first.target not in messages[-1]["content"]
    return '{"complete":true,"reviewed_segments":1,"issues":[]}'

report = recheck_change(evidence, change, config=config, client=FakeClient(blind_reply))
assert report.status == "no_issues_reported"

def check_bell(shadow, revised):
    assert shadow.passages[0] == revised
    if "campana" in revised.target:
        return [ReviewCandidate("bell-kind", revised, "terminology", "Check bell type.",
                                "Consider timbre.")]
    return []

assert recheck_change(evidence, custom, reviewer=check_bell).status == "issues_found"
```

## Adopt, reject, or leave pending

```python
from wenyi_core.sdk.review import adopt_changes

proposals = [change, manual_edit, custom]
assert adopt_changes(evidence, proposals).pending == tuple(proposals)
decisions = adopt_changes(evidence, proposals, accept=[change.id], reject=[manual_edit.id])
assert decisions.accepted == (change,) and decisions.rejected == (manual_edit,)
assert decisions.pending == (custom,) and evidence.passages[0] == first

updated_evidence = ReviewEvidence([replace(first, target="An editorial change."), second])
try:
    adopt_changes(updated_evidence, [change], accept=[change.id])
except ValueError as error:
    print(error)  # Stale source or target: review the new text instead.
```

Decisions use candidate IDs bound to the exact old source, target, passage
ID and proposed replacement. Omitted IDs remain pending. Unknown or duplicate
decisions, accepting more than one change per passage, and stale evidence
raise errors. Adoption doesn't require a model or apply the changes. Validate
against a snapshot of your **current** drafts before adopting; the SDK can't
detect edits made outside that snapshot. Your application decides whether
and how to save anything.

## Review is not Autofix publication

The calls above don't write formal targets, glossary entries, review
artifacts, or a book usage ledger. Hosted requests may still bill and expose
the supplied text and context to your provider. In the checkpointed workflow,
`book.review()` inspects shadow text; `book.publish_review(review_id)` is a
separate, explicit Autofix operation on a still-current report. See the
[checkpointed book workflow](books.md) for publishing and recovery.
