# Your first translator

This page translates subtitles, first line by line and then with your own instructions and
some context.

Save these five subtitles as `sample.srt`. Each one has a number, a timing line and text, and
an empty line separates them:

```text
1
00:00:01,000 --> 00:00:03,000
Did you read <i>The Lighthouse</i>?

2
00:00:03,500 --> 00:00:05,000
Twice. My sister wrote it.

3
00:00:06,000 --> 00:00:08,500
<i>Then you know how it ends.</i>

4
00:00:09,000 --> 00:00:11,000
I know how she says it ends.

5
00:00:12,000 --> 00:00:14,000
That is not the same thing.
```

## Translate line by line

Save this program as `first.py`:

```python
# first.py
from pathlib import Path

import wenyi_core as wy

# Read the subtitles.
subtitles = Path("sample.srt").read_text(encoding="utf-8")
units = []
for block in subtitles.strip().split("\n\n"):
    number, timing, text = block.split("\n", 2)
    units.append(wy.Unit(text, {"number": number, "timing": timing}))

# Translate them one by one.
engine = wy.Engine("deepseek", "en", "zh")
targets = []
for unit in units:
    targets += engine.translate([unit])

# Write the translated subtitles.
blocks = []
for unit, target in zip(units, targets):
    lines = [unit.meta["number"], unit.meta["timing"], str(target)]
    blocks.append("\n".join(lines))
Path("first.srt").write_text("\n\n".join(blocks), encoding="utf-8")
```

```bash
uv run first.py
```

It writes `first.srt`. The program has the three parts of every translation:

1. **Read.** Each block of the file becomes a unit. The first argument of `wy.Unit` is the
   text to translate. The second is yours: here, the number and the timing. They never reach
   the model, so it cannot damage them.
2. **Translate.** `wy.Engine` gets the model and the two languages. Its method `translate` takes a list of units and returns a list of translations, one
   for each unit and in the same order. Here both lists have one item.
3. **Write.** The number and the timing come back from `unit.meta`, and the translation takes
   the place of the text.

The engine checks every reply. If the model merges two paragraphs or leaves one out, the
engine asks again, and finally stops with `TranslationError` rather than returning text that
belongs to another line.

This version has a weakness: every line is translated alone. The second subtitle is
"Twice. My sister wrote it.", and the model has no idea what "it" is.

<a id="context"></a>

## Add your instructions and context

`context.py` tells the model two more things: what you want, and what was just said. Only
the middle part is different:

```python
# context.py
from pathlib import Path

import wenyi_core as wy

INSTRUCTIONS = """
These are film subtitles.
Keep every line short enough to read in two seconds.
Use natural spoken language and keep each speaker's tone.
"""

subtitles = Path("sample.srt").read_text(encoding="utf-8")
units = []
for block in subtitles.strip().split("\n\n"):
    number, timing, text = block.split("\n", 2)
    units.append(wy.Unit(text, {"number": number, "timing": timing}))

engine = wy.Engine(
    "deepseek", "en", "zh", prompts={"translate": INSTRUCTIONS}
)
targets = []
for unit in units:
    recent = "\n".join(str(target) for target in targets[-3:])
    targets += engine.translate([unit], context=recent)

blocks = []
for unit, target in zip(units, targets):
    lines = [unit.meta["number"], unit.meta["timing"], str(target)]
    blocks.append("\n".join(lines))
Path("context.srt").write_text("\n\n".join(blocks), encoding="utf-8")
```

The prompt for `translate` is added to Wenyi's built-in one. `context` is any text you like. The
model is told to read it and not to translate it. Here it is the last three translations; it
could just as well be a plot summary or notes about who is speaking.

Change both and compare the results. More context keeps tone and pronouns steadier, and makes
every request a little more expensive. The manual explains everything you can tell the model:
[prompts and context](../manual/prompts.md).

Next: [save your progress](save-progress.md), and send several lines at once.
