# Write a format

A format is code at both ends of your program: the first part turns a file into a list of
units, the last part turns the units into a file. There is no class to derive from and nothing
to register. The programs for [subtitles and game text](../getting-started/rich-text.md) are
complete examples. Documents such as EPUB and Word already have
[`read` and `write`](../reference/documents.md).

## Read

- Return the units in reading order. The order decides what serves as context.
- Make a unit as large as a paragraph, or whatever your readers see as one piece. The engine
  itself splits text that is too long for one request, and joins it again.
- Put everything you need for writing into `meta`, such as a timing or a position.
- Put only plain JSON values in `meta` and in the data of spans and placeholders:
  dictionaries with string keys, lists, strings, numbers, booleans and `None`. The project
  refuses anything else, such as a tuple.

Three optional arguments help the engine:

| Argument | Use it for |
|---|---|
| `role` | Set `"title"` for headings. Use a name of your choice, such as `"label"`, for text that should not serve as context. The default is `"body"`. |
| `group` | Text that belongs together, such as a scene or a chapter. Batches do not cross groups, and context does so only between the chapters of a document. |
| `id` | Entries with a name of their own. It must be unique. Without it, a unit is recognized by its text, and repeated texts by their order. |

## Protect what is not text

Everything in the text of a unit may be translated. Take the rest out:

| In your format | Use |
|---|---|
| A tag around words: italics, a link, a color | `builder.open(data)` … `builder.close()` |
| A variable, formula or image inside the sentence | `builder.placeholder(data)`, or `wy.protect(text, pattern)` for a simple syntax |
| A mark attached to the words before it, such as a footnote number | `builder.placeholder(data, note=True)` |

`data` is yours: put in what you need to write the item again. If it is a string, the model
sees it, which helps with a name such as `{player}`. Otherwise pass `hint=`, for example
`hint="photo of the harbor"`.

A placeholder travels with the sentence. A note does not: the model translates without it,
and the engine finds its place afterwards. This keeps note numbers from disturbing the
wording.

```python
builder = wy.RichTextBuilder()
builder.text("See ")
builder.open({"link": "map.html"})
builder.text("the map")
builder.close()
builder.placeholder("<br>", hint="line break")
builder.text("before you go.")
text = builder.build()
```

Files contain mistakes. If a tag is opened but never closed, `build` stops with an error. It is
better to keep such text as it is, `wy.Unit(line)`, than to guess.

## Write

Write `unit.output`. It is the translation, or the source while there is none, so an
unfinished project can be written too.

`output.render(...)` turns rich text into your syntax. It calls functions of yours for the parts
that are not plain text:

```python
def add_link(words, data):
    return f'<a href="{data["link"]}">{words}</a>'


line = text.render(span=add_link)
```

`placeholder=` takes a function that writes an object, and `text=` one that escapes ordinary
text. An object whose data is a string needs no function. Decide what happens to items that
have no reliable position:

- `output.with_fallback().render(...)` appends lost objects to the end and drops lost
  styles. Use it when a missing object would be an error, as in game text.
- `output.render(...)` leaves both out, and logs a warning about objects.
- `output.unresolved` lists them, for a rule of your own.

If your writer builds a paragraph one piece at a time instead of producing a string,
use `iter_runs()`. For the example above, only `the map` carries the link, and the line
break is a separate object:

```python
for run in text.iter_runs():
    styles = [span.data for span in run.spans]
    if run.placeholder is not None:
        print("object", run.placeholder.data, styles)
    else:
        print("text", run.text, styles)
```

Each [`TextRun`](../reference/text.md#textrun) includes all spans that apply to it.
If the whole sentence is bold, `the map` carries both bold and the link.

## Check it

First leave out the translation: read the units, write them at once, and compare the new file
with the original. `unit.output` is the source text then, so both must be the same.

Then translate a file with the [pretend model](../getting-started/setup.md#dry-run) and look
at what a real one would see.
