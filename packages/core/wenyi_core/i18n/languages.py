"""Resolve ISO 639 language identities separately from built-in profiles and pair rules."""

from __future__ import annotations

import re
from functools import lru_cache
from string import Template
from typing import Any

from ..errors import UnsupportedLanguageError
from .genres import DEFAULT_GENRE, compose
from .resources import read_json

# A language subtag, then an optional script and region: th, sr-Latn, es-419, zh-Hant-HK.
_LANGUAGE_TAG = re.compile(r"([a-z]{2,3})(?:-([a-z]{4}))?(?:-([a-z]{2}|[0-9]{3}))?")


def supported_languages() -> tuple[str, ...]:
    return tuple(read_json("languages/registry.json")["languages"])


def normalize_language(code: str) -> str:
    """Return a supported code, or empty for unknown/auto; never truncate tags."""
    normalized = (code or "").strip().lower().replace("_", "-")
    registry = read_json("languages/registry.json")
    aliases = registry["aliases"]
    return aliases.get(normalized, "")


def require_language(code: str, *, allow_auto: bool = False) -> str:
    """Validate explicit configuration while preserving registered scripts and regions."""
    if allow_auto and (not code or code.strip().lower() == "auto"):
        return "auto"
    language = normalize_language(code)
    if not language:
        raise UnsupportedLanguageError(
            f"Unsupported language: {code!r}; choose: {' / '.join(supported_languages())}"
        )
    return language


@lru_cache(maxsize=None)
def _catalog() -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Return names by canonical code, codes by any ISO code, and codes by English name.

    Private and never returned to callers, so the cached dictionaries stay unmodified.
    """
    data = read_json("catalog/iso639.json")
    names: dict[str, str] = data["names"]
    codes = {alias: code for alias, code in data["aliases"].items() if len(alias) <= 3}
    codes.update((code, code) for code in names)
    by_name = {alias: code for alias, code in data["aliases"].items() if len(alias) > 3}
    by_name.update((name.lower(), code) for code, name in names.items())
    return names, codes, by_name


def normalize_iso_language(code: str) -> str:
    """Return a registered code, else a canonical ISO 639 tag, or empty for unknown/auto.

    The shortest ISO 639 code is used, scripts and regions are kept rather than truncated,
    and English language names are accepted: tha -> th, SR_latn -> sr-Latn, Thai -> th.
    """
    registered = normalize_language(code)
    if registered:
        return registered
    _names, codes, by_name = _catalog()
    raw = (code or "").strip().lower().replace("_", "-")
    match = _LANGUAGE_TAG.fullmatch(raw)
    if match is not None and match[1] in codes:
        language, script, region = match.groups()
        tag = "-".join(
            part
            for part in (codes[language], script and script.title(), region and region.upper())
            if part
        )
    else:
        tag = by_name.get(" ".join(raw.split()), "")
    # An alias may name a registered language, such as deu, zho-Hant or Japanese.
    return normalize_language(tag) or tag


def normalize_source_language(code: str) -> str:
    """Normalize an explicit or detected source, returning empty for unknown/auto."""
    return normalize_iso_language(code)


def require_source_language(code: str, *, allow_auto: bool = False) -> str:
    """Validate a source language, accepting registered and other ISO 639 languages."""
    if allow_auto and (not code or code.strip().lower() == "auto"):
        return "auto"
    language = normalize_source_language(code)
    if not language:
        raise UnsupportedLanguageError(
            f"Unsupported source language: {code!r}; use an ISO 639 language code or "
            "English name, such as ja, zh-Hant, th or Thai"
        )
    return language


def require_target_language(code: str) -> str:
    """Require a specific language; only sources can be detected automatically."""
    language = normalize_iso_language(code)
    if not language:
        raise UnsupportedLanguageError(
            f"Unsupported target language: {code!r}; use an ISO 639 language code or "
            "English name, such as zh, es-MX, th or Thai"
        )
    return language


def has_profile(code: str) -> bool:
    """Whether a normalized code has built-in language guidance rather than generic rules."""
    return code in supported_languages()


def profile(code: str, *, genre: str = DEFAULT_GENRE) -> dict[str, Any]:
    """Resolve ancestors before children, replacing each operation binding in full."""
    language = require_language(code)
    return _profile(language, (), genre=genre)


def _profile(language: str, ancestors: tuple[str, ...], *, genre: str) -> dict[str, Any]:
    if language in ancestors:
        raise ValueError(
            "Language profile inheritance cycle: " + " -> ".join((*ancestors, language))
        )
    data = read_json(f"languages/{language}.json")
    data = {
        key: compose(value, genre=genre) if isinstance(value, str) else value
        for key, value in data.items()
    }
    if "extends" in data and (not isinstance(data["extends"], str) or not data["extends"].strip()):
        raise ValueError(f"Invalid parent in language profile {language}")
    parent = data.pop("extends", None)
    base = _profile(require_language(parent), (*ancestors, language), genre=genre) if parent else {}
    policy = data.pop("policy", {})
    from .policy.models import ProfilePolicy

    policy = ProfilePolicy.model_validate(policy).model_dump(exclude_unset=True)
    inherited = base.pop("policy", {})
    origins = base.pop("_policy_origins", {})
    for key, value in policy.items():
        if not isinstance(value, dict) or any(item is None for item in value.values()):
            raise ValueError(f"Invalid {key} policy in language profile {language}")
        inherited[key] = {**inherited.get(key, {}), **value}
        origins[key] = {**origins.get(key, {}), **{operation: language for operation in value}}
    return {**base, **data, "policy": inherited, "_policy_origins": origins}


def _catalog_label(language: str) -> str:
    base = language.partition("-")[0]
    name = _catalog()[0][base]
    return name if language == base else f"{name} ({language})"


def source_profile(code: str, *, genre: str = DEFAULT_GENRE) -> dict[str, Any]:
    """Resolve a source profile; languages without one are named and use generic guidance.

    A tag that extends a registered language, such as es-MX or zh-Hant-HK, keeps the source
    guidance and source policy of its longest registered prefix, under its own name.
    """
    language = require_source_language(code)
    if has_profile(language):
        return profile(language, genre=genre)
    parts = language.split("-")
    registered = next(
        (
            prefix
            for size in range(len(parts) - 1, 0, -1)
            if (prefix := normalize_language("-".join(parts[:size])))
        ),
        "",
    )
    base = profile(registered, genre=genre) if registered else {"policy": {}, "_policy_origins": {}}
    name = _catalog_label(language)
    return {**base, "label": name, "english_name": name}


def target_profile_code(language: str) -> str:
    """Return the matching profile for a canonical target, or empty for generic guidance."""
    if has_profile(language):
        return language
    # Drop only a region, never an explicit script. The bare zh profile mandates
    # Simplified Chinese, so it is not a safe default for regions such as zh-HK.
    parent, _, suffix = language.rpartition("-")
    if not parent or len(suffix) == 4:
        return ""
    registered = normalize_language(parent)
    return "" if registered == "zh" and "-" not in parent else registered


def target_profile(code: str, *, genre: str = DEFAULT_GENRE) -> dict[str, Any]:
    """Borrow compatible writing rules, not the parent's export tag or font policy."""
    language = require_target_language(code)
    registered = target_profile_code(language)
    if registered == language:
        return profile(language, genre=genre)

    name = _catalog_label(language)
    generic = read_json("shared/generic_target.json")
    variant = generic.pop("variant_guidance")
    if registered:
        parent = profile(registered, genre=genre)
        rules = {key: parent[key] for key in generic}
    else:
        rules = {
            key: Template(compose(text, genre=genre)).substitute(target_language=name)
            for key, text in generic.items()
        }
    if "-" in language:
        rules["target_guidance"] += " " + Template(variant).substitute(tag=language)
    return {**rules, "label": name, "english_name": name, "policy": {}, "_policy_origins": {}}


def label(code: str) -> str:
    return profile(code)["label"] if normalize_language(code) else "the source language"


def honorific_rule(src: str, tgt: str) -> str:
    """Select forms-of-address guidance from the language pair, not user configuration."""
    rule = read_json("shared/honorific.json")["rule"]
    pair = f"{normalize_language(src)}__{require_target_language(tgt)}"
    pairs = read_json("pairs/registry.json")
    if pair in pairs:
        rule = read_json(f"pairs/{pair}.json").get("honorific", rule)
    return rule


def validate_run_languages(manifest: dict, source: str, target: str) -> None:
    """Reject resuming an existing translation in a different language direction."""
    if any(
        not isinstance(manifest.get(key), str) or not manifest[key].strip()
        for key in ("source_lang", "target_lang")
    ):
        raise ValueError("State is missing source_lang or target_lang; create a new translation.")
    saved_target = require_target_language(manifest["target_lang"])
    if saved_target != require_target_language(target):
        raise ValueError(
            f"Saved target language {saved_target} does not match requested {target}. "
            "Use the matching language.target or a separate paths.state_dir."
        )
    requested_source = require_source_language(source, allow_auto=True)
    saved_source = require_source_language(manifest["source_lang"], allow_auto=True)
    if requested_source != "auto" and saved_source != "auto" and requested_source != saved_source:
        raise ValueError(
            f"Saved source language {saved_source} does not match requested {source}. "
            "Use the matching language.source or a separate paths.state_dir."
        )
