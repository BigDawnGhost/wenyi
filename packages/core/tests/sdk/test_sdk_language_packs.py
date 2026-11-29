"""Named language policies reach actual SDK model calls and native export artifacts."""

import json
from dataclasses import replace
from zipfile import ZipFile

import pytest
from wenyi_core.agents.analyzer import Analyzer
from wenyi_core.agents.title_translator import TitleTranslator
from wenyi_core.assemble.writer import assemble
from wenyi_core.config import Config
from wenyi_core.i18n.languages import honorific_rule, normalize_language, profile
from wenyi_core.i18n.policy.resolver import resolve_policy
from wenyi_core.i18n.prompts import render
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.document import Chapter, Document, Segment
from wenyi_core.sdk.languages import (
    DirectionPolicy,
    ExportLanguage,
    LanguagePack,
    LanguagePolicy,
    LanguageVariant,
    PolicyContext,
    resolve_language_policy,
)
from wenyi_core.sdk.steps import Passage
from wenyi_core.sdk.steps.models import polish_step, translate_step
from wenyi_core.storage.run_store import ExportSnapshotStore


def test_exact_direction_task_and_local_policy_precedence_reaches_the_model():
    policy = DirectionPolicy(
        defaults=LanguagePolicy(
            source_guidance="Keep the original point of view.",
            pair_guidance="Publish under the house honorific convention.",
            punctuation="Default punctuation.",
            style="Default style.",
        ),
        phases={
            "translation": LanguagePolicy(punctuation="Phase punctuation.", style="Phase style.")
        },
        tasks={
            "translator": LanguagePolicy(punctuation="Task punctuation."),
            "translator_system": LanguagePolicy(
                target_guidance="Write tightly.",
                pair_guidance="",
                style="Write in a $literal register.",
            ),
            "polisher": LanguagePolicy(style="Polishing style."),
        },
    )
    directions = {("Japanese", "zh-CN"): policy}
    pack = LanguagePack("Press", directions=directions)
    directions.clear()

    config = Config(source_lang="ja", target_lang="zh")
    replies = {
        "translation.body": {"translations": ["初稿"]},
        "polish.body": {"polished": ["定稿"]},
    }
    fake = FakeClient(handler=lambda _, operation, __: json.dumps(replies[operation]))
    contexts = []

    def local(context):
        contexts.append(context)
        return LanguagePolicy(punctuation="Local punctuation.")

    rows = (Passage("1", "風が止んだ。"),)
    translated = translate_step(config, client=fake, language_pack=pack, policy=local).prepare(rows)
    system = translated.messages[0]["content"]
    for fragment in (
        "Local punctuation.",
        "Keep the original point of view.",
        "Write tightly.",
        "Write in a $literal register.",
        "Write translated content entirely in the target language",
    ):
        assert fragment in system
    assert honorific_rule("ja", "zh") not in system
    assert "under the house honorific convention" not in system
    assert "Task punctuation." not in system
    drafts = translated.run()
    assert drafts[0].target == "初稿"
    assert fake.calls[-1]["messages"] == translated.messages
    assert len(contexts) == 1 and contexts[0].task_groups == ("translator",)

    polished = polish_step(config, client=fake, language_pack=pack).prepare(drafts)
    assert polished.run()[0].target == "定稿"
    system = fake.calls[-1]["messages"][0]["content"]
    assert "Polishing style." in system and "Phase punctuation." in system
    assert "under the house honorific convention" in system
    assert "Write tightly." not in system
    reverse = PolicyContext("zh", "ja")
    assert pack.resolve(reverse) == resolve_policy(reverse)


def test_other_tasks_consume_phase_guidance_and_own_style_on_real_requests():
    direction = PolicyContext("en", "fr")
    pack = LanguagePack(
        "Literary editorial",
        directions={
            ("en", "fr"): DirectionPolicy(
                phases={
                    "analysis": LanguagePolicy(guidance="Keep an eye on unreliable narration."),
                    "review": LanguagePolicy(style="Use short factual findings."),
                },
                tasks={
                    "title_translator": LanguagePolicy(title_rule="Use sentence case in titles."),
                    "title_translator_user": LanguagePolicy(guidance="Keep Roman numerals."),
                    "chapter_digest": LanguagePolicy(digest_length="50 words"),
                    "book_synopsis": LanguagePolicy(synopsis_length="75 words"),
                    "glossary_extractor": LanguagePolicy(
                        term_guidance="Prefer only recurring naval terms."
                    ),
                },
            )
        },
    )
    config = Config(source_lang="en", target_lang="fr")
    replies = {"translation.title": '{"titles":["La mer"]}', "analysis.style": "{}"}
    client = FakeClient(handler=lambda _, operation, __: replies[operation])
    title = resolve_language_policy(
        replace(direction, task_groups=("title_translator",)), language_pack=pack
    )
    assert TitleTranslator(client, config, language_policy=title).translate(["The Sea"], "") == [
        "La mer"
    ]
    system, user = (m["content"] for m in client.calls[-1]["messages"])
    assert "Use sentence case in titles." in system
    assert "Keep Roman numerals." in user
    assert "Use short factual findings." not in system + user

    analysis = pack.resolve(replace(direction, phase="analysis"))
    Analyzer(client, config, language_policy=analysis).analyze("The sea calmed.")
    assert "Keep an eye on unreliable narration." in client.calls[-1]["messages"][0]["content"]
    assert "50 words" in render("chapter_digest_system", tgt="fr", plan=analysis)
    assert "75 words" in render("book_synopsis_system", tgt="fr", plan=analysis)
    reviewer = pack.resolve(replace(direction, phase="review", task_groups=("reviewer",)))
    assert "Use short factual findings." in render("reviewer_system", tgt="fr", plan=reviewer)
    assert "unreliable narration" not in render("reviewer_system", tgt="fr", plan=reviewer)
    glossary = pack.resolve(direction)
    assert "Prefer only recurring naval terms." in render(
        "glossary_extractor_system", tgt="fr", plan=glossary
    )
    assert glossary.task_fingerprint("polisher") == resolve_policy(direction).task_fingerprint(
        "polisher"
    )
    assert glossary.task_fingerprint("title_translator") != resolve_policy(
        direction
    ).task_fingerprint("title_translator")


def test_pack_variant_keeps_actual_labels_separate_from_packaged_execution_bases():
    variants = (
        LanguageVariant("en-AU", base="English", label="Australian English", inherit_rules=True),
        LanguageVariant("sw-KE", base="zh", label="Kenyan Swahili"),
    )
    pack = LanguagePack("Local", variants=variants)
    base = PolicyContext("en", "zh")
    plan = resolve_language_policy(base, source="en_au", target="SW-ke", language_pack=pack)
    assert (plan.context.source, plan.context.target) == ("en-AU", "sw-KE")
    assert (plan.source_profile, plan.target_profile) == ("en", "zh")
    assert pack.resolve(plan.context) == plan
    assert plan.to_dict()["target_base"] == "zh"
    assert normalize_language("sw-KE") == normalize_language("en-AU") == ""
    with pytest.raises(ValueError, match="Unsupported language"):
        Config(source_lang="en-AU", target_lang="sw-KE")
    with pytest.raises(ValueError, match="configured execution bases"):
        resolve_language_policy(PolicyContext("en", "fr"), target="sw-KE", language_pack=pack)
    with pytest.raises(ValueError, match="Unsupported language"):
        resolve_language_policy(base, target="sw-KE")
    with pytest.raises(ValueError, match="cannot replace a packaged identity"):
        LanguageVariant("zh-TW", base="zh", label="Replaced")

    seen = []
    fake = FakeClient(handler=lambda *_: '{"translations":["Bahari ilitulia."]}')

    def prompt(request):
        seen.append((request.source_lang, request.target_lang))
        return request.default_messages()

    step = translate_step(
        Config(source_lang="en", target_lang="zh"),
        client=fake,
        language_pack=pack,
        source="en-AU",
        target="sw-KE",
        prompt=prompt,
    )
    assert step.prepare((Passage("1", "The sea calmed."),)).run()[0].target == "Bahari ilitulia."
    assert seen == [("en-AU", "sw-KE")]
    system = fake.calls[-1]["messages"][0]["content"]
    assert "Australian English" in system and "Kenyan Swahili" in system
    assert profile("en")["source_guidance"] in system
    assert "Chinese" not in system
    assert (
        resolve_language_policy(
            replace(base, phase="export", format="epub"), target="sw-KE", language_pack=pack
        ).export.language_tag
        == "sw-KE"
    )


def test_pack_export_language_and_docx_font_in_rendered_artifacts(tmp_path):
    book = Document(
        title="The Sea",
        source_lang="en",
        target_lang="fr",
        fmt="txt",
        chapters=[Chapter(index=0, segments=[Segment(index=0, source="Sea", target="Mer")])],
    )
    store = ExportSnapshotStore.from_parsed_document(str(tmp_path), book, "irrelevant")
    source = tmp_path / "source.txt"
    source.write_text("Sea", encoding="utf-8")
    style = ExportLanguage(language_tag="fr-CA", about_locale="zh", docx_target_font="Press Serif")
    pack = LanguagePack("Format only", directions={("en", "fr"): DirectionPolicy(export=style)})
    assert pack.resolve(PolicyContext("en", "fr")) == resolve_policy(PolicyContext("en", "fr"))

    for fmt in ("html", "epub", "docx"):
        context = PolicyContext("en", "fr", phase="export", format=fmt)
        plan = pack.resolve(context)
        assert plan.fingerprint != resolve_policy(context).fingerprint
        output = tmp_path / f"published.{fmt}"
        assemble(store, str(source), str(output), fmt, language_policy=plan)
        if fmt == "html":
            assert '<html lang="fr-CA">' in output.read_text(encoding="utf-8")
        else:
            with ZipFile(output) as archive:
                if fmt == "epub":
                    opf = next(name for name in archive.namelist() if name.endswith(".opf"))
                    assert b">fr-CA</" in archive.read(opf)
                    about = next(name for name in archive.namelist() if "trans-novel-about" in name)
                    assert "关于".encode() in archive.read(about)
                else:
                    assert b'w:ascii="Press Serif"' in archive.read("word/document.xml")

    variant = LanguagePack(
        "Edition identity", variants=(LanguageVariant("fr-CA", base="fr", label="Canadian French"),)
    )
    edition = tmp_path / "edition.epub"
    plan = resolve_language_policy(
        PolicyContext("en", "fr", phase="export", format="epub"),
        target="fr-CA",
        language_pack=variant,
    )
    assemble(store, str(source), str(edition), "epub", language_policy=plan)
    with ZipFile(edition) as archive:
        opf = next(name for name in archive.namelist() if name.endswith(".opf"))
        assert b"The Sea-wenyi-fr-ca" in archive.read(opf)
        assert b">fr-CA</" in archive.read(opf)

    invalid = PolicyContext("en", "fr", phase="export", format="docx", backend="babeldoc")
    with pytest.raises(ValueError, match="requires the native DOCX writer"):
        pack.resolve(invalid)
    chinese = PolicyContext("en", "zh", phase="export", format="docx")
    no_font = LanguagePack(
        "Use source fonts",
        directions={("en", "zh"): DirectionPolicy(export=ExportLanguage(docx_target_font=""))},
    )
    assert resolve_policy(chinese).export.target_font
    assert no_font.resolve(chinese).export.target_font is None


def test_pack_validation_and_empty_pack_defaults():
    with pytest.raises(ValueError, match="Unknown language pack prompt task"):
        DirectionPolicy(tasks={"no_such_task": LanguagePolicy()})
    with pytest.raises(ValueError, match="Unsupported language"):
        LanguagePack("Missing variant", directions={("en", "sw-KE"): DirectionPolicy()})
    with pytest.raises(ValueError, match="language tag"):
        ExportLanguage(language_tag='fr"')
    assert LanguagePack("Use packaged defaults").resolve(PolicyContext("ja", "zh")).to_dict() == (
        resolve_policy(PolicyContext("ja", "zh")).to_dict()
    )
