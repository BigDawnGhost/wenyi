# Text and units

## Unit

```python
wy.Unit(text, meta=None, id="", group="", role="body", target=None)
```

One piece of text to translate. Units cannot be modified; use `dataclasses.replace`.

| Member | Meaning |
|---|---|
| `text` | The source, as `RichText`. Strings are converted. |
| `meta` | Yours. The engine stores it and never reads it. |
| `id` | Ties saved work to this entry. Must be unique. Without it, a unit is recognized by its text. |
| `group` | A batch contains units of one group only. Context does not cross groups, except between the chapters of a document. |
| `role` | Only `"body"` and `"title"` serve as context. Other names are yours to choose. |
| `target` | The translation, or `None`. |
| `output` | The target, or the source if there is none. Write this. |

To store units in a project, `meta` must consist of plain JSON values.

## RichText

```python
wy.RichText(text, placeholders=(), spans=(), unresolved=(), readings=False)
text.render(placeholder=None, span=None, text=None)  # -> str
text.iter_runs()  # -> Iterator[TextRun]
text.with_fallback()  # -> RichText
text.items  # -> tuple[Placeholder | Span, ...]
```

Text with spans and placeholders positioned in it. The engine accepts plain strings as well and
returns `RichText`. Use [`RichTextBuilder`](#richtextbuilder) or [`protect`](#protect) to
make one.

| Member | Meaning |
|---|---|
| `str(...)` | Readable text: no styles, and only placeholders whose data is a string are shown. |
| `render(placeholder=, span=, text=)` | Writes the text in your format's syntax. The functions render an object, wrap a span and escape literal text. |
| `iter_runs()` | Yields consecutive [`TextRun`](#textrun) objects in reading order. Skips `unresolved` items; use `text.with_fallback().iter_runs()` to append missing objects. |
| `unresolved` | On a translation, the spans and placeholders of the source without a reliable position. A span around the whole source is never among them: it is around the whole translation. `render` leaves them out, and logs a warning if one is an object other than a note. |
| `with_fallback()` | Appends unresolved placeholders to the end and drops unresolved spans. |
| `items` | All placeholders and spans. |
| `readings` | Whether `〘…〙` in this text is pronunciation printed above a word. `read` sets it. |

## TextRun

```python
wy.TextRun(text, start, end, spans=(), placeholder=None)
```

An immutable part of a `RichText`. A new run starts whenever a span begins or ends.
Each placeholder gets a run of its own. Plain text gives one run; empty text gives none.

| Field | Meaning |
|---|---|
| `start`, `end` | Character offsets in `RichText.text`, with `end` excluded, as in a Python slice. |
| `text` | The literal slice, or `""` for a placeholder. |
| `spans` | A tuple of the original `Span` objects covering the run, outermost first. Their ranges, keys and data are unchanged. |
| `placeholder` | `None` for literal text. Otherwise the original `Placeholder`, which occupies one `OBJECT_CHAR` even when its data is a string. |

## RichTextBuilder

```python
builder.text(value)  # -> RichTextBuilder
builder.placeholder(data, hint="", note=False)  # -> RichTextBuilder
builder.open(data)  # -> RichTextBuilder
builder.close()  # -> RichTextBuilder
builder.build()  # -> RichText
```

Assembles `RichText` in reading order. `open` starts a span and `close` ends the latest one.
The methods can be chained.

## Span

```python
wy.Span(start, end, data=None, key="")
```

A styled or linked range of the text. Spans may nest but not cross. `data` is yours, such as
a tag name or a link target.

## Placeholder

```python
wy.Placeholder(data=None, hint="", key="", note=False)
```

An object that the model moves but never rewrites.

| Field | Meaning |
|---|---|
| `data` | Yours: what you need to write the object again. A string is also shown to the model. |
| `hint` | What the model is told the object stands for. |
| `note` | True for something attached to the words before it, such as a footnote number. The model translates without it, and the engine places it. |

`key` identifies a span or placeholder in its translation. The builder assigns it.

## protect

```python
wy.protect(text, pattern)  # -> RichText
```

Turns every match of a regular expression into a placeholder, with the matched text as data.

## split_text

```python
wy.split_text(text, max_tokens)  # -> list[str]
```

Splits a long text at the ends of sentences into parts of at most `max_tokens` tokens. A
sentence that is longer still is split within itself. Text that fits is one part, and joining
the parts gives the text back exactly. The built-in workflow keeps a long paragraph in such
parts, and `Translator` splits a unit that is too long for one request the same way.

## sample_text

```python
wy.sample_text(units, tokens=6000, windows=5, labeled=True)  # -> str
```

Chooses about `tokens` tokens of running text that stand for all of `units`, such as for
`Analyst.analyze`. Only units with the role `"body"` count, unless there are none, so a contents
page, notes and the pages around the text are left out; a plain string counts as body. A body that
fits is returned whole. Otherwise the sample is `windows` passages from evenly spread points: for
five, at 10, 30, 50, 70 and 90 percent of the body. A passage is consecutive units of one `group`
and is cut only at the end of a sentence. With `labeled`, each passage begins with a line that gives
its position and the nearest title before it. `describe_style` reads such a sample. To detect the
language, the built-in workflow reads one passage from the middle without a label:
`wy.sample_text(units, 400, windows=1, labeled=False)`.

## join_text

```python
wy.join_text(parts, translations)  # -> str
```

Joins the translations of the parts of one text. A model leaves out the white space at the
edges of what it translates. It is put back between two translations where the parts had it,
and after a sentence when text without spaces became text with them. Nothing else changes.

## chapter_texts

```python
wy.chapter_texts(units)  # -> dict[str, str]
```

The text each `group` is summarized from, by group. It holds the units with the role `title`
or `body`, in order and one per line. Notes, image descriptions, captions and page headers are
left out, and so is a group without a `body` unit, such as a page with only a heading.
`Engine.summarize` and the built-in workflow summarize chapters from this text.

## OBJECT_CHAR

The character U+FFFC, which occupies the position of each placeholder in `RichText.text`.
