# Engine

## Engine

```python
wy.Engine(
    model,
    source,
    target,
    models=None,
    prompts=None,
    genre="literary",
    readings="hint",
    max_workers=4,
)
wy.Engine.from_config(
    path="config.yaml",
    source=None,
    target=None,
    prompts=None,
    readings="hint",
    max_workers=4,
)  # -> Engine
```

| Argument | Meaning |
|---|---|
| `model` | The name of a provider or model, or a [`Model`](models.md#model) |
| `source`, `target` | [Language codes](../../reference/configuration.md#languages) such as `"en"` and `"zh"` |
| `models` | A dictionary from method names to other models, such as `{"extract_terms": "gemini"}` |
| `prompts` | A dictionary from method names to your instructions, or to a [`Prompt`](#prompt) |
| `genre` | The built-in wording: `"literary"` or `"academic"` |
| `readings` | What to do with [pronunciation above words](../manual/prompts.md#readings): `"hint"`, `"ignore"`, `"inline"` or a [`Readings`](#readings) object |
| `max_workers` | How many requests one call may send at once. `align`, `revise`, `summarize` and `precise=True` make use of it. Choose 1 if you [call the engine from several threads](../manual/concurrency.md#limits). |

The names in `models` and `prompts` are `translate`, `align`, `polish`, `review`, `verify`,
`revise`, `extract_terms`, `summarize` and `describe_style`. `align` has no prompt.

`from_config` takes the models, languages and genre from a
[configuration file](../../reference/configuration.md) of the applications.

An engine keeps no state between calls and can be shared between threads.

## Open a project

```python
engine.open(
    path, content=None, select=None, steps=None, pdf=None
)  # -> Project
```

Opens the project file at `path`, or creates it, and returns a [`Project`](project.md). `content` is
the name of a document that [`read`](documents.md#read) understands, or a list of units. Pass it on
every run. `select` is a function that answers for each paragraph of a document whether to translate
it; everything else keeps its source text. `pdf` is a [`PdfBridge`](documents.md#pdf) that keeps the
pages of a PDF.

## Translate

```python
engine.translate(
    units,
    glossary=None,
    context=None,
    following=None,
    style="",
    synopsis="",
    digest="",
    precise=False,
    align=True,
)  # -> list[RichText]
engine.align(units, targets)  # -> list[RichText]
```

`translate` returns one translation per unit, in order. `units` is a batch or a list of units or
strings.

| Argument | Meaning | For a batch |
|---|---|---|
| `glossary` | Terms as a `Glossary`, a list or a dictionary | `batch.terms()` |
| `context` | Earlier translations, or any text you write | `batch.recent()` |
| `following` | The next source text | `batch.following()` |
| `style` | A style guide | |
| `synopsis` | A summary of the whole work | |
| `digest` | A summary of the current part | |
| `precise` | Writes three drafts and merges them, for four times the requests | |
| `align` | Puts links, styles and lost objects in place, with a small request for each one that the text alone does not settle. With `False`, they stay `unresolved`. | |

The column "For a batch" is what the engine looks up if you do not pass the argument. Without a
batch, it is empty. The same arguments of the other methods work in the same way.

Units in the group `"titles"`, the contents and book titles that [`read`](documents.md#read) puts
last, are translated together with [`translate_titles`](steps.md#translator), as the built-in
workflow does. Of the arguments, only `glossary` applies to them.

The method `align` does the last step alone, for translations from somewhere else.

## Improve

```python
engine.polish(
    units, glossary=None, following=None, style="", align=True
)  # -> list[RichText]
engine.review(units, glossary=None)  # -> list[Issue]
engine.verify(
    units, issues, glossary=None, synopsis="", cache=None
)  # -> list[Issue]
engine.revise(
    units, issues, glossary=None, style="", synopsis="", align=True
)  # -> list[RichText]
```

| Method | Result |
|---|---|
| `polish` | Better wording for units that have a translation |
| `review` | A list of [`Issue`](#issue). Changes nothing. |
| `verify` | The issues that were not dismissed after a look at the whole work. Pass the project; issue positions refer to all its units. Finished checks are kept in the project, or in `cache`. |
| `revise` | Every unit's translation, corrected where an issue points at it |

## Understand

```python
engine.extract_terms(
    units, targets=None, known=None, history=()
)  # -> list[Term]
engine.summarize(units, style="")  # -> str
engine.describe_style(units)  # -> str
```

| Method | Result |
|---|---|
| `extract_terms` | Names and fixed expressions, with the translations these units use. `targets` is what `translate` returned: extract first and save afterwards, and an interruption cannot lose the terms of a batch. Without it, the saved translations are used. Nothing is stored: add what you accept to your glossary. `known` terms are shown to the model; for a batch, these are those of the project. With `history`, a list of earlier units, a new term takes its translation from its first appearance. |
| `summarize` | A synopsis of the source text, or an empty text. Pass the project, or a list of units. Each chapter is summarized from its [`chapter_texts`](text.md#chapter_texts). `style`, such as one from `describe_style`, tells the model about the genre and the tone. |
| `describe_style` | A style guide, from passages across the body of the source text, as [`sample_text`](text.md#sample_text) chooses them |

## Ask

```python
engine.ask(prompt, system="", label="custom.step")  # -> str
engine.ask_json(prompt, system="", label="custom.step")
engine.usage()  # -> dict[str, dict[str, int]]
```

`ask` sends a prompt of your own and returns the reply. `ask_json` also parses it, without checking
its content. `usage` returns the requests and tokens so far: in total, for each model, and for each
task. `label` is the name of your own requests there.

## Issue

```python
wy.Issue(index, type, detail, suggestion, evidence=(), verified=False)
```

| Field | Meaning |
|---|---|
| `index` | The unit's position in the batch or list that was reviewed |
| `type` | `missing`, `added`, `mistranslation`, `terminology` or `pronoun` |
| `detail`, `suggestion` | What is wrong, and how to correct it |
| `verified` | True once `verify` confirmed the issue |
| `evidence` | The passages that support it |

## Prompt

```python
wy.Prompt(instructions="", system=None)
```

`instructions` are added to the built-in prompt. `system` replaces it, and the rules about the
reply's format are added. `system` works for `translate`, `polish`, `review` and `extract_terms`.

## Readings

```python
wy.Readings(show, instructions)
```

A treatment of pronunciation of your own. `show(reading)` returns the text the model sees after
the word. `instructions` tell it what to do with that text.

## parallel

```python
wy.parallel(function, items, max_workers=4)  # -> Iterator[tuple[Any, Any]]
```

Runs calls at the same time and yields `(item, result)` in input order. If a call fails, no
further calls are started; the results of those already running are delivered, and then the
first error is raised. See [several batches at once](../manual/concurrency.md).
