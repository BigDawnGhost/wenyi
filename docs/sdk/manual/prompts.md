# Prompts and context

A request consists of three things: the instructions for the job, references the model may
read, and the text to work on. You control the first two.

## Add instructions

```python
engine = wy.Engine(
    "deepseek",
    "en",
    "zh",
    prompts={
        "translate": "Keep the names of ships in English.",
        "polish": "Prefer short sentences.",
    },
)
```

The keys are the names of the engine's methods. Your text is added to Wenyi's built-in prompt. Start
here: the built-in prompt already covers what usually goes wrong, and you only have to say what is
special about your text.

## Replace the prompt

```python
prompt = wy.Prompt(system="You translate weather reports. Be brief.")
engine = wy.Engine("deepseek", "en", "zh", prompts={"translate": prompt})
```

`system` replaces the built-in prompt. The engine then only adds the rules about the reply's
format, so that your prompt cannot break the program that reads it. This works for `translate`,
`polish`, `review` and `extract_terms`.

Prompts are literal text, not templates. `$5` and `{name}` need no escaping.

## Give references

References are read, not translated. For a batch, `translate` finds the first three by itself:

| Argument | What it is | Found for a batch |
|---|---|---|
| `context` | Earlier translations, so that tone and pronouns continue | `batch.recent()` |
| `following` | The next source text, for a sentence that runs across two batches | `batch.following()` |
| `glossary` | Names and expressions with a fixed translation, see [glossaries](glossary.md) | `batch.terms()` |
| `synopsis`, `digest` | A summary of the whole work, and of the current part | |
| `style` | A style guide | |

Pass an argument to decide yourself. This gives the model less context, and adds a style guide that
it has derived from the text:

```python
style = engine.describe_style(project)
context = batch.recent(tokens=300)
targets = engine.translate(batch, context=context, style=style)
```

More context makes translations more consistent and every request more expensive. The
[reference](../reference/engine.md) lists the arguments of every method.

## Literary or academic

The built-in prompts exist in two versions. `genre="academic"` selects the one for papers and
textbooks, which values precision and settled terms. The default is `"literary"`. This, too, is
an argument of `wy.Engine`.

<a id="readings"></a>

## Pronunciation above words

Japanese books in particular print readings above words (ruby, furigana). `readings` decides
what the model sees of them when it translates, polishes, reviews, verifies and revises. The
document itself is never changed. Summaries, the style guide and terms are always made from the
marked hints, because a term takes its [reading](../reference/glossary.md) from them.

| Value | The model sees | Meant for |
|---|---|---|
| `"hint"` (default) | The reading, marked as a hint | Names that the reading helps to identify |
| `"ignore"` | Only the word | Books that print readings everywhere |
| `"inline"` | The reading in parentheses | Books where the text above a word adds a second meaning |

For a treatment of your own, pass a `wy.Readings` object: a function that returns what the
model sees after the word, and an explanation for the model. This one hides readings in
hiragana and shows all others:

```python
import re


def show(reading):
    if re.fullmatch(r"[ぁ-ん]+", reading):
        return ""
    return f"[{reading}]"


glosses = wy.Readings(
    show,
    "Text in square brackets was printed above the word. "
    "Translate it in brackets too.",
)
engine = wy.Engine("deepseek", "ja", "zh", readings=glosses)
```

## A task of your own

If no method does what you need, send your own prompt. `engine.ask` returns the reply as text,
`engine.ask_json` parses it:

```python
line = str(batch.units[0].text)
question = 'Who speaks this line? Return JSON: {"speaker": "..."}'
answer = engine.ask_json(f"{question}\n\n{line}", label="my.speaker")
print(answer["speaker"])
```

Describe the JSON you expect in the prompt. The engine does not check its content. `label` is
the name of the task in the usage report.

## See what is sent

The [pretend model](../getting-started/setup.md#dry-run) prints every request. It is the
quickest way to find out why a model behaves as it does.
