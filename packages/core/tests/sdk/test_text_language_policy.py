"""SDK rule replacements reach real prompts without changing other language-policy consumers."""

import json
from dataclasses import FrozenInstanceError, replace
from typing import cast

import pytest
from wenyi_core.agents.polisher import Polisher
from wenyi_core.agents.translator import Translator
from wenyi_core.config import Config
from wenyi_core.i18n.languages import honorific_rule, profile
from wenyi_core.i18n.policy.resolver import resolve_policy
from wenyi_core.i18n.prompts import render
from wenyi_core.i18n.resources import read_text
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.sdk.languages import LanguagePolicy, PolicyContext, resolve_language_policy


def test_bound_policies_replace_actual_translation_and_source_aware_polish_prompts():
    config = Config(source_lang="ja", target_lang="zh")
    context = PolicyContext("ja", "zh")
    default = resolve_policy(context)
    book_plan = config.language_policy()
    replies = {
        "translation.body": {"translations": ["初稿"]},
        "polish.body": {"polished": ["定稿"]},
    }
    client = FakeClient(handler=lambda _, operation, __: json.dumps(replies[operation]))
    translators, polishers, plans = [], [], []
    policies = [
        LanguagePolicy(
            source_guidance="Retain source emphasis ${genre_prose_kind}.",
            target_guidance="Write short target sentences.",
            pair_guidance="Use the nickname Captain instead.",
            punctuation="Punctuate with dashes.",
        ),
        LanguagePolicy(
            source_guidance="Keep changes of speaker explicit.",
            target_guidance="Use understated prose.",
            pair_guidance="Use the nickname Chief instead.",
            punctuation="Use commas for short pauses.",
        ),
    ]
    for policy in policies:
        plan = resolve_language_policy(context, policy=policy)
        translators.append(Translator(client, config, language_policy=plan))
        polishers.append(Polisher(client, config, language_policy=plan))
        plans.append(plan)

    for i in (0, 1, 0):
        assert translators[i].translate_batch(["艦長が来た。"]) == ["初稿"]
        assert polishers[i].polish_pairs(["艦長が来た。"], ["初稿"]) == ["定稿"]
        for call in client.calls[-2:]:
            prompt = call["messages"][0]["content"]
            for field in ("source_guidance", "target_guidance", "pair_guidance", "punctuation"):
                assert prompt.count(getattr(policies[i], field)) == 1
                assert getattr(policies[1 - i], field) not in prompt
            assert honorific_rule("ja", "zh") not in prompt
            assert profile("ja")["source_guidance"] not in prompt
            assert profile("zh")["target_guidance"] not in prompt
            assert profile("zh")["punctuation_rule"] not in prompt
            assert read_text("shared/target_language.txt").strip() in prompt
        polish_user = client.calls[-1]["messages"][1]["content"]
        assert "Source: 艦長が来た。\n    Translation: 初稿" in polish_user

    a, b = plans
    assert a.fingerprint != b.fingerprint
    assert a.semantic_fingerprint != b.semantic_fingerprint
    assert a.task_fingerprint("translator") != b.task_fingerprint("translator")
    assert a.task_fingerprint("polisher") != b.task_fingerprint("polisher")
    assert a.resources == b.resources == default.resources
    assert a.selection("prompt.language_rules").origins == (
        *default.selection("prompt.language_rules").origins,
        "sdk",
    )
    assert config.language_policy() == book_plan
    assert resolve_policy(context) == default
    assert resolve_language_policy(context, policy=LanguagePolicy()) == default


def test_explicit_target_and_punctuation_identical_to_the_defaults_are_a_noop():
    context = PolicyContext("ja", "zh")
    target = profile("zh")
    policy = LanguagePolicy(
        target_guidance=target["target_guidance"], punctuation=target["punctuation_rule"]
    )
    assert resolve_language_policy(context, policy=policy) == resolve_policy(context)


@pytest.mark.parametrize("task", ["translator_system", "polisher_system"])
def test_empty_removes_editable_rules_but_keeps_shared_contract(task):
    context = PolicyContext("ja", "zh")
    default = resolve_policy(context)
    plan = resolve_language_policy(context, policy=LanguagePolicy("", "", "", ""))
    text = render(task, src="ja", tgt="zh", plan=plan)
    assert text != render(task, src="ja", tgt="zh", plan=default)
    assert plan.task_fingerprint(task) != default.task_fingerprint(task)
    for line in (
        honorific_rule("ja", "zh"),
        profile("ja")["source_guidance"],
        profile("zh")["target_guidance"],
        profile("zh")["punctuation_rule"],
    ):
        assert line not in text
    assert read_text("shared/target_language.txt").strip() in text
    assert "Return only" in text


def test_explicit_source_reaches_polisher_without_importing_inherited_pair():
    context = PolicyContext("ja", "zh")
    plan = resolve_language_policy(
        context, policy=LanguagePolicy(source_guidance="Use source tone.")
    )
    translation = render("translator_system", src="ja", tgt="zh", plan=plan)
    polish = render("polisher_system", src="ja", tgt="zh", plan=plan)
    pair = honorific_rule("ja", "zh")
    assert "Use source tone." in translation and "Use source tone." in polish
    assert pair in translation and pair not in polish
    target = profile("zh")["target_guidance"]
    assert target in translation and target in polish


def test_duplicate_explicit_guidance_is_emitted_once_and_pair_is_replaced():
    guidance = "Address all ship captains as Skipper."
    context = PolicyContext("ja", "zh")
    language_policy = LanguagePolicy(source_guidance=guidance, pair_guidance=guidance)
    plan = resolve_language_policy(context, policy=language_policy)
    for task in ("translator_system", "polisher_system"):
        rendered = render(task, src="ja", tgt="zh", plan=plan)
        assert rendered.count(guidance) == 1
        assert honorific_rule("ja", "zh") not in rendered


def test_fingerprints_bind_the_replacement_not_shadowed_builtin_rules(monkeypatch):
    context = PolicyContext("ja", "zh", task_groups=("translator", "polisher"))
    policy = LanguagePolicy(pair_guidance="Follow the house address convention.")
    builtin = resolve_policy(context)
    original = resolve_language_policy(context, policy=policy)

    monkeypatch.setattr(
        "wenyi_core.i18n.policy.resolver.honorific_rule", lambda *_: "A revised address rule."
    )
    revised = resolve_language_policy(context, policy=policy)
    assert original.fingerprint == revised.fingerprint
    assert original.semantic_fingerprint == revised.semantic_fingerprint
    assert original.task_fingerprint("translator") == revised.task_fingerprint("translator")
    assert resolve_policy(context).fingerprint != builtin.fingerprint


def test_unrelated_templates_and_phases_keep_their_builtin_rules():
    policy = LanguagePolicy("custom source", "custom target", "custom pair", "custom punctuation")
    unrelated = ("title_translator", "glossary_extractor", "precision")
    context = PolicyContext("ja", "zh", task_groups=("translator", "polisher", *unrelated))
    default = resolve_policy(context)
    plan = resolve_language_policy(context, policy=policy)
    for task in unrelated:
        assert plan.task_fingerprint(task) == default.task_fingerprint(task)
    for task in (
        "title_translator_system",
        "precision_generation_system",
        "polisher_continue_user",
        "review_fixer_system",  # Loaded through the renderer's fallback, not frozen in this plan.
    ):
        assert render(task, src="ja", tgt="zh", plan=plan, n=1, next_source="") == render(
            task, src="ja", tgt="zh", plan=default, n=1, next_source=""
        )

    # Even though the polisher shares a punctuation slot with the translator, it
    # is not customized when the caller only selected the translator.
    only_translator = replace(context, task_groups=("translator",))
    assert render(
        "polisher_system",
        src="ja",
        tgt="zh",
        plan=resolve_language_policy(only_translator, policy=policy),
    ) == render("polisher_system", src="ja", tgt="zh", plan=resolve_policy(only_translator))
    for unrelated_context in (
        replace(context, task_groups=unrelated),
        PolicyContext("ja", "zh", phase="analysis"),
        PolicyContext("ja", "zh", phase="review"),
        PolicyContext("ja", "zh", phase="export", format="docx"),
    ):
        assert resolve_language_policy(unrelated_context, policy=policy) == resolve_policy(
            unrelated_context
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("source_guidance", 123),
        ("target_guidance", []),
        ("pair_guidance", False),
        ("punctuation", b"ASCII"),
    ],
)
def test_language_policy_rejects_non_string_fields(field: str, value: object):
    with pytest.raises(TypeError, match=field):
        LanguagePolicy(**{field: cast(str, value)})


def test_language_policy_is_frozen_and_resolver_rejects_non_policy_arguments():
    policy = LanguagePolicy()
    with pytest.raises(FrozenInstanceError):
        setattr(policy, "punctuation", "")
    with pytest.raises(TypeError, match="policy must supply a LanguagePolicy"):
        resolve_language_policy(PolicyContext("ja", "zh"), policy=cast(LanguagePolicy, {}))
