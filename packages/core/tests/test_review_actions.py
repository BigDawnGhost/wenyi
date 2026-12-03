"""Characterize every durable conversation boundary and replay without disk I/O."""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

import pytest
from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.llm.retrying import ProviderRequestError
from wenyi_core.review.evidence import BookEvidenceIndex
from wenyi_core.steps.agents.review_actions import ReviewActionLoop


class StopAfterWrite(BaseException):
    """Simulate process interruption after a successful atomic write."""


class MemoryTrace:
    """Retain snapshots by value, just as serialization does at each durable write."""

    def __init__(self, stop_after: int | None = None):
        self.data: dict[str, dict[str, Any]] = {}
        self.snapshots: list[dict[str, Any]] = []
        self.events: list[dict[str, Any]] = []
        self.stop_after = stop_after

    def load(self, agent_id: str) -> dict[str, Any] | None:
        return deepcopy(self.data.get(agent_id))

    def save(self, agent_id: str, snapshot: dict[str, Any]) -> None:
        self.data[agent_id] = deepcopy(snapshot)
        self.snapshots.append(deepcopy(snapshot))
        if len(self.snapshots) == self.stop_after:
            raise StopAfterWrite()

    def log_event(self, event: str, **data: Any) -> None:
        self.events.append({"event": event, **deepcopy(data)})


class MemoryEvidence:
    """Return a small citable payload and count executions separately from LLM requests."""

    def __init__(self):
        self.calls: list[dict[str, Any]] = []

    def execute(self, request: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(deepcopy(request))
        return {"request_id": request["request_id"], "ok": True, "ref": "book:style_guide"}

    def evidence_refs(self, value: Any) -> set[str]:
        return BookEvidenceIndex.evidence_refs(value)


REQUEST = {
    "action": "request_evidence",
    "requests": [{"request_id": "style-1", "tool": "style_guide", "arguments": {}}],
    "complete": False,
}
FINAL = {"action": "final", "decision": "Keep 安", "complete": True}


def _client() -> FakeClient:
    return FakeClient(
        handler=lambda messages, tier, json_mode: json.dumps(
            REQUEST if len(messages) == 2 else FINAL, ensure_ascii=False
        )
    )


def _run(
    client: FakeClient,
    trace: MemoryTrace,
    evidence: MemoryEvidence,
    *,
    max_rounds: int = 1,
    stage: str = "review.verify",
):
    config = Config.from_dict(
        {"llm": {"preset": "fake"}, "pipeline": {"review_agent_max_evidence_rounds": max_rounds}}
    )
    return ReviewActionLoop(client, config, evidence, trace).run(
        agent_id="replay-test",
        system="System instruction",
        user="Review 安",
        stage=stage,
        allowed_refs={"ch0:text0:seg0"},
        validate_final=lambda data, refs: {"decision": data["decision"], "refs": sorted(refs)},
    )


def test_conversation_saves_requests_raw_parsed_evidence_and_final_in_order():
    client, trace, evidence = _client(), MemoryTrace(), MemoryEvidence()
    result, reason = _run(client, trace, evidence)
    assert not reason
    assert result == {"decision": "Keep 安", "refs": ["book:style_guide", "ch0:text0:seg0"]}
    boundaries = []
    for snapshot in trace.snapshots:
        turn = snapshot["turns"][-1] if snapshot["turns"] else {}
        boundaries.append(
            (
                snapshot["status"],
                turn.get("turn"),
                turn.get("status"),
                tuple(key for key in ("raw_response", "parsed", "evidence_results") if key in turn),
            )
        )
    assert boundaries == [
        ("running", None, None, ()),
        ("running", 1, "requesting", ()),
        ("running", 1, "responded", ("raw_response",)),
        ("running", 1, "responded", ("raw_response", "parsed")),
        ("running", 1, "responded", ("raw_response", "parsed", "evidence_results")),
        ("running", 2, "requesting", ()),
        ("running", 2, "responded", ("raw_response",)),
        ("running", 2, "responded", ("raw_response", "parsed")),
        ("finished", 2, "responded", ("raw_response", "parsed")),
    ]
    first_messages = [
        {"role": "system", "content": "System instruction"},
        {"role": "user", "content": "Review 安"},
    ]
    results = [{"request_id": "style-1", "ok": True, "ref": "book:style_guide"}]
    second_messages = [
        *first_messages,
        {"role": "assistant", "content": json.dumps(REQUEST, ensure_ascii=False)},
        {
            "role": "user",
            "content": "[Evidence tool results (JSON)]\n"
            + json.dumps(results, ensure_ascii=False, indent=2)
            + "\nEvidence rounds are exhausted. The next response must use action=final; do not request more evidence.",
        },
    ]
    assert [call["messages"] for call in client.calls] == [first_messages, second_messages]
    assert [call["operation"] for call in client.calls] == ["review.verify", "review.verify"]
    assert evidence.calls == REQUEST["requests"]
    assert [event["event"] for event in trace.events] == [
        "review_evidence_supplied",
        "review_agent_finished",
    ]


@pytest.mark.parametrize("boundary", range(1, 10))
def test_resume_from_every_durable_boundary_matches_uninterrupted_output(boundary):
    baseline_client, baseline_trace = _client(), MemoryTrace()
    expected = _run(baseline_client, baseline_trace, MemoryEvidence())
    client, trace, evidence = _client(), MemoryTrace(stop_after=boundary), MemoryEvidence()
    with pytest.raises(StopAfterWrite):
        _run(client, trace, evidence)
    trace.stop_after = None
    resumed_client = _client()
    assert _run(resumed_client, trace, evidence) == expected
    assert trace.data == baseline_trace.data
    assert [call["messages"] for call in client.calls + resumed_client.calls] == [
        call["messages"] for call in baseline_client.calls
    ]
    assert evidence.calls == REQUEST["requests"]


@pytest.mark.parametrize("stage", ["review.verify", "review.arbitrate", "autofix.verify"])
@pytest.mark.parametrize("failure", [402, 429, 503, "timeout", "connection"])
def test_provider_interrupt_preserves_evidence_and_retries_only_failed_turn(stage, failure):
    trace, evidence = MemoryTrace(), MemoryEvidence()
    if isinstance(failure, int):
        error = ProviderRequestError(
            provider="default",
            operation=stage,
            error_type=f"http_{failure}",
            status_code=failure,
            reason=f"http_{failure}",
            resumable=True,
        )
    else:
        error = TimeoutError("timed out") if failure == "timeout" else ConnectionError("offline")

    def handler(messages, tier, json_mode):
        if len(messages) == 2:
            return json.dumps(REQUEST)
        raise error

    client = FakeClient(handler=handler)
    with pytest.raises(type(error)) as raised:
        _run(client, trace, evidence, stage=stage)
    assert raised.value is error
    saved = trace.data["replay-test"]
    assert saved["status"] == "running"
    assert saved["turns"][-1]["status"] == "failed"
    assert saved["turns"][-1]["error"]["type"] == type(error).__name__
    assert not any(event["event"] == "review_agent_fallback" for event in trace.events)

    resumed = _client()
    result, reason = _run(resumed, trace, evidence, stage=stage)
    assert reason == ""
    assert result == {"decision": "Keep 安", "refs": ["book:style_guide", "ch0:text0:seg0"]}
    assert len(client.calls) == 2
    assert len(resumed.calls) == 1
    assert resumed.calls[0]["messages"] == client.calls[-1]["messages"]
    assert evidence.calls == REQUEST["requests"]
    assert trace.data["replay-test"]["status"] == "finished"


def test_protocol_fallback_is_saved_and_reused_without_repeating_requests():
    trace, evidence = MemoryTrace(), MemoryEvidence()
    client = FakeClient(handler=lambda *args: '{"action":"final","complete":false}')
    assert _run(client, trace, evidence) == (None, "final_not_complete")
    saved = deepcopy(trace.data)
    assert _run(client, trace, evidence) == (None, "final_not_complete")
    assert trace.data == saved
    assert len(client.calls) == 1
    assert trace.snapshots[-1]["status"] == "fallback"


@pytest.mark.parametrize(
    "payload",
    [
        {"action": "final", "decision": "Keep 安"},
        {"action": "final", "complete": False, "decision": "Keep 安"},
    ],
)
def test_final_requires_explicit_true_completion_marker(payload):
    trace, evidence = MemoryTrace(), MemoryEvidence()
    client = FakeClient(handler=lambda *args: json.dumps(payload, ensure_ascii=False))

    assert _run(client, trace, evidence) == (None, "final_not_complete")


def test_final_accepts_complete_before_canonical_result_fields():
    trace, evidence = MemoryTrace(), MemoryEvidence()
    payload = {"action": "final", "complete": True, "decision": "Keep 安"}
    client = FakeClient(handler=lambda *args: json.dumps(payload, ensure_ascii=False))

    assert _run(client, trace, evidence) == (
        {"decision": "Keep 安", "refs": ["ch0:text0:seg0"]},
        "",
    )


@pytest.mark.parametrize(
    ("evidence_request", "reason"),
    [
        (
            {"request_id": "style-1", "tool": "book_context", "arguments": {"chapter": 1}},
            "duplicate_evidence_request_id",
        ),
        (
            {"request_id": "style-2", "tool": "style_guide", "arguments": {}},
            "duplicate_evidence_request",
        ),
    ],
)
def test_replayed_requests_still_reserve_ids_and_signatures(evidence_request, reason):
    trace, evidence = MemoryTrace(stop_after=5), MemoryEvidence()
    with pytest.raises(StopAfterWrite):
        _run(_client(), trace, evidence, max_rounds=2)
    trace.stop_after = None
    duplicate = {"action": "request_evidence", "requests": [evidence_request], "complete": False}
    client = FakeClient(handler=lambda *args: json.dumps(duplicate))
    assert _run(client, trace, evidence, max_rounds=2) == (None, reason)
    assert evidence.calls == REQUEST["requests"]
    assert len(client.calls) == 1
