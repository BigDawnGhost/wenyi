# Select content, not file nodes

Start with one pinned `editor`. Use `side="target"` for saved translations. A standalone
EPUB has only `side="source"`, and its prose changes only when the user asked to revise a
finished edition. Search the other side for evidence, not as a substitute for a missing
translation. `None` is pending, `""` is saved.

```python
hits = list(editor.search("个性", side=side))
for index, hit in enumerate(hits):
    print(index, hit.unit.id, hit.unit.role, hit.before[-30:], hit.text, hit.after[:30])
```

Select occurrences by meaning. For example `一个性欲者` is not a use of the noun `个性`.
Separate headings, navigation and prose in counts. Check all hits before excluding
anything. Keep the same view and the reviewed selection in memory:

```python
changes = editor.edit()
for index in selected:
    changes.replace(hits[index], "特性")
assert len(changes.preview()) == expected_count
```

Use `changes.apply()` for new in-memory units. For a pinned book bind the changes with
`plan = book.edit(changes)` and preview it separately. Never infer a file rewrite from
in-memory success. On stale input, overlapping ranges, protected objects or ambiguous
boundaries, reread the evidence; do not flatten the text or force a write.

## Terms in a saved translation

Read `workspace.glossary.get(source)` and `workspace.glossary.matching(editor.units)`.
This glossary is a detached copy. Check aliases, different people with the same name,
nicknames and deliberate shifts in register. To persist a decision, make a workspace
plan with or without text changes and use `plan.glossary` to `add`, `update` or `delete` a
term. An update with `aliases` replaces the whole list, so include those that should remain.
Delete only after a confirmed removal.

An approved mapping is not permission to rewrite existing prose. Check the two separately.
`wenyi glossary resolve` acts on the official book, not a workspace.
