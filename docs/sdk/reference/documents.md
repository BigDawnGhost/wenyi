# Reading and writing

`engine.open` and `project.write` use these functions. Call them yourself to look at the units of a
document, or to work without a project.

## read

```python
wy.read(path, cache=None, pdf=None)  # -> list[Unit]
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
    pdf=None,
)
```

Puts the translations into a copy of the original. The destination's extension selects the
output: `.epub`, `.docx`, `.html`, `.htm`, `.md`, `.markdown` or `.txt`. It need not be the
format of the original. A PDF that was read with a [bridge](#pdf) can also be written as `.pdf`.

| Argument | Meaning |
|---|---|
| `units` | The translated units. They may be missing or untranslated; their source text remains. |
| `original` | The same, unchanged file that was read |
| `target`, `source` | The languages. `source` is only needed for bilingual output. |
| `bilingual`, `source_first` | Writes source and translation together, with the translation or the source first |
| `cache`, `pdf` | Only for a [PDF](#pdf): the same values as in `read` |

Items that are still `unresolved` follow the format's own fallback: notes move to the end of
the paragraph, styles are placed approximately or dropped, and a formula or image is left out
with a warning. The [format reference](../../reference/formats.md) describes what each format
preserves.

<a id="pdf"></a>

## PDF

A service reads a PDF. This takes a while, so the result is kept in a folder and used again for the
same file. `engine.open("book.wenyi", "book.pdf")` names it `book.wenyi.files`. With `read` and
`write`, name a `cache` folder in both calls:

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

Without `pdf=`, as here, the MinerU service converts the PDF to an EPUB. This needs a
`MINERU_API_KEY` and sends the file to that service. The pages are not kept, so the PDF cannot be
written as PDF.

With `pdf=`, a bridge reads it. [PDF files](../manual/pdf.md) explains the difference and how to start
one:

```python
wy.PdfBridge(url="http://127.0.0.1:8765", pages=None, timeout=600.0)
```

| Argument | Meaning |
|---|---|
| `url` | The address of a running `wenyi-babeldoc-bridge` |
| `pages` | Only these pages, counted from 1: `"1-20,25"` |
| `timeout` | How many seconds reading or writing the PDF may take |

Pass it as `pdf=` to `engine.open`, or to both `read` and `write`. It has no effect on other formats. The
units of such a PDF have two additions: `meta` contains the `page`, counted from 1, and `role`
is [the kind of text on the page](../manual/pdf.md#units) if it is neither a heading nor a paragraph.

The bridge is asked once for each file and choice of `pages`, and again when a PDF is written. If it can
no longer use the layout it remembered, `write` lets it read the PDF again. If the text is divided
differently then, `write` raises an error, and the next `read` or `engine.open` returns the new units.

## book_title

```python
wy.book_title(path)  # -> str
```

Gives the title of a book without reading its chapters. EPUB and FB2 files name the book in their
metadata. An EPUB without one, like every other format, is named after the file. The
[built-in workflow](workflow.md) keeps the progress of a book in a folder named after this title,
so it finds the book again after the file is renamed.
