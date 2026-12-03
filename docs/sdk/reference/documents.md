# Reading and writing

`engine.open` and `project.write` use these functions. Call them yourself to look at the units of a
document, or to work without a project.

## read

```python
wy.read(path, cache=None)  # -> list[Unit]
```

Extracts units from EPUB, DOCX, HTML, FB2, PDF, Markdown and text files.

| Field | Value |
|---|---|
| `group` | `"chapter 0"`, `"chapter 1"` and so on; `"titles"` for contents and book titles that no heading repeats, which come last |
| `role` | `"title"` for headings, `"note"` for the text of footnotes, `"attribute"` for text such as an image description, otherwise `"body"` |
| `meta` | `{"chapter": 0, "chapter_title": "One", "segment": 3}`, or `{"title": ...}` in the group `"titles"` |

Notes, formulas and images become placeholders. Links become spans, and so do
the character styles of HTML and DOCX files. In an EPUB, the style of single words, such as one word in
italics, is lost in the translation.

## write

```python
wy.write(
    units,
    destination,
    original=...,
    target=...,
    source="auto",
    bilingual=False,
    source_first=False,
    cache=None,
)
```

Puts the translations into a copy of the original. The destination's extension selects the
output: `.epub`, `.docx`, `.html`, `.htm`, `.md`, `.markdown` or `.txt`. It need not be the
format of the original.

| Argument | Meaning |
|---|---|
| `units` | The translated units. They may be missing or untranslated; their source text remains. |
| `original` | The same, unchanged file that was read |
| `target`, `source` | The languages. `source` is only needed for bilingual output. |
| `bilingual`, `source_first` | Writes source and translation together, with the translation or the source first |

Items that are still `unresolved` follow the format's own fallback: notes move to the end of
the paragraph, styles are placed approximately or dropped, and a formula or image is left out
with a warning. The [format reference](../../reference/formats.md) describes what each format
preserves.

<a id="pdf"></a>

## PDF

PDF input is first converted to an EPUB by the MinerU service. This needs a `MINERU_API_KEY`,
sends the file to that service, and takes a while. `engine.open("book.wenyi", "book.pdf")` keeps
the converted book in the folder `book.wenyi.files`. With `read` and `write`, name a `cache` folder
in both calls. PDF is not an output format:

```python
units = wy.read("book.pdf", cache="book-cache")
wy.write(
    units,
    "book.zh.epub",
    original="book.pdf",
    target="zh",
    cache="book-cache",
)
```
