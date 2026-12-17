# Project

## Project

```python
wy.Project(path, units=None, steps=None, languages=None)
project.pending(step, tokens=1800, where=None)  # -> list[Batch]
project.units(step=None)  # -> list[Unit]
project.redo(step, where=None)  # -> int
project.write(destination, bilingual=False, source_first=False)
project.glossary  # -> Glossary
project.data  # -> MutableMapping[str, Any]
project.close()
```

Stores units and results in one SQLite file. Normally `engine.open` creates it; `wy.Project(path)`
opens an existing file without an engine, to look at it or to `redo` something. Pass the freshly
extracted units on every run. Without `units`, the file is reopened as it is. `close` releases the
file before the program ends; a `with` statement does the same. How steps work together is explained in [projects and steps](../manual/projects.md).

| Member | Meaning |
|---|---|
| `languages=` | Remembered as `(source, target)`. Opening the file for other languages is an error. |
| `steps=` | Names all steps in order. A name that is not in the list is then an error. You can insert a step later, but not swap steps that exist. |
| `pending(step, tokens=, where=)` | [Batches](#batch) of units that this step has not finished, with about `tokens` of source text each. `where` leaves units out of the step. |
| `units(step=None)` | All units with their latest translation, or with the state right after `step`. |
| `redo(step, where=)` | Discards results of this step and of later steps, so that they run again. Returns the number of units. Without `where`, the step also loses its place in the order. |
| `write(destination)` | Writes the translated document, finished or not. The extension selects the format, see [writing](documents.md#write). Only for documents that `engine.open` has read. |
| `glossary` | A [`Glossary`](glossary.md#glossary) stored in the file. Changes are saved at once. |
| `data` | A dictionary of your own JSON values. Assigning saves at once; reading returns a copy. |

Results belong to the exact source text: changed text becomes pending, and text that returns
finds its earlier translation. Saving a step again discards what later steps made of the old
text, with a logged warning. Changing a prompt, a model or `tokens` discards nothing.

## Batch

```python
batch.targets  # -> list[RichText | None]
batch.positions  # -> tuple[int, ...]
batch.terms()  # -> list[Term]
batch.recent(
    tokens=600, roles=("body", "title"), across_groups=None
)  # -> str
batch.following(roles=("body", "title"), across_groups=None)  # -> str
batch.save(targets)
batch.saved()  # -> tuple[Unit, ...]
batch.current()  # -> tuple[Unit, ...]
```

Consecutive units of one group. Iterating over a batch gives its units, so it can be passed
directly to the methods of the engine.

| Member | Meaning |
|---|---|
| `units` | The units, with the result of the previous steps as `target`. |
| `targets` | Only these results. |
| `positions` | Where the units are in `project.units()`. |
| `terms()` | The project's terms that occur in this batch. |
| `recent(tokens=, roles=, across_groups=)` | The latest translations before this batch, as text for `context=`. They come from the same group, or from anywhere before if the project holds a document; `across_groups` decides it. |
| `following(roles=, across_groups=)` | The next source text, as text for `following=`. It comes from the same group, or, if the project holds a document, also from the next chapter, unless that chapter opens with a title. `across_groups` decides it. |
| `save(targets)` | Stores one `RichText` or string per unit, all or nothing. |
| `saved()` | The same units with this step's result as `target`. An error if the batch was not saved. |
| `current()` | The same as `saved()`, or `units` before the batch was saved. The engine uses this. |
