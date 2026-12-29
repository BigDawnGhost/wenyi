# PDF files

A PDF stores where each letter is printed, not which lines form a paragraph. So another program has to
find the text first. There are two, and they give different results:

| | A bridge | MinerU |
|---|---|---|
| You get | The same pages with translated text: columns, figures and formulas stay in place | A book without fixed pages, such as an EPUB |
| Scanned pages | Not possible, the PDF must contain text | Recognized |
| Where it runs | On your computer | An online service, which receives your file |
| You need | To start it | A `MINERU_API_KEY` |
| In the program | `pdf=wy.PdfBridge()` | Nothing, this is the default |

This page is about the bridge. MinerU needs no further explanation: see the
[reference](../reference/documents.md#pdf).

## Start the bridge

The bridge is a program of its own, `wenyi-babeldoc-bridge`. Open a second terminal, start it there
and leave it running:

```bash
export WENYI_BABELDOC_STATE_DIR="$HOME/wenyi-bridge"
uvx --python 3.12 wenyi-babeldoc-bridge
```

The first start takes a while, because it downloads the program. The first PDF takes longer too, because
fonts and a model that recognizes the parts of a page are downloaded. The bridge is ready when it shows
the address `http://127.0.0.1:8765`.

The first line names the folder in which the bridge [remembers your files](#layout). On Windows, use
`$env:WENYI_BABELDOC_STATE_DIR = "$HOME\wenyi-bridge"`. Other ways to install it are in its
[own documentation](https://github.com/BigDawnGhost/wenyi-babeldoc-bridge/blob/main/docs/installation.md).

> [!NOTE]
> The bridge contains BabelDOC and has another license than Wenyi, the AGPL-3.0. Your program only
> sends requests to it. Do not import it, and read its license before you offer it to others.

## Translate a paper

Save this as `pdf.py`, next to a file named `paper.pdf`:

```python
# pdf.py
import wenyi_core as wy

engine = wy.Engine("deepseek", "en", "zh", genre="academic")
bridge = wy.PdfBridge(pages="1-2")
project = engine.open("paper.wenyi", "paper.pdf", pdf=bridge)

for batch in project.pending("translate"):
    targets = engine.translate(batch)
    for term in engine.extract_terms(batch, targets):
        project.glossary.add(term)
    batch.save(targets)

project.write("paper.zh.pdf")
project.write("paper.both.pdf", bilingual=True)
```

Compared with [a book](../getting-started/first-book.md), three things are new:

- `pdf=bridge` lets the bridge read the file. The program waits for it, for a long book several minutes.
- `pages="1-2"` limits everything to two pages, which is enough to judge the result. Remove it, and the
  next run translates the rest. The finished pages are kept. `"1-20,25"` and `"7-"` work as well.
- A name that ends in `.pdf` writes the pages of the original with the translation in place.
  `bilingual=True` puts both versions of a page next to each other.

Any other ending works too. `project.write("paper.zh.docx")` writes the same translation as a document
without fixed pages, and does not need the bridge.

<a id="units"></a>

## Choose what to translate

Units from a bridge know more than others. `unit.meta["page"]` is the page, counted from 1. `unit.role`
says what the text is on the page:

| `role` | Text |
|---|---|
| `"body"`, `"title"` | Paragraphs and headings |
| `"figure_caption"`, `"table_caption"`, `"table_footnote"`, `"formula_caption"` | Text that belongs to a figure, table or formula |
| `"abandon"` | Page headers, footers and the like |
| Another name, such as `"fallback_line"` or `"unknown"` | Text the bridge could not assign |

All of it is translated, but only paragraphs and headings serve as context. A caption in the middle of
a sentence does not disturb it. To leave something out, use `select`:

```python
def wanted(unit):
    return unit.meta["page"] < 30 and unit.role != "abandon"


project = engine.open("paper.wenyi", "paper.pdf", pdf=bridge, select=wanted)
```

Chapters come from the bookmarks of the PDF, so `unit.meta["chapter_title"]` works as in a book. A PDF
without bookmarks is one chapter.

## Links and italics cost requests

Formulas are placeholders. They travel with the sentence, and the bridge prints the original again. Links
and words in another style have to be found in the translation. Citations and variables usually stand
there unchanged and are found for free; each translated phrase needs one small request. If you can do
without them:

```python
for batch in project.pending("translate"):
    batch.save(engine.translate(batch, align=False))
```

Then these words look like the rest of their paragraph, and links in it cannot be clicked.

<a id="layout"></a>

## What is kept where

| Place | Content | If you delete it |
|---|---|---|
| `paper.wenyi` | Your translations | They are lost |
| `paper.wenyi.files` | What the bridge found in the PDF | The bridge reads the PDF again |
| `WENYI_BABELDOC_STATE_DIR` | The exact layout of every PDF the bridge has read | The same |

So nothing you paid for depends on the bridge. If it has lost the layout, or if a newer version cannot
use it, `project.write` lets it read the PDF again and continues. Without `WENYI_BABELDOC_STATE_DIR` the
bridge uses a temporary folder, and this happens after each restart of your computer.

A newer version may divide the text differently. Then `project.write` stops instead of guessing. Run the
whole program again: it translates the paragraphs that changed, and keeps the others.

The bridge never deletes a layout by itself. When your PDFs are finished, stop it first, and then delete its
folder.

## Look at the result

Open the new PDF and compare a few pages. Some things are not perfect:

- The translation has to fit into the space of the original, so it may be printed smaller.
- A formula the model lost is left out, with a warning in the log. The sentence may then say something else.
- Text in pictures and the bookmarks stay in the original language. A bilingual PDF has no bookmarks.
- Lines that are drawn on the page, such as the underline of a link, stay where they were.

The [format reference](../../reference/formats.md#babeldoc) describes the details.

## When it does not work

Errors of the bridge are `wenyi_core.formats.pdf_bridge.BabeldocBridgeError`. Finished translations are
always in the project, so correct the cause and run the program again.

| Message | What to do |
|---|---|
| `Cannot connect to BabelDOC bridge` | Start it. If it uses another address, pass that: `wy.PdfBridge("http://127.0.0.1:9000")`. The bridge has no password, so do not make it reachable from the internet. |
| `only scanned images` | Leave out `pdf=` to use MinerU, or add a text layer with an OCR program. |
| `extract request failed: timed out` | The PDF needs more than ten minutes. Pass more seconds, such as `wy.PdfBridge(timeout=3600)`, or fewer `pages`. |
| `could not typeset translation on page 7` | A translation is too long for its place. [Do this page again](projects.md#redo) with a prompt that asks for short sentences. |
| `divides its text differently` | Run the whole program again, see [above](#layout). |

## In the built-in workflow

[`wy.BookWorkflow`](built-in-workflow.md) uses the bridge as well, but with the settings of the applications
instead of `wy.PdfBridge`:

```python
workflow = wy.BookWorkflow(
    engine,
    folder="paper-work",
    review=False,
    pdf_backend="babeldoc",
    babeldoc_pages="1-2",
)
workflow.run("paper.pdf", "paper.zh.pdf")
```

`babeldoc_bridge_url` and `babeldoc_timeout` are the other two
[settings](../../reference/configuration.md#pipeline). The workflow does not let the bridge read a
PDF a second time. Keep the folder of the bridge until the book is finished.
