# Work on a saved local translation

Use `wenyi -c CONFIG status INPUT --json` to confirm the official project.
`wy.BookWorkspace` requires that same original input, configuration, working directory
and initialized target, not an exported translation, Desktop project or `.wenyi` file.

```python
import wenyi_core as wy

copies = wy.BookWorkspace.list_workspaces(path, config=config)
```

For a new task use `workspace = wy.BookWorkspace.create(path, name=task, config=config)`.
To continue, use `wy.BookWorkspace.open(path, workspace_id, config=config, revision=n)`.
Ask rather than guessing between copies. `workspace.fork(name)` creates a separate
revision zero. Inspect `workspace.history()` and `workspace.decisions` first.

Use `editor = workspace.editor()` for [content and terms](glossary.md). Prepare one
batch with `plan = workspace.edit(changes)` or `workspace.edit()` without text edits.
Use `plan.decide(topic, decision, reason=reason, evidence=[unit.id])` for editorial
reasoning, not model instructions. Inspect `plan.preview()["changes"]`
and `["warnings"]`: `position_not_preserved` names notes, links or styles the edit displaced.
Prefer precise replacements there, or place the note with `￼`. After approval
use `new = plan.commit(summary)`. `new.diff()` compares against the frozen baseline.
On conflict or missing receipt, inspect history and actual content before retrying.

`new.export(destination, bilingual=True)` returns the actual paths of both previews.
Compare the requested editions. `new.restore(n)` appends an earlier view without
removing later history or charges. For offline review, `plan.to_json()` records exact
changes for `workspace.load_plan(data)`. `workspace.handoff()` includes private book text;
only share it on explicit request. Neither export nor commit publishes to the project.

## Separate approvals

- Only after explicit cost approval: `workspace.run("translate", allow_model=True)` or
  `workspace.run("review", allow_model=True)`. Use `autofix=True` only when requested.
  Inspect `workspace.runs()` for interrupted attempts and `new.report()` on a workflow
  revision. A retry must use the same input, revision, settings and arguments.
- `proposal = new.publish()` only previews. Optionally pass `only=[location_id, ...]`.
  Present changes, warnings and conflicts. Stop on any conflict: somebody else changed that
  location since this workspace last published it. Repeated publication is normal. Only after the user
  approves that exact proposal repeat with the same selection and
  `confirm=proposal["approval"]`. Never auto-confirm a changed preview.
- Inspect `new.publications()`. `new.undo(publication_id)` previews a reversal; the
  same approval requirement applies. `wy.BookWorkspace.recover(path, config=config)`
  only finishes an already approved interrupted publication.
