"""Regenerate the ISO 639 source-language catalog from the iso-codes JSON tables.

Usage: uv run --no-project python scripts/dev/language_catalog.py [ISO_CODES_JSON_DIR]

The directory defaults to /usr/share/iso-codes/json, as installed by the iso-codes package
(https://salsa.debian.org/iso-codes-team/iso-codes). The catalog keeps every ISO 639-3
individual language and macrolanguage, keyed by the shortest code as BCP 47 requires.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "packages/core/wenyi_core/i18n/data/catalog/iso639.json"
SOURCE = "ISO 639-3 code tables published by SIL International, via iso-codes (LGPL-2.1)"
# Shorter or more familiar English names for prompts; the official names remain aliases.
NAMES = {
    "el": "Greek",
    "ht": "Haitian Creole",
    "ia": "Interlingua",
    "ky": "Kyrgyz",
    "li": "Limburgish",
    "oc": "Occitan",
    "or": "Odia",
    "pa": "Punjabi",
    "ps": "Pashto",
    "to": "Tongan",
    "ug": "Uyghur",
    "yue": "Cantonese",
}
# Withdrawn ISO 639-1 codes that models and older files still produce.
DEPRECATED = {"in": "id", "iw": "he", "ji": "yi", "jw": "jv", "mo": "ro"}
MACROLANGUAGE = " (macrolanguage)"


def build(directory: Path) -> dict[str, object]:
    entries = json.loads((directory / "iso_639-3.json").read_text(encoding="utf-8"))["639-3"]
    bibliographic = {
        item["alpha_3"]: item["bibliographic"]
        for item in json.loads((directory / "iso_639-2.json").read_text(encoding="utf-8"))["639-2"]
        if "bibliographic" in item
    }
    names: dict[str, str] = {}
    aliases: dict[str, str] = dict(DEPRECATED)
    for item in entries:
        # Special codes (und, mul, mis, zxx) do not name a language.
        if item["scope"] not in {"I", "M"}:
            continue
        code = item.get("alpha_2", item["alpha_3"])
        official = item["name"].removesuffix(MACROLANGUAGE)
        names[code] = NAMES.get(code, official)
        if official != names[code]:
            aliases[official.lower()] = code
        if code != item["alpha_3"]:
            aliases[item["alpha_3"]] = code
        for alias in (item.get("bibliographic"), bibliographic.get(item["alpha_3"])):
            if alias and alias != item["alpha_3"]:
                aliases[alias] = code
    return {
        "source": SOURCE,
        "names": dict(sorted(names.items())),
        "aliases": dict(sorted(aliases.items())),
    }


def main() -> None:
    directory = Path(sys.argv[1] if len(sys.argv) > 1 else "/usr/share/iso-codes/json")
    catalog = build(directory)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(catalog['names'])} languages to {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
