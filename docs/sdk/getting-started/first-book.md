# Your first book

You do not have to write the reading and writing of EPUB or Word files yourself. Give `engine.open`
the name of a document, and it reads it. `project.write` puts the translations into a copy. This
works for EPUB, DOCX, HTML, FB2, Markdown and text files. [PDF files](../manual/pdf.md) work as well,
with the help of another program.

Save this as `book.py`, next to a book named `book.epub`:

```python
# book.py
import wenyi_core as wy

SKIPPED = ["Copyright", "References", "Index"]


def wanted(unit):
    return unit.meta["chapter_title"] not in SKIPPED


engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("book.wenyi", "book.epub", select=wanted)

# Read the book once, so that the first page already knows the last one.
if not project.data.get("synopsis"):
    project.data["synopsis"] = engine.summarize(project)
synopsis = project.data["synopsis"]

# Translate it, and learn names on the way.
for batch in project.pending("translate"):
    targets = engine.translate(batch, synopsis=synopsis)
    for term in engine.extract_terms(batch, targets):
        project.glossary.add(term)
    batch.save(targets)

project.write("book.zh.epub")
```

> [!WARNING]
> A book means hundreds of paid requests. Try one chapter first, as shown below, before you run it.

Names are learned on the way, [as before](consistent-names.md). Only two things are new:

- **Leaving chapters out.** `select` takes a function that answers yes or no for each paragraph. What
  you leave out keeps its source text in the new book.
- **The synopsis.** A person reads a book before translating it, so the program does too.
  `engine.summarize` summarizes each chapter, and then the summaries. The result goes into every
  request. `project.data` is a dictionary in the project file, so the book is read only once. If the
  model's reply cannot be used, the synopsis is empty. The program then translates without it, and
  asks again on the next run.

## Try one chapter first

Put this function above the translation loop:

```python
def one_chapter(unit):
    return unit.group == "chapter 3"
```

Then change `project.pending("translate")` to `project.pending("translate", where=one_chapter)`.
Chapters are counted from 0, and the first ones are often only a cover and a title page. Remove
`where` again, and the next run translates the rest. The summary always reads the whole book.

Every note and every translated phrase with a link or a style of its own costs one small alignment
request. Textbooks have many of them, so they cost more.

## Where to go next

You have met every part of the SDK. From here, read what you need:

| I want to | Page |
|---|---|
| Use another model, or several | [Choose models](../manual/models.md) |
| Translate a format of my own | [Write a format](../manual/formats.md) |
| Change what the model is told | [Prompts and context](../manual/prompts.md) |
| Settle names before translating, or decide between two | [Glossaries](../manual/glossary.md) |
| Translate a PDF and keep its pages | [PDF files](../manual/pdf.md) |
| Translate Japanese fiction | [Japanese: readings and forms of address](../manual/japanese.md) |
| Improve and check the result | [Polish, review and correct](../manual/review.md) |
| Run several steps over one text | [Projects and steps](../manual/projects.md) |
| Be faster | [Several batches at once](../manual/concurrency.md) |
| Use the official workflow for books | [Change the built-in workflow](../manual/built-in-workflow.md) |
