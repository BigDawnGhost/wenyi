"""A host controls lookahead, messages, edits and term admission between batches."""

import json
from collections.abc import Generator

import pytest
from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.sdk.batches import iter_batches
from wenyi_core.sdk.prompts import PromptStage, with_prompts
from wenyi_core.sdk.steps import Passage, edit_targets
from wenyi_core.sdk.steps.models import translate_step
from wenyi_core.sdk.tasks import ModelTasks
from wenyi_core.sdk.terms import collect_terms, term_snapshot


def test_stream_is_pull_driven_and_may_stop_before_reading_more():
    consumed = []

    def rows():
        for i in range(4):
            consumed.append(i)
            yield Passage(str(i), "Repeated source")

    batches = iter_batches(rows(), size=2)
    assert not consumed
    assert [row.id for row in next(batches)] == ["0", "1"]
    assert consumed == [0, 1]
    assert isinstance(batches, Generator)
    batches.close()
    assert consumed == [0, 1]
    duplicate = iter_batches([Passage("x", "First"), Passage("x", "Second")], size=1)
    next(duplicate)
    with pytest.raises(ValueError, match="Duplicate"):
        next(duplicate)


def test_edit_prepared_first_request_and_candidate_without_another_prompt():
    raw = FakeClient(lambda *_: '{"translations": ["draft"]}')
    rows = (Passage("s", "Only this."), Passage("other", "Leave alone.", "saved"))
    seen = []

    def prompt(r):
        seen.append(r.passages)
        return [{"role": "user", "content": "Before"}]

    prepared = translate_step(Config(source_lang="en"), client=raw, prompt=prompt).prepare(rows)
    preview = prepared.messages
    preview[0]["content"] = "My new instructions"
    changed = prepared.run(messages=preview)
    assert raw.calls[0]["messages"] == preview and prepared.messages[0]["content"] == "Before"
    assert seen == [(rows[0],)] and changed[1] == rows[1]
    assert edit_targets(changed, {"s": ""})[0].target == ""
    assert changed[0].target == "draft" and rows[0].target is None
    with pytest.raises(ValueError, match="Unknown"):
        edit_targets(changed, {"typo": "unrelated"})


def test_host_controls_when_and_where_to_extract_and_apply_terms():
    calls = []
    config = Config(source_lang="en", target_lang="zh")
    glossary = {"station": "值班站"}
    batch = (Passage("a", "Ada arrives."), Passage("private", "Private unrelated text."))

    def generate(messages, operation, _):
        calls.append(operation)
        if operation == "translation.body":
            return '{"translations":["正式原稿"]}'
        return json.dumps(
            {"terms": [{"source": "Ada", "target": "阿达"}, {"source": "unseen", "target": "错"}]}
        )

    client = FakeClient(generate)
    stages = []

    def record(request):
        stages.append(request.stage)
        return None

    tasks = ModelTasks(config, client=with_prompts(client, {PromptStage.GLOSSARY_EXTRACT: record}))

    def source_extractor(selected, existing):
        assert selected == (batch[0],) and selected[0].target is None
        assert [term.source for term in existing] == ["station"]
        return {"Ada": "阿达"}

    assert collect_terms(batch, source_extractor, only=[], glossary_terms=glossary) == ()
    assert calls == []
    terms = collect_terms(batch, source_extractor, only="a", glossary_terms=glossary)
    assert [t.source for t in terms] == ["Ada"] and "Ada" not in glossary
    assert not calls
    frozen = translate_step(config, client=client, glossary_terms=glossary)
    glossary[terms[0].source] = "艺达"
    assert "Ada → 艺达" not in str(frozen.prepare(batch, only="a").messages)
    current = translate_step(config, client=client, glossary_terms=glossary).prepare(
        batch, only="a"
    )
    assert "Ada → 艺达" in str(current.messages)
    draft = edit_targets(current.run(), {"a": "艺达来了。"})
    assert draft[1].target is None
    assert tasks.extract_glossary(draft, only={"a"}, glossary_terms=glossary)
    assert "艺达来了。" in str(client.calls[-1]["messages"])
    assert "Private unrelated text." not in str(client.calls[-1]["messages"])
    assert calls == ["translation.body", "glossary.extract"]
    assert stages == [PromptStage.GLOSSARY_EXTRACT]
    assert glossary == {"station": "值班站", "Ada": "艺达"}


def test_glossary_snapshot_accepts_mapping_or_repository_iterator():
    initial = term_snapshot({"port": "港口", "boat": "小船"})
    assert [t.source for t in initial] == ["port", "boat"]
    clone = term_snapshot(iter(initial))
    initial[0].aliases.append("seaport")
    assert not clone[0].aliases
    with pytest.raises(ValueError, match="nonblank"):
        term_snapshot({"incomplete": ""})
