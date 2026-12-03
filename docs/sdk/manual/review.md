# Polish, review and correct

A second look often improves a translation. In this program each look is a step of its own.
It translates a text file; save any English story as `story.txt`.

```python
# review.py
import wenyi_core as wy

engine = wy.Engine("deepseek", "en", "zh")
steps = ["translate", "polish", "review"]
project = engine.open("review.wenyi", "story.txt", steps=steps)

for batch in project.pending("translate"):
    batch.save(engine.translate(batch))

for batch in project.pending("polish"):
    batch.save(engine.polish(batch))

for batch in project.pending("review"):
    issues = engine.review(batch)
    for issue in issues:
        print(batch.units[issue.index].text)
        print(f"  {issue.type}: {issue.detail}")
    batch.save(engine.revise(batch, issues))

project.write("review.txt")
```

The three loops share one project file, and each one sees the result of the loop before it.
[Projects and steps](projects.md) explains how.

## Polish

`polish` improves wording and flow. It sees the source, so it can keep the meaning. Links and
italics move with their words, as after `translate`.

For passages that matter most, `engine.translate(batch, precise=True)` writes three independent
drafts and merges them. It costs four requests where a normal translation needs one.

## Review and correct

`review` compares source and translation and returns issues. It changes nothing. `revise` rewrites
the units that have an issue and returns all others as they were. Since both give you ordinary
Python values, you can put your own judgment between them: drop some kinds of issue, or ask a
person.

```python
issues = engine.review(batch)
serious = []
for issue in issues:
    if issue.type in ("missing", "mistranslation"):
        serious.append(issue)
targets = engine.revise(batch, serious)
```

<a id="evidence"></a>

## Check issues against the whole work

A reviewer that sees one batch can be wrong about a name that was introduced ten chapters
earlier. `verify` looks such things up before anyone acts on them. It needs the whole project, and
issues that say where in the project they are:

```python
from dataclasses import replace

issues = []
for batch in project.pending("review"):
    for issue in engine.review(batch):
        issues.append(replace(issue, index=batch.positions[issue.index]))

units = project.units()
for issue in engine.verify(project, issues):
    if issue.verified:
        print(units[issue.index].text, issue.detail)
```

`review` counts from the start of the batch. `batch.positions` says where its units are in the
project, and `replace` makes a copy of the issue with that position.

Issues that turn out to be wrong are dismissed, and contradictory suggestions for one name are
settled. An issue that could not be checked is returned with `verified=False`; this program ignores
those. Finished checks are kept in the project, so they are not paid for again if a later request
fails.
