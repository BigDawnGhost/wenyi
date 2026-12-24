# Change the built-in workflow

The official workflow for books does more than a short loop: it studies the style, records
contradictory terms, translates all titles together, reviews the whole book in several rounds
and corrects it. `wy.BookWorkflow` runs all of this and lets you change the parts you care
about:

```python
# workflow.py
import wenyi_core as wy

SKIPPED = ["Copyright", "References", "Index"]


# Leave some chapters and all footnotes in the original language.
def wanted(unit):
    return unit.meta["chapter_title"] not in SKIPPED and unit.role != "note"


engine = wy.Engine(
    "deepseek",
    "en",
    "zh",
    prompts={
        "translate": "Keep the names of ships in English.",
        "polish": "Prefer short sentences.",
    },
    readings="ignore",
)
workflow = wy.BookWorkflow(
    engine, folder="book-work", select=wanted, review=False
)
result = workflow.run("book.epub", "book.zh.epub")
print(result.files)
```

Models, languages, prompts and readings belong to the engine, as in your own loop.

`folder` keeps all progress; run the program again to continue. It has the same format as
the state of the CLI, so with `paths.state_dir` set to this folder, commands such as
`wenyi status` can read it.

<a id="select"></a>

## Leave parts out: `select`

`select` receives each paragraph as the same `Unit` that `wy.read` returns, and answers
whether to translate it. The program looks at the chapter title and at the role `"note"`,
which marks the text of footnotes. The text itself works as well:
`"©" not in str(unit.text)`. A long paragraph, which the workflow translates in parts, is
still shown whole, and the answer applies to all of it.

What you reject is written in its source text. It takes part in no step, so it costs nothing.
You can change your mind later, even after the book is finished. Run again with another
`select`: paragraphs that are now wanted are translated, or continued where they stopped, and
paragraphs that are now rejected are written in the source text again. Their translation is
not deleted. It comes back, without a request, when they are wanted again. Such a run makes
the summaries of the changed chapters again. `export` asks nothing: it writes the book with
the `select` you pass, and does not remember it. Without `select`, the choice of the last
run stays in force.

## Change the wording, the models, the readings

These are settings of the engine: [prompts](prompts.md), [models](models.md) and
[readings](prompts.md#readings). They use the same names as in your own loop, such as
`prompts={"translate": ...}` and `models={"extract_terms": ...}`.

New wording applies to what is not done yet. Finished text is not translated again. The
summaries are made again if you change the prompt for `summarize`, and the review if you change
that for `review`.

## Notes

The text of a footnote is normally shown with the sentence that refers to it.
`note_context=False` leaves it out. To leave footnotes untranslated, use `select` as in the
program.

<a id="steps"></a>

## Replace a step: `steps`

Sometimes wording is not enough, and you want your own code in the middle of the official
workflow. This is the one place where you write a class. Behind each method of the engine there is a
[step](../reference/steps.md), and you write a variant of it with your own version of the method
that the workflow calls. For the `Translator` this is `draft`, which takes and returns plain
strings:

```python
class MyTranslator(wy.Translator):
    def draft(self, texts, **context):
        draft = super().draft(texts, **context)
        targets = []
        for target in draft.targets:
            targets.append(target.replace("...", "……"))
        return wy.Draft(tuple(targets))
```

Pass it as `steps={wy.Translator: MyTranslator}`. Instead of calling `super().draft`, you
could ask a translation program on your own computer. Two things matter:

- Keep any `〘object:…〙` in the text. It stands for a formula, an image or a similar object.
- Return a new `wy.Draft` with your text, as here. A changed copy would keep the conversation
  with the model, and polishing would continue from the model's own version.

The [reference](../reference/steps.md) lists the methods that the workflow calls. The saved reviews and summaries are
identified by prompts and model, not by your code. Use a new `folder` after changing what
your class does.

## Settings

All other keywords are settings of the official workflow, for example `polish=False`,
`review=False` or `translation_mode="three_draft_synthesis"`. They are listed in the
[configuration reference](../../reference/configuration.md#pipeline), and the
[translation pipeline](../../guide/pipeline.md) explains what they cost. A
[PDF can keep its pages](pdf.md#in-the-built-in-workflow) with two of them. Pass them here even if
the engine comes from `Engine.from_config`, which does not read the `pipeline` section.

The program sets `review=False`. Without it, the workflow also reviews and corrects the
book, which takes considerably more requests.

One difference to your own loop: the workflow treats polishing, learning terms and placing
styles as optional. If such a request fails, it logs a warning and goes on.

## When this is not enough

To change the order of the work, or to add a stage, [write your own workflow](own-workflow.md).
