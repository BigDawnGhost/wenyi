"""Offline coverage of scoped, whole-message replacements for official SDK operations."""

from collections.abc import MutableMapping
from copy import deepcopy
from typing import cast

import pytest
from wenyi_core.agents.annotation_aligner import AnnotationAligner
from wenyi_core.agents.glossary_note import GlossaryNoteAgent, NoteWindow
from wenyi_core.agents.language_detector import detect_language
from wenyi_core.agents.polisher import Polisher
from wenyi_core.agents.precision import PrecisionAgent, PrecisionInputs
from wenyi_core.agents.review_actions import ReviewActionLoop
from wenyi_core.agents.reviewer import Reviewer, ReviewOutputError
from wenyi_core.agents.title_translator import TitleTranslator
from wenyi_core.agents.translator import Translator
from wenyi_core.alignment import AlignmentUnit
from wenyi_core.config import Config
from wenyi_core.llm.limits import RequestCancelled
from wenyi_core.llm.operations import OPERATIONS
from wenyi_core.llm.providers.fake import FakeClient, FakeProvider
from wenyi_core.llm.router import RoutedLLMClient
from wenyi_core.llm.usage import UsageSample
from wenyi_core.models.glossary import GlossaryTerm
from wenyi_core.sdk.prompts import (
    PromptReplacementError,
    PromptRequest,
    PromptStage,
    PromptTurn,
    with_prompts,
    workflow_prompt_namespace,
)
from wenyi_core.sdk.steps.models import polish_step, translate_step


def _config(**pipeline):
    return Config.from_dict(
        {
            "language": {"source": "en", "target": "fr"},
            "llm": {"preset": "fake"},
            "pipeline": pipeline,
        }
    )


def _user(content):
    return [{"role": "user", "content": content}]


def test_complete_replacement_is_scoped_repeatable_and_read_only():
    calls = []

    def title(request: PromptRequest):
        calls.append(request)
        assert request.stage is PromptStage.TRANSLATION_TITLE
        assert request.operation == "translation.title"
        assert request.turn == 0 and request.turn_kind is PromptTurn.INITIAL
        assert request.json_mode is True and request.max_tokens is None
        assert "A title" in request.default_messages[-1]["content"]
        message = cast(MutableMapping[str, str], request.default_messages[0])
        with pytest.raises(TypeError):
            message["content"] = "mutation"
        return _user("Override A")

    def fake(messages, operation, json_mode):
        assert json_mode
        if operation == "language.detect":
            assert messages == _user("Detect this instead")
            return '{"language":"en"}'
        return '["Un titre"]'

    raw = FakeClient(fake)
    mapping = {
        PromptStage.TRANSLATION_TITLE: title,
        PromptStage.LANGUAGE_DETECT: lambda _: _user("Detect this instead"),
    }
    a = with_prompts(raw, mapping)
    mapping.clear()  # The wrapper freezes profile selection.
    b = with_prompts(raw, {PromptStage.TRANSLATION_TITLE: lambda _: _user("Override B")})

    for client in (a, b, a, raw):
        assert TitleTranslator(client, _config()).translate(["A title"], "") == ["Un titre"]
    assert detect_language(a, "An English sample") == "en"
    assert len(calls) == 2
    assert [record["messages"] for record in raw.calls[:3]] == [
        _user("Override A"),
        _user("Override B"),
        _user("Override A"),
    ]
    assert "A title" in raw.calls[3]["messages"][-1]["content"]
    assert {stage.operation for stage in PromptStage} == set(OPERATIONS)


def test_routing_usage_events_and_cancellation_stay_with_underlying_client(monkeypatch):
    config = _config()
    raw = RoutedLLMClient(config.llm)
    sent = []

    def fake(adapter, messages, model, *, json_mode, context):
        sent.append((messages, context.operation, context.profile, model.model, json_mode))
        context.record_usage(UsageSample(prompt_tokens=5, completion_tokens=2, total_tokens=7))
        return '["Bonjour"]'

    monkeypatch.setattr(FakeProvider, "_request", fake)
    a = with_prompts(raw, {PromptStage.TRANSLATION_TITLE: lambda _: _user("A")})
    b = with_prompts(raw, {PromptStage.TRANSLATION_TITLE: lambda _: _user("B")})
    scoped = []
    captured = []
    underlying = []
    a.set_event_sink(lambda event, **_: scoped.append(event))
    raw.set_event_sink(lambda event, **_: underlying.append(event))
    a.validate_credentials(("translation.title",))
    assert a.request_snapshot("translation.title") == raw.request_snapshot("translation.title")

    with a.capture_events(lambda event, **_: captured.append(event)):
        TitleTranslator(a, config).translate(["title"], "")
        TitleTranslator(b, config).translate(["title"], "")
    assert scoped == captured and scoped.count("llm_usage") == 1
    assert underlying.count("llm_usage") == 2
    assert a.usage is b.usage is raw.usage
    assert a.usage_summary() == raw.usage_summary()
    assert sent == [
        (_user("A"), "translation.title", "fake/fake", "fake", True),
        (_user("B"), "translation.title", "fake/fake", "fake", True),
    ]
    a.cancel()
    with pytest.raises(RequestCancelled):
        TitleTranslator(b, config).translate(["title"], "")


def test_note_tool_and_repair_turns_receive_effective_history():
    replies = iter(('{"reads":[{"tool":"read_context","index":1}]}', "bad", '{"updates":[]}'))
    fake = FakeClient(lambda *_: next(replies))
    seen = []

    def replace(request):
        seen.append(request)
        if request.turn_kind is PromptTurn.INITIAL:
            return _user("My entire note prompt")
        if request.turn_kind is PromptTurn.TOOL:
            assert "Second passage" in request.default_messages[-1]["content"]
        else:
            assert "Invalid note response" in request.default_messages[-1]["content"]
        assert request.default_messages[0]["content"] == "My entire note prompt"
        return [*request.default_messages, *_user(f"Follow-up {request.turn}")]

    client = with_prompts(fake, {PromptStage.GLOSSARY_NOTE: replace})
    term = GlossaryTerm(source="Name", target="Nom", type="person")
    window = NoteWindow(0, 0, (("Name appears.", "Nom apparaît."), ("Second passage.", "Suite.")))
    assert GlossaryNoteAgent(client, _config()).update(term, window, [0]).outcome == "no_update"
    assert [(r.turn, r.turn_kind) for r in seen] == [
        (0, PromptTurn.INITIAL),
        (1, PromptTurn.TOOL),
        (2, PromptTurn.REPAIR),
    ]
    assert fake.calls[-1]["messages"][-1] == _user("Follow-up 2")[0]


def test_precision_draft_repair_synthesis_and_normal_translation_share_routes():
    replies = iter(('["Normal"]', '{"translations":[]}', '["Draft"]', '["Synthesized"]'))
    fake = FakeClient(lambda *_: next(replies))
    seen = []

    def replace(request):
        seen.append(request)
        if request.turn_kind is PromptTurn.REPAIR:
            assert request.default_messages[0]["content"] == "Draft request"
            assert "failed local validation" in request.default_messages[-1]["content"]
            return _user("Draft repair")
        return _user("Draft request" if request.stage is PromptStage.PRECISION_DRAFT else "Merge")

    client = with_prompts(
        fake, {PromptStage.PRECISION_DRAFT: replace, PromptStage.PRECISION_SYNTHESIS: replace}
    )
    config = _config(align_retry_limit=1)
    assert Translator(client, config).translate_batch(["Source"]) == ["Normal"]
    precision = PrecisionAgent(client, config)
    inputs = PrecisionInputs(("Source",), (), "", "", "", "", [[]], "")
    assert precision.translate(inputs) == ["Draft"]
    assert precision.synthesize(inputs, [["First"], ["Second"], ["Third"]]) == ["Synthesized"]
    assert [(r.stage, r.turn_kind) for r in seen] == [
        (PromptStage.PRECISION_DRAFT, PromptTurn.INITIAL),
        (PromptStage.PRECISION_DRAFT, PromptTurn.REPAIR),
        (PromptStage.PRECISION_SYNTHESIS, PromptTurn.INITIAL),
    ]
    assert [c["operation"] for c in fake.calls] == ["translation.body"] * 3 + ["polish.body"]
    assert [c["messages"] for c in fake.calls[1:]] == [
        _user("Draft request"),
        _user("Draft repair"),
        _user("Merge"),
    ]


def test_polish_continuation_accepts_one_message_prompt_history():
    answers = iter(('["Draft"]', '{"polished":["Final"]}'))
    fake = FakeClient(lambda *_: next(answers))

    def continued(request):
        assert request.default_messages[0] == _user("Translate now")[0]
        assert request.default_messages[1]["content"] == '["Draft"]'
        return _user("Polish now")

    client = with_prompts(
        fake,
        {
            PromptStage.TRANSLATION_BODY: lambda _: _user("Translate now"),
            PromptStage.POLISH_CONTINUE: continued,
        },
    )
    cfg = _config()
    translator = Translator(client, cfg)
    assert translator.translate_batch(["Source"]) == ["Draft"]
    last_turn = translator.last_batch_turn
    assert last_turn is not None
    assert Polisher(client, cfg).polish_continue(last_turn, n=1) == ["Final"]
    assert fake.calls[-1]["messages"] == _user("Polish now")


class _Trace:
    def __init__(self):
        self.records = {}

    def load(self, agent_id):
        return deepcopy(self.records.get(agent_id))

    def save(self, agent_id, snapshot):
        self.records[agent_id] = deepcopy(snapshot)

    def log_event(self, event, **data):
        pass


class _Evidence:
    def execute(self, request):
        return {"request_id": request["request_id"], "text": "Evidence supplied by Wenyi"}

    def evidence_refs(self, value: object) -> set[str]:
        return set()


@pytest.mark.parametrize(
    "stage", [PromptStage.REVIEW_VERIFY, PromptStage.REVIEW_ARBITRATE, PromptStage.AUTOFIX_VERIFY]
)
def test_review_evidence_turn_and_revisioned_resume(stage):
    trace = _Trace()
    config = _config(review_agent_max_evidence_rounds=2)
    seen = []
    final = '{"action":"final","complete":true,"answer":"verified"}'
    read1 = (
        '{"action":"request_evidence","complete":false,"requests":'
        '[{"request_id":"r1","tool":"lookup","arguments":{"q":"one"}}]}'
    )
    read2 = read1.replace('"r1"', '"r2"').replace('"one"', '"two"')

    def replace(request):
        seen.append(request)
        assert request.stage is stage
        if request.turn:
            assert request.turn_kind is PromptTurn.TOOL
            assert "Evidence supplied by Wenyi" in request.default_messages[-1]["content"]
        if request.turn == 1:
            # Unlike the official prefix, this one deliberately discards the first round.
            return _user("Entire second round")
        if request.turn == 2:
            assert request.default_messages[0]["content"] == "Entire second round"
        return None

    def run(handler, revision="test-v1"):
        client = with_prompts(FakeClient(handler), {stage: replace}, revision=revision)
        return ReviewActionLoop(client, config, _Evidence(), trace).run(
            agent_id="verify",
            system="System",
            user="Original",
            stage=stage.operation,
            allowed_refs=set(),
            validate_final=lambda data, refs: {"answer": data["answer"]},
        )

    replies = iter((read1, read2))

    def interrupted(*_):
        if (reply := next(replies, None)) is None:
            raise RequestCancelled("stop")
        return reply

    with pytest.raises(RequestCancelled):
        run(interrupted)
    assert run(lambda *_: final) == ({"answer": "verified"}, "")
    assert [r.turn for r in seen] == [0, 1, 2, 2]
    assert trace.records["verify"]["turns"][1]["messages"] == _user("Entire second round")
    assert run(lambda *_: final, "test-v2") == ({"answer": "verified"}, "")
    assert seen[-1].turn == 0


def test_recheck_is_distinct_and_replacement_does_not_change_official_parser():
    fake = FakeClient(lambda *_: '{"reviewed_segments":1,"complete":false,"issues":[]}')
    client = with_prompts(fake, {PromptStage.REVIEW_RECHECK: lambda _: _user("Blind recheck")})
    agent = Reviewer(client, _config())
    for recheck in (False, True):
        with pytest.raises(ReviewOutputError, match="completion_marker_missing"):
            agent.review_result(["Source"], ["Target"], recheck=recheck)
    assert fake.calls[-1]["messages"] == _user("Blind recheck")
    assert fake.calls[-1]["operation"] == fake.calls[0]["operation"] == "review.scan"


def test_invalid_replacement_is_explicit_and_does_not_call_provider():
    fake = FakeClient()
    client = with_prompts(fake, {PromptStage.TRANSLATION_TITLE: lambda _: []})
    with pytest.raises(PromptReplacementError, match="nonempty messages"):
        TitleTranslator(client, _config()).translate(["title"], "")
    assert fake.calls == []
    with pytest.raises(ValueError, match="PromptStage"):
        with_prompts(fake, {cast(PromptStage, "translation.title"): lambda _: None})
    with pytest.raises(ValueError, match="do not stack"):
        with_prompts(client, {})


def test_annotation_ranges_use_distinct_stage_and_do_not_hide_callback_errors():
    unit = AlignmentUnit(
        "paragraph",
        "Ada met Bo.",
        "Ada a rencontré Bo.",
        ({"id": "name", "mode": "range", "source_start": 0, "source_end": 3},),
    )
    raw = FakeClient(lambda *_: '{"target_quote":"Ada","context":"Ada a rencontré Bo."}')
    client = with_prompts(raw, {PromptStage.ANNOTATION_ALIGN_RANGE: lambda _: _user("Locate Ada")})
    result = AnnotationAligner(client, _config()).align_unit(unit)
    assert not result.has_unresolved
    assert raw.calls[-1]["messages"] == _user("Locate Ada")
    assert raw.calls[-1]["operation"] == "annotation.align"
    client = with_prompts(raw, {PromptStage.ANNOTATION_ALIGN_RANGE: lambda _: []})
    with pytest.raises(PromptReplacementError, match="annotation.align.range"):
        AnnotationAligner(client, _config()).align_unit(unit)
    assert len(raw.calls) == 1


def test_text_step_preview_rejects_only_overlapping_stages():
    fake = FakeClient()
    client = with_prompts(fake, {PromptStage.TRANSLATION_BODY: lambda _: _user("Overlapping")})
    with pytest.raises(ValueError, match="exact preview"):
        translate_step(_config(), client=client)
    with pytest.raises(ValueError, match="exact preview"):
        translate_step(_config(), client=client, prompt=lambda _: _user("Inner"))
    assert polish_step(_config(), client=client)
    assert translate_step(
        _config(), client=with_prompts(fake, {PromptStage.PRECISION_DRAFT: lambda _: None})
    )


def test_persistent_prompt_namespace_is_revisioned_by_stage():
    raw = FakeClient()

    def profile(revision):
        return with_prompts(raw, {PromptStage.REVIEW_RECHECK: lambda _: None}, revision=revision)

    with pytest.raises(ValueError, match="non-empty prompt revision"):
        workflow_prompt_namespace(profile(None))
    v1 = profile("stable-v1")
    namespace = workflow_prompt_namespace(v1)
    assert namespace == workflow_prompt_namespace(profile("stable-v1"))
    assert namespace != workflow_prompt_namespace(profile("stable-v2"))
    assert namespace != workflow_prompt_namespace(
        with_prompts(raw, {PromptStage.REVIEW_SCAN: lambda _: None}, revision="stable-v1")
    )
    assert workflow_prompt_namespace(raw) is None
