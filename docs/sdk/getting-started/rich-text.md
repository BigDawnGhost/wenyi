# Variables and italics

Text often contains things that are not words. In the game line
`The ferry costs {price} coins.` the model must move `{price}` but never translate it. In
`Did you read <i>The Lighthouse</i>?` the tag belongs to certain words, and after translation
those words may be somewhere else. Until now, the model has seen such tags as ordinary text
and could change or drop them.

The engine has one idea for each:

| | For | What happens |
|---|---|---|
| **Placeholder** | Variables, formulas, images: an object that is not text | The object travels with the sentence. The model can move it but not change it. |
| **Span** | Italics, bold, links: a style around words | The words are translated first. Then the engine finds the same words in the translation. |

## Variables

Save these lines of a game as `sample.json`:

```json
{
  "harbor": {
    "greeting": "Welcome back, {player}!",
    "fare": "The ferry costs {price} coins. You have {coins}."
  },
  "lighthouse": {
    "door": "The door is locked.",
    "note": "{keeper} left a note for you."
  }
}
```

And this as `game.py`:

```python
# game.py
import json
from pathlib import Path

import wenyi_core as wy

# Read the lines and protect the variables.
scenes = json.loads(Path("sample.json").read_text(encoding="utf-8"))
units = []
for scene, lines in scenes.items():
    for key, line in lines.items():
        text = wy.protect(line, r"\{\w+\}")
        units.append(
            wy.Unit(text, {"scene": scene, "key": key}, group=scene)
        )

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("game.wenyi", units)
for batch in project.pending("translate"):
    batch.save(engine.translate(batch))

# Write the translations back to where the lines came from.
for unit in project.units():
    scene, key = unit.meta["scene"], unit.meta["key"]
    scenes[scene][key] = unit.output.with_fallback().render()
text = json.dumps(scenes, ensure_ascii=False, indent=2)
Path("game.zh.json").write_text(text + "\n", encoding="utf-8")
```

- `wy.protect(line, r"\{\w+\}")` turns everything that looks like `{name}` into a placeholder.
  The second argument is a [regular expression](https://docs.python.org/3/howto/regex.html).
- `group=scene` keeps scenes apart. A batch never contains two of them, and one scene does
  not become the context of another.
- `engine.translate` puts back a variable that the model has dropped, with one more small request.
  If nothing was dropped, it costs nothing.
- `with_fallback()` is the last resort: a variable that still has no place goes to the end of
  the line, because a missing `{price}` breaks the game. `render()` returns ordinary text.

## Italics

Subtitles have tags around words. `italics.py` reads them piece by piece:

```python
# italics.py
import re
from pathlib import Path

import wenyi_core as wy

# Read the subtitles and turn <i> tags into spans.
subtitles = Path("sample.srt").read_text(encoding="utf-8")
units = []
for block in subtitles.strip().split("\n\n"):
    number, timing, text = block.split("\n", 2)
    builder = wy.RichTextBuilder()
    for part in re.split(r"(</?i>)", text):
        if part == "<i>":
            builder.open("i")
        elif part == "</i>":
            builder.close()
        else:
            builder.text(part)
    units.append(
        wy.Unit(builder.build(), {"number": number, "timing": timing})
    )

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("italics.wenyi", units)
for batch in project.pending("translate"):
    batch.save(engine.translate(batch))


# Put the tags back, wherever their words ended up.
def add_tag(words, tag):
    return f"<{tag}>{words}</{tag}>"


blocks = []
for unit in project.units():
    text = unit.output.with_fallback().render(span=add_tag)
    lines = [unit.meta["number"], unit.meta["timing"], text]
    blocks.append("\n".join(lines))
Path("italics.srt").write_text("\n\n".join(blocks), encoding="utf-8")
```

`wy.RichTextBuilder` assembles the text in reading order. `open` starts a span and `close` ends
it. What you give to `open` is yours; here it is the name of the tag.

After the translation, the engine looks for the same words. This costs one small request
for each span, unless it covers the whole line. It does not guess: a span without a reliable
place is left out by `with_fallback()`. A missing italic does no harm.

`render` calls `add_tag` for each span, with the words inside and the name of the tag.

## One loop for every format

Compare the two programs. They read and write very different files, but the loop in the
middle is the same, letter for letter. That is true for every format you will ever write.
The manual has a [checklist](../manual/formats.md) for your own.

Next: [translate a whole book](first-book.md).
