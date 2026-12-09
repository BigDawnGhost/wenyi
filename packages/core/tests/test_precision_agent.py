"""Precision retries share a structural budget without changing model output limits."""

import json
from dataclasses import replace

import pytest
from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.llm.retrying import ProviderRequestError, TruncatedResponseError
from wenyi_core.models.glossary import GlossaryTerm
from wenyi_core.steps.agents.precision import PrecisionAgent, PrecisionError, PrecisionInputs


def inputs(*sources, allow_empty=False):
    return PrecisionInputs(
        tuple(sources),
        (),
        "prior",
        "style",
        "synopsis",
        "digest",
        [[] for _ in sources],
        "lookahead",
        allow_empty,
    )


def agent(response=None, handler=None, retry_limit=2):
    config = Config.from_dict(
        {
            "language": {"source": "en", "target": "zh"},
            "llm": {"preset": "fake"},
            "pipeline": {
                "translation_mode": "three_draft_synthesis",
                "align_retry_limit": retry_limit,
            },
        }
    )
    client = FakeClient(handler=handler or (lambda *_: json.dumps(response)))
    return PrecisionAgent(client, config), client


def test_synthesis_sees_all_distinct_drafts_source_and_context_without_output_hint():
    worker, client = agent({"translations": ["综合稿"]})
    packet = inputs("original")
    for _ in range(3):
        worker.translate(packet)
    assert worker.synthesize(packet, [["甲稿"], ["乙稿"], ["丙稿"]]) == ["综合稿"]
    assert len(client.calls) == 4
    assert all(call["max_tokens"] is None for call in client.calls)
    assert all(call["messages"][:2] == client.calls[0]["messages"][:2] for call in client.calls)
    assert [call["operation"] for call in client.calls] == ["translation.body"] * 3 + [
        "polish.body"
    ]
    task = json.loads(client.calls[-1]["messages"][-1]["content"].split("Task (JSON):\n")[1])
    assert task["drafts"] == [["甲稿"], ["乙稿"], ["丙稿"]]
    assert "original" in client.calls[-1]["messages"][1]["content"]
    assert all(
        message["role"] != "assistant" for call in client.calls for message in call["messages"]
    )
    assert "甲稿" not in str(client.calls[0]["messages"])


def test_duplicate_draws_are_not_multiple_votes():
    worker, client = agent({"translations": ["润色稿"]})
    worker.synthesize(inputs("source"), [["初稿"], ["初稿"], ["初稿"]])
    task = json.loads(client.calls[0]["messages"][-1]["content"].split("Task (JSON):\n")[1])
    assert task["drafts"] == [["初稿"]]


@pytest.mark.parametrize(
    "response", [{}, [], {"translations": []}, {"translations": [3]}, {"translations": [""]}]
)
@pytest.mark.parametrize("stage", ["translate", "synthesize"])
@pytest.mark.parametrize("retry_limit", [0, 2])
def test_invalid_output_exhausts_shared_retry_limit(response, stage, retry_limit):
    worker, client = agent(response, retry_limit=retry_limit)
    packet = inputs("source")
    with pytest.raises(PrecisionError):
        if stage == "translate":
            worker.translate(packet)
        else:
            worker.synthesize(packet, [["稿"]] * 3)
    assert len(client.calls) == retry_limit + 1
    # Every structural retry quotes the previous reply and restates the contract.
    assert [len(call["messages"]) for call in client.calls] == [
        3 + 2 * index for index in range(retry_limit + 1)
    ]
    for previous, current in zip(client.calls, client.calls[1:]):
        assert current["messages"][: len(previous["messages"])] == previous["messages"]
        assert current["messages"][-2]["role"] == "assistant"
        assert "failed local validation" in current["messages"][-1]["content"]
        assert "exactly 1 strings" in current["messages"][-1]["content"]


@pytest.mark.parametrize("stage", ["translate", "synthesize"])
@pytest.mark.parametrize("failure", ["count", "type", "blank", "json", "truncated"])
def test_invalid_output_retries_full_request_and_recovers(stage, failure):
    attempts = 0

    def respond(*_):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            if failure == "truncated":
                raise TruncatedResponseError("provider output ended")
            if failure == "json":
                return "not JSON"
            targets = {
                "count": ["标题\n\n正文"],
                "type": ["标题", 3],
                "blank": ["标题", ""],
            }[failure]
            return json.dumps({"translations": targets})
        return json.dumps({"translations": ["标题", "正文"]})

    worker, client = agent(handler=respond)
    packet = inputs("Title", "Body")
    if stage == "translate":
        assert worker.translate(packet) == ["标题", "正文"]
    else:
        assert worker.synthesize(packet, [["标题", "正文"]] * 3) == ["标题", "正文"]
    assert len(client.calls) == 2
    operation = "translation.body" if stage == "translate" else "polish.body"
    assert [call["operation"] for call in client.calls] == [operation] * 2
    if failure == "truncated":
        # Feedback cannot raise an output cap, so truncation retries the identical request.
        assert client.calls[1]["messages"] == client.calls[0]["messages"]
    else:
        assert client.calls[1]["messages"][:3] == client.calls[0]["messages"]
        assert client.calls[1]["messages"][-2]["role"] == "assistant"
        correction = client.calls[1]["messages"][-1]
        assert correction["role"] == "user"
        assert "failed local validation" in correction["content"]
        assert "exactly 2 strings" in correction["content"]
    assert all(call["max_tokens"] is None for call in client.calls)
    assert '"sources": ["Title", "Body"]' in client.calls[-1]["messages"][1]["content"]


def test_merged_segments_retry_quotes_the_rejection_and_recovers():
    attempts = 0

    def respond(*_):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return json.dumps({"translations": ["第一段。\n\n第二段。"]})
        return json.dumps({"translations": ["第一段。", "第二段。"]})

    worker, client = agent(handler=respond)
    assert worker.translate(inputs("First.", "Second.")) == ["第一段。", "第二段。"]
    assert len(client.calls) == 2
    rejected = json.dumps({"translations": ["第一段。\n\n第二段。"]})
    assert client.calls[1]["messages"][-2] == {"role": "assistant", "content": rejected}
    assert "expected 2, got 1" in client.calls[1]["messages"][-1]["content"]


def test_bare_translation_array_is_accepted_like_standard_translation():
    worker, client = agent(["甲", "乙"])
    assert worker.translate(inputs("one", "two")) == ["甲", "乙"]
    assert worker.synthesize(inputs("one", "two"), [["甲", "乙"]] * 3) == ["甲", "乙"]


def test_missing_translations_array_reports_shape_not_count():
    worker, client = agent({"result": ["译文"]})
    with pytest.raises(PrecisionError, match="translations array"):
        worker.translate(inputs("source"))
    assert len(client.calls) == 3


def test_count_mismatch_reports_expected_and_actual():
    worker, client = agent({"translations": ["一", "二", "三"]})
    with pytest.raises(PrecisionError, match="expected 2, got 3"):
        worker.translate(inputs("one", "two"))
    assert len(client.calls) == 3


@pytest.mark.parametrize("status", [401, 429, 500])
def test_provider_failures_do_not_start_another_retry_loop(status):
    error = ProviderRequestError(
        provider="fake",
        operation="translation.body",
        error_type="http_error",
        status_code=status,
        reason=f"http_{status}" if status != 401 else None,
        resumable=status != 401,
    )

    def fail(*_):
        raise error

    worker, client = agent(handler=fail)
    with pytest.raises(ProviderRequestError) as caught:
        worker.translate(inputs("source"))
    assert caught.value is error
    assert len(client.calls) == 1


@pytest.mark.parametrize("requested", [False, True])
def test_recording_failures_do_not_retry_or_duplicate_paid_calls(requested):
    worker, client = agent({"translations": ["译文"]})
    error = OSError("record storage unavailable")

    def recorder(operation, messages, invoke, validate):
        if requested:
            validate(invoke())
        raise error

    worker._recorder = recorder
    with pytest.raises(OSError) as caught:
        worker.translate(inputs("source"))
    assert caught.value is error
    assert len(client.calls) == int(requested)


def test_interruption_is_not_retried():
    def interrupt(*_):
        raise KeyboardInterrupt

    worker, client = agent(handler=interrupt)
    with pytest.raises(KeyboardInterrupt):
        worker.translate(inputs("source"))
    assert len(client.calls) == 1


def test_invalid_input_drafts_do_not_trigger_model_retries():
    worker, client = agent({"translations": ["稿"]})
    with pytest.raises(PrecisionError):
        worker.synthesize(inputs("source"), [["稿"], [], ["稿"]])
    assert not client.calls


def test_truncation_does_not_add_a_small_budget_or_split_context():
    def truncated(*_):
        raise TruncatedResponseError("provider output ended")

    worker, client = agent(handler=truncated)
    with pytest.raises(PrecisionError, match="truncated"):
        worker.translate(inputs("one", "two"))
    assert len(client.calls) == 3
    assert all(call["max_tokens"] is None for call in client.calls)
    assert all(
        '"sources": ["one", "two"]' in call["messages"][1]["content"] for call in client.calls
    )


def test_protected_positions_and_intentional_blank_targets():
    worker, client = agent({"translations": ["", "123"]})
    packet = inputs("OCR", "123", allow_empty=True)
    assert worker.translate(packet) == ["", "123"]
    assert worker.synthesize(packet, [["", "123"]] * 3) == ["", "123"]
    assert worker.translate(inputs("123", "---")) == ["123", "---"]
    assert len(client.calls) == 2


@pytest.mark.parametrize("allow_empty", [False, True])
@pytest.mark.parametrize(
    ("source", "generated"),
    [
        ("10\u2005\u20059\u2005\u20058", "10 9 8"),
        ("10\u2005\u20059\u2005\u20058", ""),
        ("123", "一二三"),
        ("---", "separator"),
        ("\t\u2005\n", "added text"),
        ("", "added text"),
    ],
)
def test_protected_outputs_use_source_in_drafts_and_synthesis(source, generated, allow_empty):
    worker, client = agent({"translations": ["译文", generated]})
    packet = inputs("source", source, allow_empty=allow_empty)
    assert worker.translate(packet) == ["译文", source]
    drafts = [["甲稿", generated], ["乙稿", "changed"], ["丙稿", ""]]
    assert worker.synthesize(packet, drafts) == ["译文", source]
    task = json.loads(client.calls[-1]["messages"][-1]["content"].split("Task (JSON):\n")[1])
    assert task["drafts"] == [["甲稿", source], ["乙稿", source], ["丙稿", source]]
    assert drafts == [["甲稿", generated], ["乙稿", "changed"], ["丙稿", ""]]
    assert len(client.calls) == 2


@pytest.mark.parametrize("targets", [["译文"], ["译文", "123", "extra"], ["译文", None]])
def test_protected_outputs_still_require_matching_count_and_string_types(targets):
    worker, client = agent({"translations": targets})
    with pytest.raises(PrecisionError):
        worker.translate(inputs("source", "123"))
    assert len(client.calls) == 3


def test_book_prefix_is_stable_before_batch_context():
    worker, client = agent({"translations": ["二"]})
    packet = inputs("two")
    worker.translate(packet)
    worker.translate(replace(packet, context="new context", chapter_digest="next chapter"))
    first, second = [call["messages"][1]["content"] for call in client.calls]
    assert first.split('"chapter_digest"')[0] == second.split('"chapter_digest"')[0]


def test_synthesis_requires_three_structurally_usable_drafts():
    worker, client = agent({"translations": ["稿"]})
    with pytest.raises(PrecisionError):
        worker.synthesize(inputs("source"), [["稿"]])
    assert not client.calls


ANCHOR_SOURCES = (
    "The driver headed for Ninetieth Street.",
    "We talked about Central Park and the lagoon.",
    "Stradlater looked at me like a madman.",
    "I said I was only interested.",
    "We left the park and drove to Ninetieth Street.",
    "The Edmont Hotel was where I checked in.",
    "It was a very crumby room.",
    "After he left I thought about Jane.",
    "Jane went to B.M. school.",
)

ALIGNED_TARGETS = [
    "司机朝第九十街开去。",
    "我们聊了中央公园和那个潟湖。",
    "斯特拉德莱特像看疯子一样看着我。",
    "我说我只是感兴趣。",
    "我们离开公园，开到了第九十街。",
    "我住进了埃德蒙特旅馆。",
    "房间特别破。",
    "他走后我想起了简。",
    "简在B.M.上学。",
]


def anchored_packet() -> PrecisionInputs:
    terms = (
        GlossaryTerm(source="Ninetieth Street", target="第九十街", type="place"),
        GlossaryTerm(source="Central Park", target="中央公园", type="place"),
        GlossaryTerm(source="Stradlater", target="斯特拉德莱特", type="person"),
        GlossaryTerm(source="Edmont", target="埃德蒙特", type="place"),
        GlossaryTerm(source="Jane", target="简", type="person"),
    )
    return PrecisionInputs(
        ANCHOR_SOURCES,
        terms,
        "prior",
        "style",
        "synopsis",
        "digest",
        [[] for _ in ANCHOR_SOURCES],
        "lookahead",
    )


def test_aligned_reply_keeps_its_glossary_anchors_on_the_same_segments():
    worker, client = agent({"translations": ALIGNED_TARGETS})
    assert worker.translate(anchored_packet()) == ALIGNED_TARGETS
    assert len(client.calls) == 1


def test_reply_shifted_by_one_segment_is_rejected_and_recovers():
    shifted = ALIGNED_TARGETS[1:] + ["下一段的内容。"]
    attempts = 0

    def respond(*_):
        nonlocal attempts
        attempts += 1
        return json.dumps({"translations": shifted if attempts == 1 else ALIGNED_TARGETS})

    worker, client = agent(handler=respond)
    assert worker.translate(anchored_packet()) == ALIGNED_TARGETS
    assert len(client.calls) == 2
    correction = client.calls[1]["messages"][-1]
    assert correction["role"] == "user"
    assert "misaligned by one segment" in correction["content"]
    assert "exactly 9 strings" in correction["content"]


def test_shifted_synthesis_is_rejected_too():
    shifted = ALIGNED_TARGETS[1:] + ["下一段的内容。"]
    attempts = 0

    def respond(*_):
        nonlocal attempts
        attempts += 1
        return json.dumps({"translations": shifted if attempts == 1 else ALIGNED_TARGETS})

    worker, client = agent(handler=respond)
    drafts = [list(ALIGNED_TARGETS)] * 3
    assert worker.synthesize(anchored_packet(), drafts) == ALIGNED_TARGETS
    assert len(client.calls) == 2


def test_shift_detection_stays_quiet_without_glossary_anchors():
    reply = ["乙", "丙", "丁"]
    worker, client = agent({"translations": reply})
    assert worker.translate(inputs("one", "two", "three")) == reply


def test_a_single_missing_anchor_does_not_reject_the_reply():
    drifted = list(ALIGNED_TARGETS)
    drifted[5] = "我找了个地方住下。"
    worker, client = agent({"translations": drifted})
    assert worker.translate(anchored_packet()) == drifted
    assert len(client.calls) == 1


def test_repeated_neighbour_translation_is_rejected_and_recovers():
    duplicated = list(ALIGNED_TARGETS)
    duplicated[0] = duplicated[1]
    attempts = 0

    def respond(*_):
        nonlocal attempts
        attempts += 1
        return json.dumps({"translations": duplicated if attempts == 1 else ALIGNED_TARGETS})

    worker, client = agent(handler=respond)
    assert worker.translate(anchored_packet()) == ALIGNED_TARGETS
    assert len(client.calls) == 2
    correction = client.calls[1]["messages"][-1]
    assert "repeats the next segment's translation" in correction["content"]


def test_short_identical_neighbours_stay_legal():
    reply = ["嗯。", "嗯。"]
    worker, client = agent({"translations": reply})
    assert worker.translate(inputs("Yeah.", "Yes.")) == reply
    assert len(client.calls) == 1
