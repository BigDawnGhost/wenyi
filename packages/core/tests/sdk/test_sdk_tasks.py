"""Exercise the official agents through the standalone SDK boundary, entirely offline."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from wenyi_core.alignment import AlignmentUnit, target_digest
from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.glossary import GlossaryTerm
from wenyi_core.sdk.languages import DirectionPolicy, LanguagePack, LanguagePolicy
from wenyi_core.sdk.prompts import PromptReplacementError, PromptStage, with_prompts
from wenyi_core.sdk.steps import Passage
from wenyi_core.sdk.tasks import ModelTasks, PrecisionError, ReviewOutputError, TitleOutputError


def config(**pipeline):
    return Config.from_dict(
        {"language": {"source": "en"}, "llm": {"preset": "fake"}, "pipeline": pipeline}
    )


def replies(*outputs):
    data = iter(outputs)
    return FakeClient(lambda *_: next(data))


def operations(client):
    return [call["operation"] for call in client.calls]


def test_detects_supported_source_without_rebinding():
    client = replies('{"language":"zh_Hant"}', '{"language":"unsupported"}')
    model = ModelTasks(Config.from_dict({"llm": {"preset": "fake"}}), client=client)
    assert model.detect_source_language("  ") == ""
    source = "阿達轉身走了。" * 200
    assert model.detect_source_language(source) == "zh-Hant"
    assert client.calls[0]["messages"][-1]["content"] == source[:1500]
    assert model.detect_source_language("unclear") == ""
    with pytest.raises(ValueError, match="explicit source language"):
        model.digest_chapter("still unbound")
    assert operations(client) == ["language.detect", "language.detect"]


def test_detect_uses_routed_client_when_no_client_is_supplied():
    # The routed fake returns an empty JSON array for any JSON operation.
    model = ModelTasks(Config.from_dict({"llm": {"preset": "fake"}}))
    assert model.detect_source_language("Some prose.") == ""


def test_chapter_digest_maps_all_source_and_reduces_in_order():
    def handler(messages, operation, json_mode):
        assert operation == "synopsis.chapter"
        assert not json_mode
        user = messages[-1]["content"]
        if "Ordered draft digests" in user:
            assert user.index("开头") < user.index("结尾")
            return " 合并 "
        return "开头" if "Opening" in user else "结尾"

    client = FakeClient(handler)
    model = ModelTasks(config(synopsis_source_tokens=4, book_understanding=False), client=client)
    assert model.digest_chapter(" ") == ""
    assert model.digest_chapter("Opening starts now.\n\nEnding finishes here.") == "合并"
    assert operations(client) == ["synopsis.chapter"] * 3


def test_style_analysis_guidance_and_book_synopsis_use_official_context():
    client = replies(
        '{"tone":"  克制 ", "style_guide":["短句", null], "characters":'
        '[{"source":"Ada","target":"Wrong","reading":"Unused","gender":"female"}], "terms":[{}]}',
        " 阿达离开了。 ",
    )
    bound = config()
    model = ModelTasks(bound, client=client)
    bound.target_lang = "fr"
    analysis = model.analyze_style("Ada left.", chapter_digests=["Ada 离开了。"])
    assert "Ada 离开了。" in client.calls[0]["messages"][-1]["content"]
    assert analysis["characters"] == [{"source": "Ada", "gender": "female"}]
    assert analysis["tone"] == "克制" and analysis["style_guide"] == "短句"
    assert "terms" not in analysis
    assert "Ada, female" in model.style_brief(analysis)
    terms = [GlossaryTerm("Ada", "阿达", type="person", gender="female")]
    guidance = model.style_brief(analysis, glossary_terms=terms)
    assert "Style guide: 短句" in guidance
    assert "阿达" not in guidance
    assert "Characters" not in model.style_brief(analysis, glossary_terms=[])
    assert model.book_synopsis([], style_brief=guidance) == ""
    assert (
        model.book_synopsis(
            ("Ada 离开了。", "Ada 回来了。"), style_brief=guidance, glossary_terms=terms
        )
        == "阿达离开了。"
    )
    assert operations(client) == ["analysis.style", "synopsis.book"]
    request = client.calls[-1]["messages"][-1]["content"]
    assert request.index("Ada 离开了。") < request.index("Ada 回来了。")
    assert '["Ada", "阿达", "person"]' in request
    assert guidance in request
    assert "French" not in client.calls[-1]["messages"][0]["content"]


def test_model_tasks_bind_language_pack_rules_by_phase_and_task():
    pack = LanguagePack(
        "Press",
        directions={
            ("en", "zh"): DirectionPolicy(
                phases={"analysis": LanguagePolicy(guidance="Note significant repetitions.")},
                tasks={
                    "title_translator": LanguagePolicy(title_rule="Use sentence case in titles.")
                },
            )
        },
    )
    client = replies("摘要", '{"titles":["标题"]}')
    model = ModelTasks(config(), client=client, language_pack=pack)
    assert model.digest_chapter("A refrain.") == "摘要"
    assert model.translate_titles(["A refrain"]) == ["标题"]
    digest_system, title_system = [call["messages"][0]["content"] for call in client.calls]
    assert "Note significant repetitions." in digest_system
    assert "Use sentence case in titles." not in digest_system
    assert "Use sentence case in titles." in title_system
    assert "Note significant repetitions." not in title_system


def test_titles_preserve_order_and_blank_results_but_reject_a_short_reply():
    client = replies('{"titles":[" 第二章 ", ""]}', '["only one"]')
    model = ModelTasks(config(), client=client)
    title_terms = [GlossaryTerm("Ada", "阿达")]
    assert model.translate_titles([]) == []
    assert model.translate_titles(("Second", "Ada"), glossary_terms=title_terms) == ["第二章", ""]
    user = client.calls[0]["messages"][-1]["content"]
    assert "Ada → 阿达" in user and "[0] Second\n[1] Ada" in user
    with pytest.raises(TitleOutputError, match="expected 2, got 1"):
        model.translate_titles(["First", "Next"])
    assert operations(client) == ["translation.title"] * 2


def test_glossary_accepts_blank_aligned_pairs_and_caller_terms_without_writes(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    client = replies(
        '{"terms":[42,{"source":"Ada","target":"艾达","reading":"ignored","type":"person"},'
        '{"source":"your brother","target":"哥哥","type":"appellation","scope":"stable"},'
        '{"source":"Context","target":"语境","scope":"contextual"},{"source":"No target"}]}',
        '{"terms":"broken"}',
    )
    model = ModelTasks(config(), client=client)
    known = GlossaryTerm("Ada", "阿达")
    passages = [Passage("b", "Ada\nleft.", "艾达走了。"), Passage("a", "Bo followed.", "")]
    assert model.extract_glossary(passages, glossary_terms=[known]) == [
        GlossaryTerm("Ada", "艾达", type="person")
    ]
    request = client.calls[0]["messages"][-1]["content"]
    assert "Ada → 阿达" in request
    assert "[0] Ada\nleft.\n[1] Bo followed." in request
    assert "[0] 艾达走了。\n[1] " in request
    assert model.extract_glossary(passages) == []
    with pytest.raises(ValueError, match="requires a target"):
        model.extract_glossary([Passage("pending", "Pending.")])
    assert operations(client) == ["glossary.extract"] * 2
    assert known.target == "阿达"
    assert list(tmp_path.iterdir()) == []


def test_precision_one_draft_then_source_aware_synthesis_with_stable_ids():
    client = replies('{"translations":["阿达来了。", "should not replace"]}', '["阿达到了。",""]')
    model = ModelTasks(config(), client=client)
    passages = (Passage("second", "Ada came.", "not context"), Passage("first", "…"))
    draft = model.precision_draft(passages, style="Remain terse")
    assert draft == (replace(passages[0], target="阿达来了。"), replace(passages[1], target="…"))
    alternative = (replace(draft[0], target="艾达来了。"), draft[1])
    result = model.precision_synthesize(passages, [draft, alternative, draft], style="Remain terse")
    assert result == (replace(draft[0], target="阿达到了。"), draft[1])
    assert passages[1].target is None
    assert operations(client) == ["translation.body", "polish.body"]
    draft_request, synthesis = [call["messages"] for call in client.calls]
    assert synthesis[:2] == draft_request[:2]
    assert "Ada came." in synthesis[1]["content"] and "Remain terse" in synthesis[1]["content"]
    assert "not context" not in synthesis[1]["content"]
    assert json.loads(synthesis[-1]["content"].split("Task (JSON):\n")[1])["drafts"] == [
        ["阿达来了。", "…"],
        ["艾达来了。", "…"],
    ]


def test_precision_output_validation_and_input_staleness_before_model_work():
    client = replies('[""]', '[""]', '[""]', "[false]", "[]")
    model = ModelTasks(config(align_retry_limit=1), client=client)
    originals = (Passage("stable", "Ada came."),)
    with pytest.raises(PrecisionError, match="must not be blank"):
        model.precision_draft(originals)
    assert "failed local validation" in client.calls[1]["messages"][-1]["content"]
    draft = model.precision_draft(originals, allow_empty_translations=True)
    assert draft[0].target == ""
    with pytest.raises(PrecisionError, match="requires three initial drafts"):
        model.precision_synthesize(originals, [draft, draft])
    for stale in (replace(draft[0], source="Ada left."), replace(draft[0], id="other")):
        with pytest.raises(PrecisionError, match="IDs and sources"):
            model.precision_synthesize(originals, [draft, (stale,), draft])
    with pytest.raises(ValueError, match="requires a target"):
        model.precision_synthesize(originals, [draft, originals, draft])
    assert operations(client) == ["translation.body"] * 3
    with pytest.raises(PrecisionError, match="count"):
        model.precision_synthesize(originals, [draft] * 3, allow_empty_translations=True)
    assert operations(client)[-2:] == ["polish.body"] * 2
    assert "must be a string" in client.calls[-1]["messages"][-1]["content"]


def test_scan_attaches_authoritative_ids_to_unverified_issue_and_glossary_evidence():
    client = replies(
        '{"complete":true,"reviewed_segments":2,"issues":'
        '[{"index":"1","type":"missing","detail":"Omitted","suggestion":"Add"}],'
        '"glossary_alerts":[{"index":1,"note_id":0,"detail":"Check established name"}]}'
    )
    model = ModelTasks(config(), client=client)
    passages = [Passage("99", "Opening.", "开头。"), Passage("07", "Ada left.", "")]
    terms = [GlossaryTerm("Ada", "阿达", note="Use her name, not her title.")]
    objects = [
        [],
        [{"target_key": "image", "source": "caption", "marker": "obj", "source_offset": "0"}],
    ]
    result = model.scan_chunk(passages, glossary_terms=terms, object_contexts=objects)
    assert result.issues == (
        {
            "index": 1,
            "passage_id": "07",
            "type": "missing",
            "detail": "Omitted",
            "suggestion": "Add",
        },
    )
    assert result.glossary_alerts[0]["passage_id"] == "07"
    assert result.glossary_alerts[0]["note"] == terms[0].note
    assert not result.repaired
    passages[1] = replace(passages[1], target="NEVER CHANGE SCAN EVIDENCE")
    issue = result.issues[0]
    assert result.passages[issue["index"]] == Passage("07", "Ada left.", "")
    request = client.calls[0]["messages"][-1]["content"]
    assert "[1] Source: Ada left.\n    Translation: " in request
    assert '"target_key": "image"' in request
    assert operations(client) == ["review.scan"]


@pytest.mark.parametrize(
    "response,reason",
    [
        ('{"complete":true,"reviewed_segments":0,"issues":[]}', "reviewed_segments_mismatch"),
        (
            '{"complete":true,"reviewed_segments":1,"issues":'
            '[{"index":1,"type":"missing","detail":"Omitted","suggestion":"Add"}]}',
            "invalid_issue_index",
        ),
        (
            '{"complete":true,"reviewed_segments":1,"issues":[],'
            '"glossary_alerts":[{"index":0,"note_id":0,"detail":"unattributed"}]}',
            "invalid_glossary_alert",
        ),
    ],
)
def test_scan_rejects_invalid_receipt_or_evidence(response, reason):
    client = replies(response)
    model = ModelTasks(config(), client=client)
    paragraph = Passage("p", "Text.", "")
    with pytest.raises(ValueError, match="requires a target"):
        model.scan_chunk([replace(paragraph, target=None)])
    with pytest.raises(ValueError, match="Duplicate passage"):
        model.scan_chunk([paragraph, paragraph])
    with pytest.raises(ValueError, match="Annotation context count"):
        model.scan_chunk([paragraph], object_contexts=[])
    assert model.scan_chunk([]).passages == ()
    assert not client.calls
    with pytest.raises(ReviewOutputError, match=reason):
        model.scan_chunk([paragraph])
    assert operations(client) == ["review.scan"]


def test_annotation_alignment_uses_exact_target_evidence_and_preserves_unit_order():
    response = '{"target_quote":"阿达","context":"阿达来了"}'
    client = replies(response, response)
    model = ModelTasks(config(), client=client)
    unit = AlignmentUnit(
        "b",
        "Ada came.",
        "阿达来了。",
        ({"id": "name", "mode": "range", "source_start": 0, "source_end": 3},),
    )
    edited = replace(unit, unit_id="a", target="她来了。")
    aligned, unresolved = model.align_annotations((unit, edited))
    assert aligned.unit_id == "b" and aligned.target_digest == target_digest(unit.target)
    assert aligned.placements[0]["target_start"] == 0
    assert aligned.placements[0]["target_end"] == 2
    assert unresolved.unit_id == "a" and unresolved.has_unresolved
    assert unresolved.target_digest == target_digest(edited.target) != aligned.target_digest
    assert unresolved.placements[0]["target_start"] is None
    assert operations(client) == ["annotation.align"] * 2


def test_prompt_aware_client_replaces_model_messages_without_hiding_hook_errors():
    def replacement(request):
        assert request.operation == "language.detect"
        return [{"role": "user", "content": "USE MY SAMPLE"}]

    def broken(_request):
        raise RuntimeError("developer error")

    raw = replies('{"language":"en"}')
    wrapped = with_prompts(
        raw, {PromptStage.LANGUAGE_DETECT: replacement, PromptStage.ANNOTATION_ALIGN_RANGE: broken}
    )
    model = ModelTasks(config(), client=wrapped)
    assert model.detect_source_language("Official sample") == "en"
    assert raw.calls[0]["messages"] == [{"role": "user", "content": "USE MY SAMPLE"}]
    unit = AlignmentUnit(
        "p",
        "Ada came.",
        "阿达来了。",
        ({"id": "name", "mode": "range", "source_start": 0, "source_end": 3},),
    )
    with pytest.raises(PromptReplacementError):
        model.align_annotations([unit])
    assert operations(raw) == ["language.detect"]
