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

`state_dir=None` keeps temporary history. To continue later, choose a private folder and
pass it again with the same original; it appears with the first commit. Revision 0 is the
original file. `resources` lists the members that can be edited: the package document (OPF)
first, then contents files and pages. `links` and `issues` report facts, not whether a
destination is editorially correct.

`spine` pages expose `href`, `title`, `units`, `headings`, `anchors`, `incoming` and
`outgoing`. `incoming` includes the manifest entry in the OPF, so a page that nothing else
links to has one. `navigation` holds the entries of all contents trees, `toc` the first
nonempty tree in preorder. An entry has `id`, `title`, `kind` (`nav` or `ncx`), `depth`,
`parent_index`, `destination`, `fragment` and `page`, which is `None` outside the spine.

The editor keeps equal texts at different places apart and does not render CSS:

| `role` | Text | Editable |
| --- | --- | --- |
| `title` | Headings `h1` to `h6` in a page | yes |
| `navigation` | Labels of contents, landmarks and page lists | yes |
| `page-title` | `<title>` of a page. Wenyi uses it neither to divide nor to name chapters. | yes |
| `metadata` | Title, people, description, subjects, publisher and rights of the book | yes |
| `body`, `note` | Prose; footnotes and endnotes marked as such | only with `allow_body=True` |

Readings, notes and objects appear as [`read`](documents.md) shows them: the `hint` of a
placeholder holds the text of a note or the markup of an object, and `data["kind"]` says
which it is. `wy.read(path)` also shows the chapters Wenyi would translate, with their text:
each unit names its chapter in `meta`.

Pass source-side `Edits` from this exact view to `edit`. Protected text, and text outside
every unit, is refused without `allow_body=True`; the plan records that choice.

| Change the contents | Effect |
| --- | --- |
| `plan.toc.insert(title, destination, parent=None, index=None)` | Adds an entry at a zero-based position among its siblings, or at the end |
| `plan.toc.update(entry, title=..., destination=...)` | Changes a label or landing |
| `plan.toc.move(entry, parent=..., index=None)` | Moves an entry with its children; `parent=None` is the top level |
| `plan.toc.remove(entry, subtree=False)` | Removes an entry, never prose; one with children needs `subtree=True` |
| `plan.toc.replace(entries)` | Replaces the **entire** tree with nested `TocEntry` values |

A destination is a page, a unit with its own anchor, or a decoded archive path with an
optional `fragment` without `#`. Each change is written to all contents files. All but
`replace` require these to agree in shape and destinations. Only `replace` can create missing
navigation, but it does not keep the markup of labels.

`plan.set_field(resource, node, field, expected=..., value=...)` changes one `text`, `tail`,
`href` or `src` that `nodes(resource)` of the same view lists. Links are relative to that
resource and must lead to a file in the EPUB. Changes to fields of the OPF or a contents file
need a separate revision from `plan.toc`.

**Not supported:** adding, removing, reordering, splitting or joining pages, emptying a text,
and editing other attributes, styles or scripts. A manifest entry can be redirected only if
its file is missing, because its page would otherwise leave the book.

`plan.preview()` returns `changes`, `operations`, `remaining_issues` as in `issues`, and
`chapters` (`index`, `title`, `href`) as Wenyi would divide the result. If the contents
change, `navigation_before` and `navigation` list all entries with the fields above, with a
path as `page`. `verify` compares the uncompressed members of the rendered or supplied file
with this revision and reads it again. It returns `verified`, `unexpected_members`,
`remaining_issues`, `chapter_count`, `revision` and `source_sha256`.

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

This is a local CLI project, not `wy.Project`, Web or Desktop. Use `id` and `revision` to
resume. `list_workspaces` returns a dictionary for each copy, with `id`, `name`, `revision`
(the latest), `created_at` and `discarded`. `editor()` shows a long paragraph that was
translated in slices as one unit. Edit it like any other: the plan divides the new text
among the slices after whole sentences and states the text of each. Commit target changes
only. `title_groups` reports saved links and landings. `glossary` is a detached `Glossary`.
Use `plan.glossary.add(source, target, **fields)`, `update(source, **fields)` and
`delete(source)` to change terms in this copy; the glossary of the project, which
`wenyi glossary list` shows, changes only with `publish`. `update` changes only the supplied
fields; `aliases` replaces the whole list. `review` is `None` or a snapshot with `summary`,
`issues` and `unresolved`. Check each finding's `unit`, `reasons`, `snapshot_target` and
`current_target`. `plan.resolve(issue, decision=..., reason=...)` records `accepted`,
`dismissed` or `deferred` without changing a translation.
`plan.decide(topic, decision, reason=..., exceptions=(), evidence=())` records rationale
with location IDs. `decisions` stays private, outside model prompts and publication.

`run` requires explicit `allow_model=True` for `translate` or whole-book `review`.
Only Review can request Autofix. Repeating an interrupted call with the same input, revision,
settings and arguments continues it. `runs` includes interrupted attempts; `report` reads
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
Exports never overwrite: if `book.epub` exists, the result is `book (1).epub`. Use the
returned path or tuple of paths.
