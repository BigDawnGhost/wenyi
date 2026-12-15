"""Format glossary, annotation and segment payloads for agent prompts."""

from __future__ import annotations

import json

from ...i18n.resources import read_text
from ...text.alignment.objects import OBJECT_PREFIX


def protected_object_rules(texts: list[str]) -> str:
    """Return object rules only when the request actually contains transport markers."""
    if any(OBJECT_PREFIX in text for text in texts):
        return read_text("shared/protected_objects.txt").rstrip("\n")
    return ""


def protected_object_guidance(texts: list[str]) -> str:
    """Append object rules as a new line of an instruction, when markers are present."""
    rules = protected_object_rules(texts)
    return "\n" + rules if rules else ""


def optional_section(text: str) -> str:
    """Fill a template slot between two sections; an empty value leaves one blank line.

    Batch-only blocks use these slots so that the system prompt and the earlier sections
    stay byte-identical whether or not the batch has them, keeping provider prefix caches.
    """
    return f"\n{text}\n" if text else ""


def readonly_object_context(contexts: list[list[dict[str, str]]] | None) -> str:
    """Share object rules while keeping references outside editable evidence and patches."""
    if not contexts or not any(contexts):
        return ""
    return (
        "\n\n"
        + read_text("shared/protected_objects.txt").rstrip("\n")
        + "\n\n"
        + read_text("shared/object_references.txt").rstrip("\n")
        + "\n"
        + json.dumps(contexts, ensure_ascii=False, indent=2)
    )


def render_annotation_contexts(contexts: list[list[dict[str, str]]]) -> str:
    """Deduplicate annotation data into stable JSON while retaining applicable batch indices."""
    rendered_by_key: dict[str, dict[str, object]] = {}
    for segment_index, items in enumerate(contexts):
        for item in items:
            target_key = item["target_key"]
            source = item["source"]
            rendered = rendered_by_key.get(target_key)
            if rendered is None:
                rendered_by_key[target_key] = {
                    "target_key": target_key,
                    "source": source,
                    "applies_to": [segment_index],
                }
                if "marker" in item:
                    rendered_by_key[target_key]["marker"] = item["marker"]
                continue
            if rendered["source"] != source:
                raise ValueError(f"Inconsistent text for annotation target: {target_key}")
            applies_to = rendered["applies_to"]
            if isinstance(applies_to, list) and segment_index not in applies_to:
                applies_to.append(segment_index)
    return json.dumps(list(rendered_by_key.values()), ensure_ascii=False, indent=2)


def numbered(texts: list[str]) -> str:
    """Render text with zero-based indices in square brackets."""
    return "\n".join(f"[{i}] {t}" for i, t in enumerate(texts))


def render_source_reference(source: str) -> str:
    """Quote one following source segment without adding numbered translation inputs."""
    return json.dumps(source, ensure_ascii=False) if source.strip() else "(none)"


def numbered_pairs(sources: list[str], targets: list[str]) -> str:
    """Render aligned source/target pairs for review prompts."""
    out = []
    for i, (s, t) in enumerate(zip(sources, targets)):
        out.append(f"[{i}] Source: {s}\n    Translation: {t}")
    return "\n".join(out)


def numbered_pairs_with_refs(
    sources: list[str],
    targets: list[str],
    refs: list[str],
) -> str:
    """Render source/target pairs with stable segment references for evidence review."""
    out = []
    for index, (source, target) in enumerate(zip(sources, targets)):
        ref = refs[index] if index < len(refs) else ""
        out.append(f"[{index}] ref={ref or '(none)'} Source: {source}\n    Translation: {target}")
    return "\n".join(out)
