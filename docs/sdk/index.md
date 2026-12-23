# Python SDK

The translation engine behind Wenyi's applications is an ordinary Python package. You can
use it to translate a format that Wenyi does not know, to decide yourself how a text is
translated, or to change parts of the official book workflow.

```python
import wenyi_core as wy

engine = wy.Engine("deepseek", "en", "zh")
print(engine.translate(["The ferry leaves at nine."])[0])
```

A whole book is not much longer. This program can be stopped and started again at any time:

```python
import wenyi_core as wy

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("book.wenyi", "book.epub")
for batch in project.pending("translate"):
    batch.save(engine.translate(batch))
project.write("book.zh.epub")
```

> [!NOTE]
> The SDK is experimental: names and parameters may change between releases.
> Pin the `wenyi-core` version your program uses.

Do you only want to translate a book? The [applications](../guide/index.md) need no programming.
For corrections without a model, start with [Edit content](manual/editing.md).

## Three ways to use it

| You want | Use | Start here |
|---|---|---|
| To decide the order of work, add your own steps, or translate something that is not a book | A loop of your own, as above | [Key concepts](getting-started/key-concepts.md) |
| The official result for a whole book, with some things done your way | `wy.BookWorkflow` | [Change the built-in workflow](manual/built-in-workflow.md) |
| To rebuild the official workflow itself | A copy of it | [Write your own workflow](manual/own-workflow.md) |

All three use the same engine, so an improvement you find in one works in the others.

## How this documentation is organized

- **Getting started** is read in order. It begins with a short film scene and ends with a whole
  book. The programs run from top to bottom and are complete: copy one into a file and start
  it. If you have written a `for` loop in Python, you know enough. You do not need to know
  how language models or Wenyi's internals work.
- The **manual** has one page per topic, in no particular order: how to do something, and
  what each choice costs. Read the pages you need.
- The **reference** lists every public name with its arguments. Use it to look something up.

To work on the engine itself, read the [architecture](../development/architecture.md#engine).

`wenyi-core` is licensed under [GPL-3.0-only](../../LICENSE). Read its terms before you
distribute a program that contains it or code copied from it.
