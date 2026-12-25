"""Rebuild saved settings from current schemas without interpreting retired options.

New configuration submissions still use strict validation. Callers must durably
back up the original document before persisting a changed reconstruction.
"""

from __future__ import annotations

import hashlib
import logging
import stat
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError

from .config import CONFIG_SECTIONS, Config, parse_config_yaml
from .files.publish import publish_target
from .i18n.languages import require_source_language, require_target_language
from .llm.configuration import ProviderConfig, merge_llm_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RebuiltConfig:
    document: dict[str, Any]
    removed: tuple[str, ...]

    @property
    def changed(self) -> bool:
        return bool(self.removed)


def _remove_location(value: dict, location: tuple) -> tuple | None:
    """Remove the closest supplied ancestor when validation reports a missing child."""
    current: Any = value
    ancestors = []
    for part in location:
        if (isinstance(current, dict) and part in current) or (
            isinstance(current, list) and isinstance(part, int) and 0 <= part < len(current)
        ):
            ancestors.append((current, part))
            current = current[part]
        else:
            break
    if not ancestors:
        return None
    parent, key = ancestors[-1]
    del parent[key]
    return location[: len(ancestors)]


def _mask_inherited_route_conflict(candidate: dict, base: dict, location: tuple) -> bool:
    """Keep a saved primary when validation rejects a field inherited alongside it."""
    if len(location) != 3 or location[0] != "routes":
        return False
    _, operation, field = location
    routes = candidate.get("routes")
    route = routes.get(operation) if isinstance(routes, dict) else None
    if not isinstance(route, dict) or "model" not in route or field in route:
        return False
    inherited = base.get("routes", {}).get(operation, {})
    if field == "thinking" and isinstance(inherited.get(field), str):
        route[field] = None
        return True
    if field == "fallbacks":
        fallbacks = inherited.get(field)
        if isinstance(fallbacks, list) and route["model"] in fallbacks:
            route[field] = [ref for ref in fallbacks if ref != route["model"]]
            return True
    return False


def _rebuild_section(
    name: str, model: type[BaseModel], value: dict, base: dict
) -> tuple[dict, list[str]]:
    candidate = deepcopy(value)
    removed = []
    merge = merge_llm_settings if name == "llm" else lambda base, value: {**base, **value}
    while True:
        try:
            model.model_validate(merge(base, candidate))
            return candidate, removed
        except ValidationError as error:
            locations = [
                tuple(item["loc"])
                for item in error.errors(include_input=False)
                if not (
                    name == "llm"
                    and item["type"] == "missing"
                    and len(item["loc"]) == 2
                    and item["loc"][0] == "routes"
                )
            ]
        for location in locations:
            if name == "llm" and _mask_inherited_route_conflict(candidate, base, location):
                discarded = location
            else:
                discarded = _remove_location(candidate, location)
            if discarded is not None:
                removed.append(".".join((name, *map(str, discarded))))
                break
        else:
            # Once a broken registry loses required routes, restore
            # the built-in registry without throwing away independent valid budgets.
            if name == "llm" and not base and candidate.get("preset") is None:
                preset = model.model_validate({}).model_dump()["preset"]
                defaulted = {**candidate, "preset": preset}
                try:
                    model.model_validate(defaulted)
                except ValidationError:
                    pass
                else:
                    return defaulted, [*removed, f"{name}.preset"]
            # Cross-field validators may identify a whole dependency group. Prefer
            # dropping one conflicting supplied field if that leaves a valid group.
            # Schema order keeps YAML and JSONB key ordering from changing the outcome.
            for key in model.model_fields:
                if key not in candidate:
                    continue
                reduced = {field: item for field, item in candidate.items() if field != key}
                try:
                    model.model_validate(merge(base, reduced))
                except ValidationError:
                    continue
                removed.append(f"{name}.{key}")
                return reduced, removed
            # Do not invent replacements or leave dangling provider/model references.
            model.model_validate(base)
            return {}, [*removed, name]


def _discard_unused_legacy_connection(llm: dict, removed: list[str]) -> None:
    """Retire the old preset's generated connection, not a customized connection."""
    if not any(path.startswith("llm.models.") and "/" not in path for path in removed):
        return
    preset = llm.get("preset")
    providers = llm.get("providers", {})
    if (
        preset
        and "default" in providers
        and ProviderConfig.model_validate(providers["default"]) == ProviderConfig(kind=preset)
        and not any(ref.startswith("default/") for ref in llm.get("models", {}))
    ):
        del providers["default"]
        removed.append("llm.providers.default")


def rebuild_config(raw: Any, *, base: dict | None = None) -> RebuiltConfig:
    """Keep valid supplied fields; inherit defaults rather than aliasing obsolete values."""
    if not isinstance(raw, dict):
        return RebuiltConfig({}, ("configuration",))
    defaults = base or {}
    document = {}
    removed = []
    for name, value in raw.items():
        model = CONFIG_SECTIONS.get(name)
        if model is None or not isinstance(value, dict):
            removed.append(str(name))
            continue
        section, discarded = _rebuild_section(name, model, value, defaults.get(name, {}))
        if name == "llm" and "llm" not in defaults:
            _discard_unused_legacy_connection(section, discarded)
        document[name] = section
        removed.extend(discarded)
    effective = deepcopy(defaults)
    for name, value in document.items():
        inherited = effective.get(name, {})
        effective[name] = (
            merge_llm_settings(inherited, value) if name == "llm" else {**inherited, **value}
        )
    Config.from_dict(effective)
    return RebuiltConfig(document, tuple(dict.fromkeys(removed)))


def _publish_config(target: Path, data: bytes, mode: int) -> None:
    """Preserve access permissions before writing any configuration bytes."""
    with publish_target(target) as temporary:
        with temporary.open("xb") as handle:
            temporary.chmod(mode)
            handle.write(data)


def _require_usable_languages(raw: Any) -> None:
    """Reject a supplied language the schema cannot use instead of defaulting it.

    A default suits a retired option, but here it would translate the whole book into a
    language nobody asked for. Omitted and null settings still use the defaults.
    """
    section = raw.get("language") if isinstance(raw, dict) else None
    if section is None:
        return
    if not isinstance(section, dict):
        raise ValueError(f"language must contain source and target settings, not {section!r}")
    for field in ("source", "target"):
        value = section.get(field)
        if value is None:
            continue
        if not isinstance(value, str):
            raise ValueError(
                f'language.{field} must be text, not {value!r}; quote codes such as "no" in YAML'
            )
        if field == "source":
            require_source_language(value, allow_auto=True)
        else:
            require_target_language(value)


def _rebuild_yaml(data: bytes) -> RebuiltConfig:
    raw = parse_config_yaml(data.decode("utf-8"))
    _require_usable_languages(raw)
    return rebuild_config({} if raw is None else raw)


def load_rebuilt_config(
    path: str | Path, *, on_rebuilt: Callable[[tuple[str, ...], Path], None] | None = None
) -> Config:
    """Upgrade a CLI YAML file only after an exact-byte, content-addressed backup.

    ``on_rebuilt`` receives the discarded setting names and the backup path after this call
    replaced the file. An unusable language raises before anything is written.
    """
    target = Path(path)
    data = target.read_bytes()
    rebuilt = _rebuild_yaml(data)
    if not rebuilt.changed:
        return Config.from_dict(rebuilt.document)

    from .storage.locks import exclusive_file_lock

    with exclusive_file_lock(target.with_name(f".{target.name}.upgrade.lock"), timeout_ms=5000):
        # Another command may have repaired or edited the file while this one waited.
        data = target.read_bytes()
        rebuilt = _rebuild_yaml(data)
        if rebuilt.changed:
            digest = hashlib.sha256(data).hexdigest()
            mode = stat.S_IMODE(target.stat().st_mode)
            backup = target.with_name(f"{target.name}.backup-{digest}.yaml")
            if backup.exists():
                if backup.read_bytes() != data:
                    raise ValueError(f"Configuration backup is damaged: {backup}")
            else:
                _publish_config(backup, data, mode)
            if target.read_bytes() != data:
                raise ValueError(
                    "Configuration changed during upgrade; retry after editing finishes"
                )
            _publish_config(
                target,
                yaml.safe_dump(rebuilt.document, allow_unicode=True, sort_keys=False).encode(
                    "utf-8"
                ),
                mode,
            )
            logger.warning(
                "Rebuilt saved configuration; discarded %d incompatible fields. Backup: %s",
                len(rebuilt.removed),
                backup,
            )
            if on_rebuilt is not None:
                on_rebuilt(rebuilt.removed, backup)
    return Config.from_dict(rebuilt.document)
