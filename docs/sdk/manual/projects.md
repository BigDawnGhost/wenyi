# Projects and steps

A project file holds your units and the results of every step. This page explains how
several steps work together in one file. For the basic loop, see
[save your progress](../getting-started/save-progress.md).

## Steps are layers

Each step lays its results over those of the steps before it. A batch from
`pending("polish")` has units whose `target` is the result of `"translate"`. Reading the
project shows the top layer:

| Source | `translate` | `polish` | `review` | `project.units()` shows |
|---|---|---|---|---|
| Line A | first version | better version | corrected | corrected |
| Line B | first version | left out by `where` | not reached yet | first version |

Nothing is lost, and you can compare two layers. This works with the project file of
[review.py](review.md):

```python
import wenyi_core as wy

project = wy.Project("review.wenyi")
for before, after in zip(
    project.units("translate"), project.units("polish")
):
    if str(before.target) != str(after.target):
        print(before.target)
        print(f"  → {after.target}")
```

## Leave something out

Write a function that answers yes or no for a unit, and pass it as `where`:

```python
def is_long(unit):
    return len(str(unit.text).split()) > 2


batches = project.pending("polish", where=is_long)
```

A unit that is left out keeps the result of the layer below. Nothing else has to be recorded.

<a id="order"></a>

## The order of steps

Unless you give an order, a new step goes on top when you first ask for its `pending`
batches. With several steps it is safer to name them all:

```python
steps = ["translate", "polish", "review"]
project = engine.open("review.wenyi", "story.txt", steps=steps)
```

Now a misspelled step name is an error instead of a new step. You can also insert a step
into the list later. The results you have stay, until the new step saves something below
them: what was built on the old text is then discarded, with a warning in the log.

<a id="redo"></a>

## Do something again

`project.redo("polish")` discards the results of that step, and of all later steps, because
they were built on it. `where=` limits this to some units. A changed prompt or model never
discards anything by itself; a changed source text does.

## Remember other things

`project.data` is a dictionary in the same file, for any JSON value: a synopsis, a report, a
note that something has been done. `project.glossary` is a [glossary](glossary.md) in the
same file.

```python
project.data["checked by"] = ["Alice"]
```

Reading returns a copy. After changing a list or dictionary you read, assign it again.

## When something goes wrong

If a request fails, because the network is down or the key was rejected, the program stops with an
error. Nothing is saved for that batch, so run the program again to continue.

If the model does reply, but with something unusable, the methods differ. `translate` asks again
and in the end raises an error, and so does `review` at once. Methods that improve something you
already have, such as `polish`, log a warning and keep it. The
[reference](../reference/errors.md#unusable-replies) lists all of them.

One gap is worth knowing about. Saving a batch and what you do after it are two separate
moments. If the program stops between them, the batch counts as finished and will not be
visited again. So do what every batch needs before you save it, such as
[extracting terms](../getting-started/consistent-names.md).

## One file, one purpose

Use one project file per target language and per program. The engine refuses a file that belongs
to other languages. The applications keep their own
book state: they do not see your project files, and `wy.Project` does not open theirs.
