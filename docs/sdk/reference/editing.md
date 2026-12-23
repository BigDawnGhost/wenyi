# Editing and revisions

See [Edit content](../manual/editing.md) for runnable examples. All names come from
`import wenyi_core as wy`. Reading and editing units require no model.

## Editor

```python
wy.Editor(units)
editor.search(query, side="source", pattern=False, ignore_case=False, normalize=False)
editor.context(unit, before=1, after=1)
editor.concordance(source="", target="", target_not="")
editor.edit()
edits.replace(match, value)
edits.update(unit, target=...)
edits.preview()
edits.apply()
text.replace_range(start, end, value)
```

`editor.units` is a tuple of `Unit` values. `search` yields `Match` objects with
`unit`, `index`, `side`, `start`, `end`, `text`, `before` and `after`. A query is
literal unless `pattern=True`. `normalize=True` matches NFKC text; offsets still
index the original `RichText.text`. Pronunciation (`〘…〙` where `text.readings` is true)
does not interrupt a word: a query matches across it, or finds a reading by itself. A query
that contains `〘` reads the text as stored. Regex patterns are applied as written. A match
cannot be empty. `context` includes the specified unit or index. `concordance` yields
units matching all supplied literal filters; a pending target never matches a target filter.

`edit()` returns `Edits`. `replace` takes a match from this editor and literal text.
`update` sets a complete target by unit or index. In it, write `￼` (U+FFFC,
`wy.OBJECT_CHAR`) once for each object of the source, in the same order, or in the order of
the translation being rewritten. An image or formula is required; a note may be left out,
which leaves its position open. `preview` validates and returns
`TextChange` records (`index`, `side`, `start`, `end`, `expected`, `value`); `apply`
returns new units without changing the originals. Offsets are half-open. Overlaps,
replaced placeholders, ambiguous span boundaries and readings copied into a translation
fail, with every such unit named in one error. `RichText.replace_range`
uses the same rules for a single range. Do not pass changed source units to `wy.write`.

## Epub

```python
wy.Epub.open(path, state_dir=None)
epub.editor()
epub.nodes(resource)
epub.edit(changes=None, allow_body=False)
wy.TocEntry(title, destination, fragment="", children=())
epub.verify(against=None)
wy.Epub.compare(before, after)
epub.export(output)
```

`state_dir=None` keeps temporary history. `spine` pages expose `href`, `units`,
`headings`, `anchors`, `incoming` and `outgoing`. `toc` is the first nonempty reader
tree in preorder. `navigation` includes all trees. `links` and `issues` report facts,
not whether a destination is editorially correct. The editor includes independent
`title`, `page-title`, `navigation` and `metadata` locations. It does not render CSS.
Readings, notes and objects appear as [`read`](documents.md) shows them: the `hint` of a
placeholder holds the text of a note or the markup of an object.

Pass source-side `Edits` from this exact view to `edit`. Text with the role `body` or `note`,
and text outside every unit, is refused without `allow_body=True`; the plan records that
choice. Use `plan.toc.insert(title,
destination, parent=None, index=None)`, `update(entry, title=..., destination=...)`,
`move(entry, parent=..., index=None)`, `remove(entry, subtree=False)` or
`replace(entries)` with nested `TocEntry` values. Use a page, anchored unit or decoded
archive path and optional fragment. Local operations require matching tree shapes and
destinations. Only whole-tree replacement can create missing navigation. Low-level
`plan.set_field(resource, node, field, expected=..., value=...)` supports `text`,
`tail`, `href` and `src`. Separate OPF or navigation field changes from tree edits.
`verify` checks the rendered or supplied file's uncompressed members and reparses it;
inspect `verified`, `unexpected_members` and `remaining_issues`.

## BookWorkspace

```python
wy.BookWorkspace.create(source, name=..., config="config.yaml")
wy.BookWorkspace.open(source, workspace_id, config="config.yaml", revision=None)
wy.BookWorkspace.list_workspaces(source, config="config.yaml")
workspace.editor()
workspace.edit(changes=None)
workspace.fork(name)
workspace.discard()
workspace.export(output, mono=True, bilingual=False)
workspace.run(stage, allow_model=False, chapter=None, until_chapter=None, autofix=False)
workspace.runs()
workspace.report()
workspace.publish(only=None, confirm=None)
workspace.publications()
workspace.undo(publication_id, confirm=None)
wy.BookWorkspace.recover(source, config="config.yaml")
```

This is a local CLI project, not `wy.Project`, Web or Desktop. Use `id` and `revision`
to resume. `editor()` shows a long paragraph that was translated in slices as one unit.
Edit it like any other: the plan divides the new text among the slices after whole
sentences and states the text of each. Commit target changes only. `title_groups`
reports saved links and landings. `glossary` is a detached `Glossary`. Use
`plan.glossary.add(source, target, **fields)`, `update(source, **fields)` and
`delete(source)` to persist changes. `review` is `None` or a snapshot with `summary`,
`issues` and `unresolved`. Check each finding's `unit`, `reasons`, `snapshot_target`
and `current_target`. `plan.resolve(issue, decision=..., reason=...)` records
`accepted`, `dismissed` or `deferred` without changing a translation. `plan.decide(topic,
decision, reason=..., exceptions=(), evidence=())` records rationale with location IDs.
`decisions` stays private, outside model prompts and publication.

`run` requires explicit `allow_model=True` for `translate` or whole-book `review`.
Only Review can request Autofix. `runs` includes interrupted attempts; `report` reads
a workflow revision or the original review at revision zero. `publish` and `undo`
preview first. Only after explicit approval repeat with the same selection and the
returned `approval` as `confirm`. Never retry a conflict with a new token automatically.
A workspace can publish repeatedly: only locations that somebody else changed since its
last publication conflict. `only` skips locations that are already published. A fork also
publishes unpublished changes it inherited, so its preview can list more than `diff()`.
A slice named in `only` brings the changed slices of its paragraph along.
`recover` finishes an already approved publication after interruption.

## Shared revision operations

Both adapters accept `Edits` from their own editor. In an EPUB source, a change that
crosses markup must preserve length; synthetic line breaks cannot be edited. Each row
of `plan.preview()["changes"]` has an `id`, `before` and `after`. A directory whose entries
were added, moved or removed is one row. The `warnings` of a workspace preview name notes,
links and styles that the edit left without a known position (`position_not_preserved`):
notes and links move to the end of the paragraph, styles are estimated or dropped. A plan
without changes fails. Check the preview before `plan.commit(summary)`, which returns a new
pinned view.
`plan.to_json()` and `book.load_plan(data)` exchange exact operations, not queries.
`book.handoff()` includes private content, not a backup. `history()` lists revisions,
`at(n)` reads one, `diff()` compares to zero and `restore(n)` appends a restore.
Exports never overwrite existing files. Use the returned path or tuple of paths.
