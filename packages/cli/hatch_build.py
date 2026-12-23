"""Bind the CLI to the Core distribution built from the same Git identity."""

from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface
from hatchling.metadata.plugin.interface import MetadataHookInterface


class CoreDependencyHook(MetadataHookInterface):
    def update(self, metadata: dict) -> None:
        # Hatch resolves the VCS version before running metadata hooks. A
        # standalone sdist rebuild restores both fields from PKG-INFO instead.
        metadata["dependencies"] = [
            f"wenyi-core=={metadata['version']}",
            *self.config["dependencies"],
        ]


class EditorSkillHook(BuildHookInterface):
    """Ship the repository skill and its API reference in the sdist and direct wheel builds."""

    def initialize(self, version, build_data):
        root = Path(self.root)
        skill = root.parent.parent / ".agents/skills/wenyi-editor"
        # A wheel built from the sdist already contains the resource.
        if (skill / "SKILL.md").is_file() and not (root / "wenyi_cli/SKILL.md").exists():
            for path in (skill / "SKILL.md", *sorted(skill.glob("references/*.md"))):
                build_data["force_include"][str(path)] = (
                    "wenyi_cli/" + path.relative_to(skill).as_posix()
                )
            reference = root.parent.parent / "docs/sdk/reference/editing.md"
            build_data["force_include"][str(reference)] = "wenyi_cli/references/api.md"
