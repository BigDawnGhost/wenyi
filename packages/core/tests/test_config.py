"""Configuration-file creation and loading tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError
from wenyi_core.config import _DEFAULT_CONFIG_YAML, Config
from wenyi_core.llm.registry import provider_spec
from wenyi_core.llm.routing import resolve_routes


def _flatten_defaults(values, prefix=""):
    """Map nested configuration onto ``section.key`` paths to compare it as a flat set."""
    flat = {}
    for key, value in values.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            flat.update(_flatten_defaults(value, f"{path}."))
        else:
            flat[path] = value
    return flat


class TestConfigFileCreation(unittest.TestCase):
    def test_create_default_file_can_be_loaded(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "nested" / "config.yaml"
            created = Config.create_default_file(str(path))
            cfg = Config.load(str(path))

            self.assertTrue(created)
            self.assertTrue(path.is_file())
            self.assertEqual(set(cfg.llm.providers), {"deepseek"})
            self.assertEqual(cfg.llm.providers["deepseek"].kind, "deepseek")
            self.assertEqual(
                resolve_routes(cfg.llm)["translation.body"].endpoint, "https://api.deepseek.com"
            )
            self.assertEqual(
                provider_spec("deepseek").adapter_type().default_api_key_env, "DEEPSEEK_API_KEY"
            )
            self.assertEqual(set(cfg.llm.models), {"deepseek/deepseek-flash"})
            self.assertEqual(
                {route.model for route in cfg.llm.routes.values()}, {"deepseek/deepseek-flash"}
            )
            self.assertTrue(cfg.llm.models["deepseek/deepseek-flash"].options["thinking"])
            for profile in cfg.llm.models.values():
                self.assertEqual(profile.options["reasoning_effort"], "high")
            self.assertFalse(hasattr(cfg.llm, "api_key"))
            generated = path.read_text(encoding="utf-8")
            self.assertIn("# Wenyi configuration", generated)
            self.assertIn("  preset: deepseek", generated)
            self.assertIn("output:\n", generated)
            self.assertTrue(cfg.output.mono)
            self.assertFalse(cfg.output.bilingual)
            self.assertEqual(cfg.output.bilingual_order, "target_first")
            self.assertFalse(cfg.output.bilingual_preserve_source_style)
            self.assertTrue(cfg.output.about_page)
            self.assertNotIn("punctuation_normalize", generated)
            self.assertNotIn("\npunctuation:\n", generated)
            self.assertTrue(cfg.pipeline.review)
            self.assertEqual(cfg.pipeline.align_retry_limit, 2)
            self.assertIn("  align_retry_limit: 2", generated)
            self.assertTrue(cfg.pipeline.polish)
            self.assertTrue(cfg.pipeline.annotation_alignment)
            self.assertEqual(cfg.pipeline.review_concurrency, 4)
            self.assertEqual(cfg.pipeline.review_output_retries, 2)
            self.assertTrue(cfg.pipeline.review_agent_loop)
            self.assertEqual(
                resolve_routes(cfg.llm)["review.verify"].profile, "deepseek/deepseek-flash"
            )
            self.assertEqual(cfg.pipeline.review_agent_max_evidence_rounds, 2)
            self.assertTrue(cfg.pipeline.review_conflict_arbitration)
            self.assertTrue(cfg.pipeline.review_fix_loop)
            self.assertEqual(cfg.pipeline.review_fix_max_rounds, 2)
            self.assertEqual(cfg.pipeline.review_clean_confirmations, 2)
            self.assertTrue(cfg.pipeline.review_autofix)
            self.assertEqual(cfg.pipeline.pdf_backend, "mineru")
            self.assertEqual(cfg.segment.max_tokens_per_batch, 1800)
            self.assertEqual(cfg.segment.max_tokens_per_segment, 1200)
            self.assertIn("max_tokens_per_batch: 1800", generated)
            self.assertIn("max_tokens_per_segment: 1200", generated)
            self.assertNotIn("max_chars_per_batch", generated)
            self.assertEqual(cfg.pipeline.rolling_context_tokens, 512)
            self.assertIn("rolling_context_tokens: 512", generated)
            self.assertNotIn("rolling_context_segments", generated)
            self.assertEqual(cfg.pipeline.synopsis_source_tokens, 8000)
            self.assertEqual(cfg.pipeline.synopsis_reduce_tokens, 12000)
            self.assertIn("synopsis_source_tokens: 8000", generated)
            self.assertIn("synopsis_reduce_tokens: 12000", generated)
            self.assertNotIn("glossary_scope", generated)
            self.assertNotIn("glossary_scope", cfg.pipeline.model_dump())

    def test_removed_glossary_scope_is_rejected(self):
        for scope in ("chapter", "full", None):
            with self.subTest(scope=scope):
                with pytest.raises(ValidationError, match="glossary_scope"):
                    Config.from_dict({"pipeline": {"glossary_scope": scope}})

    def test_removed_segment_char_keys_are_rejected(self):
        with self.assertRaises(Exception):
            Config.from_dict({"segment": {"max_chars_per_batch": 99}})

    def test_rolling_context_tokens_accept_zero_and_reject_negative_budgets(self):
        cfg = Config.from_dict({"pipeline": {"rolling_context_tokens": 0}})
        self.assertEqual(cfg.pipeline.rolling_context_tokens, 0)
        with pytest.raises(ValidationError, match="rolling_context_tokens"):
            Config.from_dict({"pipeline": {"rolling_context_tokens": -1}})

    def test_synopsis_token_budgets_load_from_yaml(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "config.yaml"
            path.write_text(
                "pipeline:\n  synopsis_source_tokens: 16000\n  synopsis_reduce_tokens: 24000\n",
                encoding="utf-8",
            )
            cfg = Config.load(str(path))
        self.assertEqual(cfg.pipeline.synopsis_source_tokens, 16000)
        self.assertEqual(cfg.pipeline.synopsis_reduce_tokens, 24000)
        self.assertEqual(cfg.pipeline.prescan_concurrency, 4)

    def test_synopsis_token_budgets_require_positive_integers(self):
        for key in ("synopsis_source_tokens", "synopsis_reduce_tokens"):
            for value in (0, -1, 1.5, "invalid", None):
                with self.subTest(key=key, value=value):
                    with pytest.raises(ValidationError, match=key):
                        Config.from_dict({"pipeline": {key: value}})
            cfg = Config.from_dict({"pipeline": {key: 1}})
            self.assertEqual(getattr(cfg.pipeline, key), 1)

    def test_segment_budgets_guard_batch_only(self):
        # max_tokens_per_batch=0 would degrade packing to one request per segment
        # (audit Y-3); max_tokens_per_segment=0 legitimately disables splitting.
        with pytest.raises(ValidationError, match="max_tokens_per_batch"):
            Config.from_dict({"segment": {"max_tokens_per_batch": 0}})
        cfg = Config.from_dict({"segment": {"max_tokens_per_segment": 0}})
        self.assertEqual(cfg.segment.max_tokens_per_segment, 0)

    def test_removed_rolling_context_segments_is_rejected(self):
        for pipeline in (
            {"rolling_context_segments": 6},
            {"rolling_context_segments": 0, "rolling_context_tokens": 128},
        ):
            with self.subTest(pipeline=pipeline):
                with pytest.raises(ValidationError, match="rolling_context_segments"):
                    Config.from_dict({"pipeline": pipeline})

    def test_load_never_overwrites_existing_config(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "config.yaml"
            path.write_text("language:\n  source: en\n  target: zh\n", encoding="utf-8")

            cfg = Config.load(str(path))

            self.assertEqual(cfg.source_lang, "en")
            self.assertEqual(
                path.read_text(encoding="utf-8"),
                "language:\n  source: en\n  target: zh\n",
            )

    def test_partial_config_uses_yaml_pipeline_defaults(self):
        """Missing pipeline fields must match the generated YAML defaults."""
        cfg = Config.from_dict({"pipeline": {"review": False}})

        self.assertFalse(cfg.pipeline.review)
        self.assertTrue(cfg.pipeline.polish)
        self.assertTrue(cfg.pipeline.annotation_alignment)
        self.assertEqual(cfg.pipeline.review_concurrency, 4)
        self.assertEqual(cfg.pipeline.review_output_retries, 2)
        self.assertTrue(cfg.pipeline.review_agent_loop)
        self.assertEqual(
            resolve_routes(cfg.llm)["review.verify"].profile, "deepseek/deepseek-flash"
        )
        self.assertEqual(cfg.pipeline.review_agent_max_evidence_rounds, 2)
        self.assertTrue(cfg.pipeline.review_conflict_arbitration)
        self.assertTrue(cfg.pipeline.review_fix_loop)
        self.assertEqual(cfg.pipeline.review_fix_max_rounds, 2)
        self.assertEqual(cfg.pipeline.review_clean_confirmations, 2)
        self.assertTrue(cfg.pipeline.review_autofix)
        self.assertEqual(cfg.pipeline.pdf_backend, "mineru")
        self.assertEqual(cfg.pipeline.synopsis_source_tokens, 8000)
        self.assertEqual(cfg.pipeline.synopsis_reduce_tokens, 12000)

    def test_about_page_can_be_disabled(self):
        cfg = Config.from_dict({"output": {"about_page": False}})

        self.assertFalse(cfg.output.about_page)

    def test_unknown_config_sections_are_rejected(self):
        for section in ("punctuation", "pipline"):
            with self.subTest(section=section):
                with pytest.raises(ValueError, match="Unknown configuration sections"):
                    Config.from_dict({section: {}})

    def test_config_root_must_be_a_mapping(self):
        with pytest.raises(ValueError, match="must be a mapping"):
            Config.from_dict(["pipeline"])

    def test_compatible_reasoning_style_is_loaded(self):
        cfg = Config.from_dict(
            {
                "llm": {
                    "providers": {"local": {"kind": "ollama", "reasoning_style": "deepseek"}},
                    "models": {"local/m": {}},
                    "routes": {op: {"model": "local/m"} for op in Config().llm.routes},
                }
            }
        )
        extra = cfg.llm.providers["local"].model_extra
        assert extra is not None
        self.assertEqual(extra["reasoning_style"], "deepseek")


class TestShippedDefaultConfig(unittest.TestCase):
    """The committed config.yaml must track the generated default template."""

    def test_root_config_matches_builtin_template(self):
        root = Path(__file__).resolve().parents[3] / "config.yaml"
        shipped = _flatten_defaults(yaml.safe_load(root.read_text(encoding="utf-8")))
        template = _flatten_defaults(yaml.safe_load(_DEFAULT_CONFIG_YAML))

        drift = {
            "missing from config.yaml": sorted(set(template) - set(shipped)),
            "missing from the built-in template": sorted(set(shipped) - set(template)),
            "different value": {
                key: (shipped[key], template[key])
                for key in sorted(set(shipped) & set(template))
                if shipped[key] != template[key]
            },
        }

        self.assertEqual(
            {kind: found for kind, found in drift.items() if found},
            {},
            "config.yaml at the repository root drifted from the built-in default template",
        )


@pytest.mark.parametrize("folder", ["docs", "docs/zh"])
def test_documented_single_model_configuration_is_complete(folder):
    page = Path(__file__).parents[3] / folder / "reference/configuration.md"
    section = page.read_text(encoding="utf-8").split('<a id="one-model"></a>')[1]
    example = yaml.safe_load(section.split("```yaml\n")[1].split("```")[0])
    config = Config.model_validate(example)
    assert {route.model for route in config.llm.routes.values()} == {"local/YOUR_MODEL"}


if __name__ == "__main__":
    unittest.main()
