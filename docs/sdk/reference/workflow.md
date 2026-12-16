# Built-in workflow

## BookWorkflow

```python
wy.BookWorkflow(
    engine,
    folder=...,
    select=None,
    note_context=True,
    steps=None,
    **settings,
)
workflow.run(
    source, destination, bilingual=False, progress=None
)  # -> BookResult
workflow.translate(source, progress=None)
workflow.review(source, progress=None)  # -> BookResult
workflow.export(source, destination, bilingual=False)  # -> BookResult
```

The book workflow of the applications as one object: preparation, translation, polishing,
review, correction and export. Models, languages, prompts, genre and readings are those of the
engine. How to use the options is explained in
[change the built-in workflow](../manual/built-in-workflow.md).

| Method | Meaning |
|---|---|
| `run(source, destination)` | Does everything that is still to do and writes the result. |
| `translate(source)` | Prepares and translates only. |
| `review(source)` | Reviews a completely translated book and corrects it. |
| `export(source, destination)` | Writes the current state, finished or not, without asking a model. |

`bilingual=True` adds `-bi` to the file name.

| Option | Meaning |
|---|---|
| `folder` | Where progress is kept. This is book state, not a project file. |
| `select` | A function that decides for each unit whether it is translated, as in `engine.open`. A rejected unit takes part in no step and is written in its source text, even if it was translated before. |
| `note_context` | `False` leaves the text of a note out of the request for the sentence that refers to it. |
| `steps` | A dictionary from a [step](steps.md) class to your subclass, which is used instead |
| Any other keyword | A setting of the [`pipeline` section](../../reference/configuration.md#pipeline) |

Changed choices apply to what is not translated yet, except `select`, which also decides what
translated text is written. A prompt for a task that the settings switch off raises `ValueError`.

## BookExport

```python
wy.BookExport(
    state,
    original,
    format=None,
    bilingual=False,
    source_first=False,
    preserve_source_style=False,
    about_page=True,
)
export.format
export.policy
export.check(destination)
export.write(destination=None, pdf_timeout=600.0)  # -> str
```

Writes the book state of the built-in workflow, or of [your copy of it](../manual/own-workflow.md),
one edition at a time. `workflow.export` and the applications write through it. Creating it reads
the whole state and decides the format and the language plan, but writes nothing: an impossible
choice fails before any file exists.

| Argument | Meaning |
|---|---|
| `state` | The book state, as `wenyi_core.storage` opens it, or a snapshot of it |
| `original` | The unchanged file the book was read from |
| `format` | `"epub"`, `"docx"`, `"html"`, `"markdown"`, `"txt"` or `"pdf"`. Without it, HTML and DOCX stay as they are, a PDF read with a bridge becomes a PDF, and anything else an EPUB. |
| `bilingual`, `source_first` | Writes source and translation together, with the translation or the source first |
| `preserve_source_style`, `about_page` | As [`output.bilingual_preserve_source_style` and `output.about_page`](../../reference/configuration.md#output) |

| Member | Meaning |
|---|---|
| `format` | The format that will be written |
| `policy` | The language plan of this edition. The built-in workflow keeps it in the book state before writing. |
| `check(destination)` | Raises `ValueError` if `destination` is the original or a file made from it. `write` checks this itself; call it when you write to a temporary file first. |
| `write(destination)` | Writes the edition and returns its path. Without a destination it goes to `output/` beside the original, as `book.zh.epub`. `pdf_timeout` is how many seconds the bridge may take to write a PDF. |

## BookResult

```python
wy.BookResult(files=(), issues=())
```

`files` are the documents written. `issues` are the review findings that remain.
