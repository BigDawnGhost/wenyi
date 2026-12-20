"""Offline multilingual translation, resource rendering and target-isolation regressions."""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
import zipfile
from itertools import permutations
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner
from wenyi_cli.cli import app
from wenyi_core.config import Config
from wenyi_core.formats.assemble.writer import assemble
from wenyi_core.formats.assemble.writer_common import _epub_lang
from wenyi_core.i18n.languages import (
    honorific_rule,
    normalize_language,
    normalize_source_language,
    profile,
    require_target_language,
    source_profile,
    supported_languages,
    target_profile,
    validate_run_languages,
)
from wenyi_core.i18n.policy.models import PolicyContext
from wenyi_core.i18n.policy.resolver import resolve_policy
from wenyi_core.i18n.prompts import render
from wenyi_core.i18n.resources import read_text
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.pipeline.orchestrator import Orchestrator
from wenyi_core.storage.run_store import translation_run_dir

from tests.fake_llm import routing_handler
from tests.pipeline_fixtures import require_file_storage
from tests.sample_data import write_sample_txt


def test_non_chinese_translation_has_no_chinese_target_instruction():
    system = render("translator_system", src="zh", tgt="en")
    assert "into English" in system
    assert "简体中文" not in system
    assert "按中文" not in system


@pytest.mark.parametrize(
    "tag,target,other",
    [
        ("zh-Hans", "zh", "zh-Hant"),
        ("zh-TW", "zh-Hant", "zh"),
        ("en_US", "en-US", "en-GB"),
        ("en-GB", "en-GB", "en-US"),
    ],
)
def test_language_tags_preserve_script_and_region(tag, target, other):
    assert normalize_language(tag) == normalize_language(target) == target
    assert _epub_lang(tag) == ("zh-Hans" if target == "zh" else target)

    system = render("translator_system", src="ja", tgt=tag)
    expected, alternate = profile(target), profile(other)
    assert expected["target_guidance"] in system
    assert alternate["target_guidance"] not in system
    assert expected["punctuation_rule"] in system
    if target in {"zh", "zh-Hant"}:
        assert alternate["punctuation_rule"] not in system


def test_vietnamese_profile_aliases_and_prompts():
    assert normalize_language("vi") == "vi"
    assert normalize_language("Vietnamese") == "vi"
    assert normalize_language("越南语") == "vi"
    assert normalize_language("vi-VN") == "vi"
    assert normalize_language("Tiếng Việt") == "vi"
    config = Config.from_dict({"language": {"source": "vi_VN", "target": "en"}})
    assert config.source_lang == "vi"
    config = Config.from_dict({"language": {"source": "en", "target": "Vietnamese"}})
    assert config.target_lang == "vi"
    assert _epub_lang("vi") == "vi"
    data = profile("vi")
    assert data["english_name"] == "Vietnamese"
    assert data["label"] == "Vietnamese"
    system = render("translator_system", src="zh", tgt="vi")
    assert "into Vietnamese" in system
    assert "Hán-Việt" in system
    assert "简体中文" not in system


def test_unknown_target_is_rejected_before_work():
    assert normalize_language("not-a-language") == ""
    with pytest.raises(ValueError, match="Unsupported"):
        Config.from_dict({"language": {"target": "not-a-language"}})


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("th", "th"),
        ("THA", "th"),
        ("Thai", "th"),
        ("yue", "yue"),
        ("sr_latn", "sr-Latn"),
        ("es-mx", "es-MX"),
        ("zh-hant-hk", "zh-Hant-HK"),
        ("iw", "he"),
        # Codes for registered languages keep their profiles.
        ("deu", "de"),
        ("cmn", "zh"),
        ("zho-hant", "zh-Hant"),
        ("ja-JP", "ja"),
        ("Japanese", "ja"),
        # Special, malformed and unknown codes are not languages.
        ("und", ""),
        ("mul", ""),
        ("xx", ""),
        ("unknown", ""),
        ("auto", ""),
        ("", ""),
    ],
)
def test_languages_cover_iso_639_without_truncating_tags(raw, expected):
    assert normalize_source_language(raw) == expected
    if expected:
        assert require_target_language(raw) == expected
    else:
        with pytest.raises(ValueError, match="Unsupported target language"):
            require_target_language(raw)


def test_registered_codes_win_over_the_iso_catalog():
    for code in supported_languages():
        assert normalize_source_language(code) == code
        assert source_profile(code) == profile(code)
        assert target_profile(code) == profile(code)
    # Codes are checked before names, so "ak" stays Akan rather than a language named Ak.
    assert normalize_source_language("ak") == "ak"


def test_languages_without_profiles_are_accepted_in_both_directions():
    config = Config.from_dict({"language": {"source": "Thai", "target": "Arabic"}})
    assert config.language_document() == {"source": "th", "target": "ar"}
    plan = config.language_policy()
    assert "translating Thai fiction into Arabic" in render(
        "translator_system", src="th", tgt="ara", plan=plan
    )
    assert "Arabic" in dict(plan.prompt_values)["metadata_guidance"]
    alias = Config(source_lang="th", target_lang="ara")
    assert plan.fingerprint == alias.language_policy().fingerprint
    validate_run_languages({"source_lang": "th", "target_lang": "ar"}, "Thai", "ara")
    with pytest.raises(ValueError, match="does not match"):
        validate_run_languages({"source_lang": "th", "target_lang": "ar"}, "th", "ar-EG")
    with pytest.raises(ValueError, match="(?i)ISO 639"):
        Config.from_dict({"language": {"source": "xx", "target": "zh"}})
    validate_run_languages({"source_lang": "th", "target_lang": "zh"}, "Thai", "zh")
    with pytest.raises(ValueError, match="does not match"):
        validate_run_languages({"source_lang": "th", "target_lang": "zh"}, "lo", "zh")


def test_source_without_profile_uses_generic_guidance_under_its_own_name():
    generic = dict(resolve_policy(PolicyContext("auto", "zh")).prompt_values)
    thai = dict(resolve_policy(PolicyContext("th", "zh")).prompt_values)
    assert thai["src_label"] == thai["source_language"] == "Thai"
    assert thai["lang_guidance"] == generic["lang_guidance"]
    assert "translating Thai " in render("translator_system", src="th", tgt="zh")
    # A region of a registered language keeps that language's source guidance.
    mexican = source_profile("es-MX")
    assert mexican["label"] == "Spanish (es-MX)"
    assert mexican["source_guidance"] == profile("es")["source_guidance"]
    assert source_profile("zh-Hant-HK")["source_guidance"] == profile("zh-Hant")["source_guidance"]
    assert "source_guidance" not in source_profile("sr-Latn")


@pytest.mark.parametrize("genre", ["literary", "academic"])
def test_target_variants_keep_their_identity_and_only_borrow_compatible_writing_rules(genre):
    for tag, parent in (("es-MX", "es"), ("zh-Hant-HK", "zh-Hant")):
        rules = target_profile(tag, genre=genre)
        assert profile(parent, genre=genre)["target_guidance"] in rules["target_guidance"]
        assert tag in rules["target_guidance"]
        assert tag in rules["english_name"]
        assert _epub_lang(tag) == tag
    for tag in ("zh-HK", "zh-Latn", "sr-Latn"):
        plan = resolve_policy(PolicyContext("en", tag, genre=genre))
        values = dict(plan.prompt_values)
        assert tag in values["target_guidance"]
        assert tag in values["metadata_guidance"]
        assert "Simplified Chinese" not in values["lang_guidance"]
        assert plan.export.language_tag == tag
        assert plan.export.target_font is None


@pytest.mark.parametrize("code", ["con", "aux", "prn", "nul"])
def test_reserved_language_codes_are_escaped_only_on_disk(tmp_path, code):
    assert Path(translation_run_dir(str(tmp_path), "book", code)).name == f"_{code}"
    assert _epub_lang(code) == code


def test_detected_language_without_profile_translates_reviews_exports_and_resumes(tmp_path):
    def handler(messages, tier, json_mode):
        system = messages[0]["content"]
        if "language detector" in system:
            return json.dumps({"language": "Thai"})
        if "literary translator" in system:
            assert "Thai" in system
        return routing_handler(messages, tier, json_mode)

    path = tmp_path / "book.txt"
    path.write_text("# บทที่หนึ่ง\n\nประตูเปิดออก\n", encoding="utf-8")
    settings = {
        "language": {"source": "auto", "target": "zh"},
        "paths": {"state_dir": str(tmp_path / "state")},
        "pipeline": {
            "book_understanding": False,
            "review_agent_loop": False,
            "review_fix_loop": False,
            "review_autofix": False,
        },
    }
    client = FakeClient(handler=handler)
    orchestrator = Orchestrator(Config.from_dict(settings), client=client)
    store = require_file_storage(orchestrator.run(str(path)))
    assert store.load_manifest()["source_lang"] == "th"
    assert store.list_events(event_type="language_detected")[-1]["source_lang"] == "th"
    assert store.load_chapter(0).text_segments[0].target is not None
    orchestrator.run_review(str(path))
    for fmt in ("txt", "html", "epub", "docx"):
        output = Path(assemble(store, str(path), out_format=fmt, bilingual=True))
        assert output.name == f"book.zh-bi.{fmt}"
        if fmt in {"txt", "html"}:
            assert "ประตูเปิดออก" in output.read_text(encoding="utf-8")

    calls = len(client.calls)
    settings["language"]["source"] = "th"
    Orchestrator(Config.from_dict(settings), client=client).run(str(path))
    assert len(client.calls) == calls
    settings["language"]["source"] = "lo"
    with pytest.raises(ValueError, match="does not match"):
        Orchestrator(Config.from_dict(settings), client=client).run(str(path))


@pytest.mark.parametrize("target_order", [("zh", "ja"), ("ja", "zh"), ("es", "es-MX")])
def test_book_targets_have_independent_state_and_output(target_order):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        source = root / "book.txt"
        source.write_text("# Chapter one\n\nThe door opened.\n", encoding="utf-8")
        stores = []
        outputs = []
        for target in target_order:
            config = Config.from_dict(
                {
                    "language": {"source": "en", "target": target},
                    "paths": {"state_dir": str(root / "state")},
                    "pipeline": {"book_understanding": False},
                }
            )
            client = FakeClient(handler=routing_handler)
            store = require_file_storage(Orchestrator(config, client=client).prepare(str(source)))
            assert store.load_manifest()["target_lang"] == target
            stores.append(store.run_dir)
            output = assemble(store, str(source), out_format="txt", about_page=False)
            assert output.endswith(f".{target}.txt")
            outputs.append(output)
        assert stores[0] != stores[1]
        assert outputs[0] != outputs[1]
        for target, run_dir in zip(target_order, stores):
            assert translation_run_dir(str(root / "state"), "book", target) == run_dir


@pytest.mark.parametrize(
    "source,target",
    list(permutations(("zh", "en", "ja", "vi"), 2)) + [("vi", "th"), ("th", "ar"), ("en", "es-MX")],
)
def test_direct_translation_polishing_review_and_resume(source, target):
    """Exercise language directions through services, persistence, export and resume; Fake does not
    prove quality.
    """
    translated = {
        "zh": "门打开了。",
        "en": 'The door opened. "Hello!"',
        "ja": "扉が開いた。「こんにちは！」",
        "vi": "Cánh cửa mở ra. “Xin chào!”",
        "th": "ประตูเปิดออก",
        "ar": "انفتح الباب.",
        "es-MX": "Se abrió la puerta.",
    }[target]
    target_label = target_profile(target)["label"]

    def handler(messages, tier, json_mode):
        system, user = messages[0]["content"], messages[-1]["content"]
        n = len(re.findall(r"^\[\d+\]", user, re.MULTILINE))
        if "language detector" in system:
            return json.dumps({"language": "vi-VN"})
        if "pre-translation analyst" in system:
            assert f"Write all human-readable metadata in {target_label}" in system
            assert '"target":' not in system
            assert '"terms":' not in system
            return json.dumps({"style_guide": "Keep the narrator's voice.", "characters": []})
        if "literary translator" in system:
            assert f"into {target_label}" in system
            assert source_profile(source)["label"] in system
            return json.dumps({"translations": [translated] * n})
        if "prose editor" in system:
            assert f"{target_label} prose editor" in system
            return json.dumps({"polished": [translated] * n})
        if "chapter title translator" in system:
            assert f"into {target_label}" in system
            return json.dumps({"titles": [translated] * n})
        if "chapter digest writer" in system or "whole-book synopsis writer" in system:
            assert f"write in {target_label}" in system
            return translated
        if "extractor" in system:
            assert f"actual {target_label} wording" in system
            return '{"terms":[]}'
        return routing_handler(messages, tier, json_mode)

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        path = root / "book.txt"
        original = {
            "zh": "门打开了。",
            "en": "The door opened.",
            "ja": "扉が開いた。",
            "vi": "Cánh cửa mở ra.",
            "th": "ประตูเปิดออก",
        }[source]
        path.write_text(f"# One\n\n{original}\n", encoding="utf-8")
        config = Config.from_dict(
            {
                "language": {"source": "auto" if source == "vi" else source, "target": target},
                "paths": {"state_dir": str(root / "state")},
                "pipeline": {
                    "review_agent_loop": False,
                    "review_fix_loop": False,
                    "review_autofix": False,
                },
            }
        )
        client = FakeClient(handler=handler)
        orchestrator = Orchestrator(config, client=client)
        store = require_file_storage(orchestrator.run(str(path)))
        assert store.load_manifest()["source_lang"] == source
        formal_before = Path(store.chapter_path(0)).read_bytes()
        assert store.load_chapter(0).text_segments[0].target == translated
        reference = store.load_manifest()["language_policies"]["translation"]
        policy = store.read_artifact(reference)
        assert policy is not None
        assert policy["fingerprint"] == config.language_policy().fingerprint
        orchestrator.run_review(str(path))
        stages = {call["stage"] for call in client.calls}
        assert {
            "analysis.style",
            "translation.body",
            "polish.body",
            "synopsis.chapter",
            "glossary.extract",
        } <= stages
        for fmt in ("txt", "markdown", "html", "epub", "docx"):
            for bilingual in (False, True):
                output = Path(
                    assemble(
                        store,
                        str(path),
                        out_format=fmt,
                        bilingual=bilingual,
                    )
                )
                assert f".{target}{'-bi' if bilingual else ''}." in output.name
                assert output.is_file()
                if fmt == "txt":
                    assert translated in output.read_text(encoding="utf-8")
                if fmt == "epub":
                    with zipfile.ZipFile(output) as book:
                        opf = next(name for name in book.namelist() if name.endswith(".opf"))
                        assert (
                            f">{'zh-Hans' if target == 'zh' else target}</"
                            in book.read(opf).decode()
                        )
        explicit = root / "custom.txt"
        assert assemble(store, str(path), str(explicit), out_format="txt") == str(explicit)
        assert Path(store.chapter_path(0)).read_bytes() == formal_before
        assert path.read_text(encoding="utf-8") == f"# One\n\n{original}\n"
        calls_before = len(client.calls)
        orchestrator.run(str(path))
        orchestrator.run_review(str(path))
        assert len(client.calls) == calls_before


@pytest.mark.parametrize("target", (*supported_languages(), "th", "sr-Latn", "es-MX"))
def test_every_profile_renders_all_tasks_without_missing_fields(target):
    root = Path(__file__).resolve().parents[1] / "wenyi_core/i18n/data/tasks"
    paths = sorted(root.glob("*.txt"))
    assert paths
    # Fill only caller inputs. Inferring fixtures from placeholders would hide missing policy rules.
    variables = dict.fromkeys(
        """
        analysis annotation_contexts before_hash book_synopsis candidates_json chapter
        chapter_digest conflict_json context current_target digests glossary issue_ids_json
        issues_json last_index max_evidence_rounds n n_minus_1 nearby_pairs next_source
        numbered_target numbered_titles packet pairs sample segment_ref source style target task
        """.split(),
        "fixture",
    )
    numbered_source = '[0] ${tgt_label} ${genre_source_text} $n {"translations": []}'
    plan = resolve_policy(PolicyContext("en", target))
    for path in paths:
        rendered = render(
            path.stem, src="en", tgt=target, plan=plan, numbered_source=numbered_source, **variables
        )
        assert "$tgt_label" not in rendered, path.name
        if path.stem == "translator_user":
            assert numbered_source in rendered
    for name in (
        "translator_system",
        "polisher_system",
        "title_translator_system",
        "analyzer_system",
        "glossary_extractor_system",
        "chapter_digest_system",
        "book_synopsis_system",
    ):
        rendered = render(name, src="ja", tgt=target)
        if target not in {"zh", "zh-Hant"}:
            assert "简体中文" not in rendered
            assert "中文译" not in rendered


def test_strict_template_and_literal_source_payload():
    with pytest.raises(ValueError, match="missing argument"):
        render("translator_user", src="en", tgt="ja")
    source = '${tgt_label} $n {"translations": []}'
    assert source in render("chapter_digest_user", source=source)
    with pytest.raises(ValueError, match="Unsupported"):
        render("translator_system", src="en", tgt="zz")
    with pytest.raises(ValueError):
        read_text("../config.yaml")


@pytest.mark.parametrize("target", ["zh", "en", "zh-Hant", "ja"])
@pytest.mark.parametrize("root_manifest", ['{"target_lang":"en"}', "{invalid JSON"])
def test_all_targets_ignore_old_root_state(tmp_path, target, root_manifest):
    root = tmp_path / "book"
    root.mkdir()
    manifest = root / "manifest.json"
    manifest.write_text(root_manifest)

    assert translation_run_dir(str(tmp_path), "book", target) == str(root / "targets" / target)
    assert manifest.read_text() == root_manifest
    assert not (root / "targets").exists()


@pytest.mark.parametrize("source,target", [("en", "en"), ("auto", "zh")])
def test_saved_language_direction_must_match(source, target):
    with pytest.raises(ValueError, match="does not match"):
        validate_run_languages({"source_lang": "ja", "target_lang": "en"}, source, target)


@pytest.mark.parametrize("missing", ["source_lang", "target_lang"])
def test_state_requires_explicit_language_fields(missing):
    manifest = {"source_lang": "en", "target_lang": "zh"}
    del manifest[missing]
    with pytest.raises(ValueError, match="missing source_lang or target_lang"):
        validate_run_languages(manifest, "auto", "zh")


@pytest.mark.parametrize("key", ["source_lang", "target_lang"])
@pytest.mark.parametrize("value", [None, "", " ", 1])
def test_state_rejects_invalid_language_fields(key, value):
    manifest = {"source_lang": "en", "target_lang": "zh", key: value}
    with pytest.raises(ValueError, match="missing source_lang or target_lang"):
        validate_run_languages(manifest, "auto", "zh")


def test_language_list_needs_no_api_and_reads_packaged_templates():
    runner = CliRunner()
    with (
        tempfile.TemporaryDirectory() as directory,
        patch("wenyi_cli.commands.context.CommandContext.validate_api_configuration") as validate,
    ):
        config_path = Path(directory) / "config.yaml"
        Config.create_default_file(str(config_path))
        result = runner.invoke(app, ["--config", str(config_path), "languages"])
        assert result.exit_code == 0, result.output
        assert "zh-Hant" in result.output
        assert "en-GB" in result.output
        assert "vi" in result.output
        assert "Vietnamese" in result.output
        assert "ISO 639" in result.output
        validate.assert_not_called()


@pytest.mark.parametrize("command", ["translate", "status", "assemble"])
def test_cli_invalid_yaml_is_a_concise_error(command):
    runner = CliRunner()
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "config.yaml"
        invalid = "language: [\n"
        path.write_text(invalid, encoding="utf-8")
        result = runner.invoke(app, ["--config", str(path), command, "missing.txt"])
        assert result.exit_code == 1, result.output
        assert "Configuration error" in result.output
        assert "Error: 1" not in result.output
        assert "Traceback" not in result.output
        assert path.read_text(encoding="utf-8") == invalid
        logs = Path(directory) / "logs"
        assert set(Path(directory).iterdir()) == {path, logs}
        [diagnostic] = logs.glob("wenyi-cli-*.log")
        assert str(diagnostic) in result.stderr


@pytest.mark.parametrize("target", ["en", "Thai"])
def test_partial_non_chinese_run_resumes_without_retranslating_saved_batch(target):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        source = root / "novel.txt"
        source.write_text("第一段已经完成。\n\n第二段在中断后继续。\n", encoding="utf-8")
        config = Config.from_dict(
            {
                "language": {"source": "zh", "target": target},
                "paths": {"state_dir": str(root / "state")},
                "segment": {"max_tokens_per_batch": 10},
                "pipeline": {"polish": False, "book_understanding": False},
            }
        )
        translated_calls = 0

        def handler(messages, tier, json_mode):
            nonlocal translated_calls
            system = messages[0]["content"]
            if "literary translator" in system:
                translated_calls += 1
                if translated_calls == 2:
                    raise RuntimeError("synthetic interruption")
                return '{"translations":["The first paragraph is complete."]}'
            if "extractor" in system:
                return '{"terms":[]}'
            return routing_handler(messages, tier, json_mode)

        first = Orchestrator(config, client=FakeClient(handler=handler))
        with pytest.raises(RuntimeError, match="synthetic interruption"):
            first.run(str(source))

        def resume_handler(messages, tier, json_mode):
            if "literary translator" in messages[0]["content"]:
                pending = messages[-1]["content"].split(
                    "[Simplified Chinese paragraphs to translate]", 1
                )[1]
                assert "第一段已经完成" not in pending
                assert "第二段" in pending
                return '{"translations":["The second paragraph resumes."]}'
            if "extractor" in messages[0]["content"]:
                return '{"terms":[]}'
            return routing_handler(messages, tier, json_mode)

        if target == "Thai":
            config = Config.model_validate({**config.model_dump(), "target_lang": "tha"})
        resumed = Orchestrator(config, client=FakeClient(handler=resume_handler)).run(str(source))
        assert [s.target for s in resumed.load_chapter(0).text_segments] == [
            "The first paragraph is complete.",
            "The second paragraph resumes.",
        ]


def test_review_rechecks_when_language_resources_change():
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "novel.txt"
        source.write_text("# Start\n\n扉が開いた。\n", encoding="utf-8")
        config = Config.from_dict(
            {
                "language": {"source": "ja", "target": "en"},
                "paths": {"state_dir": str(Path(directory) / "state")},
                "pipeline": {
                    "polish": False,
                    "book_understanding": False,
                    "review_fix_loop": False,
                    "review_agent_loop": False,
                    "review_autofix": False,
                },
            }
        )
        client = FakeClient(handler=routing_handler)
        orchestrator = Orchestrator(config, client=client)
        orchestrator.run(str(source))
        orchestrator.run_review(str(source))
        before = len(client.calls)
        orchestrator.run_review(str(source))
        assert len(client.calls) == before
        with patch(
            "wenyi_core.i18n.policy.resolver.read_text",
            side_effect=lambda path: (
                read_text(path)
                + ("\nCheck omissions carefully." if path == "tasks/reviewer_system.txt" else "")
            ),
        ):
            orchestrator.run_review(str(source))
        assert len(client.calls) > before


class TestModelLanguageDetection(unittest.TestCase):
    def _cfg(self, state: str) -> Config:
        return Config.from_dict(
            {
                "language": {"source": "auto", "target": "zh"},
                "llm": {"preset": "fake"},
                "pipeline": {"book_understanding": False},
                "paths": {"state_dir": state},
            }
        )

    def test_auto_uses_model_detection(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = self._cfg(os.path.join(d, "state"))

            def handler(messages, tier, json_mode):
                if "language detector" in messages[0]["content"]:
                    return json.dumps({"language": "russian"}, ensure_ascii=False)
                return routing_handler(messages, tier, json_mode)

            store = require_file_storage(
                Orchestrator(cfg, client=FakeClient(handler=handler)).prepare(txt)
            )
            self.assertEqual(cfg.source_lang, "ru")
            self.assertEqual(store.load_manifest()["source_lang"], "ru")

    def test_auto_detection_failure_requires_user_source(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = self._cfg(os.path.join(d, "state"))

            def handler(messages, tier, json_mode):
                if "language detector" in messages[0]["content"]:
                    return json.dumps({"language": ""}, ensure_ascii=False)
                return routing_handler(messages, tier, json_mode)

            with pytest.raises(ValueError, match="language.source"):
                Orchestrator(cfg, client=FakeClient(handler=handler)).prepare(txt)

    def test_explicit_same_source_and_target_stops_before_model_calls(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = Config.from_dict(
                {
                    "language": {"source": "ja", "target": "ja-JP"},
                    "llm": {"preset": "fake"},
                    "paths": {"state_dir": os.path.join(d, "state")},
                }
            )
            client = FakeClient(handler=routing_handler)

            with pytest.raises(ValueError, match="Source and target languages are identical .*ja"):
                Orchestrator(cfg, client=client).prepare(txt)

            self.assertEqual(client.calls, [])

    def test_auto_detected_source_matching_target_stops_before_analysis(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = self._cfg(os.path.join(d, "state"))

            def handler(messages, tier, json_mode):
                if "language detector" in messages[0]["content"]:
                    return json.dumps({"language": "chinese"}, ensure_ascii=False)
                raise AssertionError("相同语言不应继续进入分析或翻译")

            with pytest.raises(ValueError, match="Source and target languages are identical .*zh"):
                Orchestrator(cfg, client=FakeClient(handler=handler)).prepare(txt)


class TestLanguageProfile(unittest.TestCase):
    def test_language_pair_requires_stable_honorific_choice(self):
        rule = honorific_rule("ja", "zh")

        self.assertIn("use it consistently for that relationship throughout the book", rule)
        self.assertNotIn("可酌情保留", rule)
