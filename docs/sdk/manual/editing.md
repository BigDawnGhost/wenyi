# Edit content without a model

Use the CLI to run or monitor an ordinary translation. Use the SDK when you need
your own selection rule. An editor reads an ordered sequence of `Unit` objects,
not a file type. Try this in memory first:

```python
import wenyi_core as wy

units = [wy.Unit("Dämon und Teufel", target="魔鬼与魔鬼"), wy.Unit("Teufel")]
editor = wy.Editor(units)
hits = list(editor.search("魔鬼", side="target"))
for hit in hits:
    print(hit.unit.text, hit.before, hit.text, hit.after)

edits = editor.edit()
edits.replace(hits[0], "恶魔")
print(edits.preview())
updated = edits.apply()
assert str(updated[0].target) == "恶魔与魔鬼"
assert updated[1].target is None
assert str(units[0].target) == "魔鬼与魔鬼"
```

`wy.read(path)` and `project.units()` are also valid inputs. Check context before
selecting occurrences. `editor.concordance(source="Dämon", target_not="恶魔")`
finds units, not word alignments. Use Python for custom predicates and counts.
`apply()` returns a list, not a file or a saved project. [write](../reference/documents.md)
expects unchanged source text and writes **translations**. It is not a source editor.

## Repair one occurrence in a standalone EPUB

Translation can reuse a heading for an identical navigation label. The EPUB editing
view keeps these locations separate. This example assumes `book.epub` has a heading
called “One”. Changing only the heading is intentional.

```python
import wenyi_core as wy

book = wy.Epub.open("book.epub")
editor = book.editor()
hit = next(h for h in editor.search("One") if h.unit.role == "title")
changes = editor.edit()
changes.replace(hit, "Opening")
plan = book.edit(changes)
print(plan.preview()["changes"])
revised = plan.commit("Rename the body heading")
output = revised.export("repaired.epub")
assert revised.verify(output)["verified"]
```

Use `state_dir="private-edits"` to retain history across processes. Reopen the
original input with that folder. Check `book.spine`, `book.navigation`, `book.issues`
and real link destinations before editing structure. Use `plan.toc` for reader
navigation, not text substitution on hrefs. A new source needs matching new project
state. This adapter does not promise lossless source rewriting for other formats.

**The prose and the notes of a source stay as published.** Contents, headings, links and
metadata can be repaired, but `book.edit(changes)` refuses body text. Pass
`allow_body=True` only to revise it on purpose, for example in a finished translation
that you have only as an EPUB.

## Correct a saved translation

Use an initialized **local CLI** project, the same working directory, original input
and config. This example assumes `story.txt` contains “Alice left.” and the glossary
has no Alice yet. It changes the translation and the term in one private revision.

```python
import wenyi_core as wy

book = wy.BookWorkspace.create("story.txt", name="Names", config="config.yaml")
editor = book.editor()
unit = next(editor.search("Alice left.")).unit
changes = editor.edit()
changes.update(unit, target="爱丽丝走了。")
plan = book.edit(changes)
plan.glossary.add("Alice", "爱丽丝", type="person")
print(plan.preview()["changes"])
revised = plan.commit("Check Alice")
print(revised.id, revised.revision, revised.export("preview.txt"))
```

Only targets are writable here. A term change never implicitly rewrites prose.
A `￼` (U+FFFC) in a text stands for an image, a formula or a note. When `update`
rewrites a whole paragraph, write one where each belongs, in order. What it stands for is
the `hint` of the matching item in `unit.text.placeholders`: for a note, its text. A
`〘たかなし〙` after a Japanese word is the pronunciation printed above it. Searches skip
it, and it does not belong in a translation.
Use `revised.publish()` to inspect a proposed merge, not to save a private revision.
Approve the exact changes separately before supplying `confirm`. See
[editing and revisions](../reference/editing.md) for restore, conflicts and recovery.
