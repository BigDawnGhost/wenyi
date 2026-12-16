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

## BookResult

```python
wy.BookResult(files=(), issues=())
```

`files` are the documents written. `issues` are the review findings that remain.
