# Compare publication structure with translation units

Ask two different questions: where should a reader be able to jump, and what text should
Wenyi summarize and translate together? A correct answer to one need not answer the other.

Ordinary EPUBs use usable top-level TOC destinations for chapter boundaries. Wenyi may
retain an opening unit before the first destination or fall back to spine resources.
Nested labels are not necessarily separate chapters. A two-part novel with nested chapters
may yield two large units despite excellent navigation. **Look at the actual division before
discussing hierarchy**: `wy.read(path)` returns every unit Wenyi would translate, with its
chapter in `unit.meta`, without a model or a project. Pages after the last contents entry,
such as advertisements, belong to the last chapter there. `wenyi parse INPUT --json` counts
the paragraphs and characters of each chapter, and a source plan previews its `chapters`.
Explain tradeoffs; ask before changing editorial hierarchy to influence translation. Do not
flatten a valid TOC to meet a numerical target.

For initialized projects pin a revision as described in [workflow](workflow.md):

- `workspace.editor().units` exposes ordered units. Inspect `group`, `role`, `id`,
  `text` and `target`. The `titles` group holds independently editable labels.
- `workspace.title_groups` groups `navigation`, `chapters` and `linked_segments`.
  A segment with relation `destination` is the saved landing; `internal_link` points
  **toward** the group and may be a cross-reference, not a contents label. Both can
  apply. A null `anchor` means no saved segment binding, not proof of a broken link.
  A null `destination` does not imply the chapter is missing. Compare the actual source
  when the saved landing and the intended one could differ.
- Use `editor.context(unit, before=2, after=2)` as a starting window.
  Expand or move it as evidence requires. Inspect the preceding ending and next
  opening, not just the first heading. Check whether front matter, epigraphs, notes or a
  part divider were absorbed into the wrong unit. Query unbound headings here too.

Match saved IDs to units, never display offsets. `edits.update(unit, target=...)` sets
a translation, also of a long paragraph saved in slices. Target each location explicitly.
A shared destination is evidence of a relationship, not an instruction to replace all text.
