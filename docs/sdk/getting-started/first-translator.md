# Your first translator

This page translates a short film scene. It begins line by line, looks at what goes wrong, and then
fixes it.

Save these subtitles as `sample.srt`. Each one has a number, a timing line and text, and an empty
line separates them:

<details>
<summary>Show the 24 subtitles</summary>

```text
1
00:00:01,000 --> 00:00:03,000
Did you read <i>The Lighthouse</i>?

2
00:00:03,500 --> 00:00:05,500
Twice. My sister wrote it.

3
00:00:06,000 --> 00:00:08,000
Ines Hale is your sister?

4
00:00:08,500 --> 00:00:11,000
She is. We grew up on Gull Rock.

5
00:00:12,000 --> 00:00:14,500
So the Keeper was a real person?

6
00:00:15,000 --> 00:00:17,500
Everyone on Gull Rock knew the Keeper.

7
00:00:18,000 --> 00:00:20,500
<i>He never spoke before the Long Tide.</i>

8
00:00:21,500 --> 00:00:23,000
You know it by heart.

9
00:00:23,500 --> 00:00:25,500
I know how Ines says it ends.

10
00:00:26,000 --> 00:00:28,000
That is not the same thing.

11
00:00:28,500 --> 00:00:30,000
No. It isn't.

12
00:00:31,000 --> 00:00:33,000
What happened to him, then?

13
00:00:33,500 --> 00:00:36,000
The Long Tide came a week early.

14
00:00:36,500 --> 00:00:38,500
It took the pier and two boats.

15
00:00:39,500 --> 00:00:41,000
And the Keeper?

16
00:00:41,500 --> 00:00:44,000
His lamp was still lit. He was gone.

17
00:00:44,500 --> 00:00:47,000
In the book, he rows away at dawn.

18
00:00:47,500 --> 00:00:50,000
Ines was nine. She needed him to row away.

19
00:00:51,000 --> 00:00:52,500
And what did you see?

20
00:00:53,000 --> 00:00:55,000
Ask me when we reach Gull Rock.

21
00:00:56,000 --> 00:00:58,000
Is anyone still living there?

22
00:00:58,500 --> 00:01:01,000
One man. He looks after the lamp.

23
00:01:01,500 --> 00:01:03,500
You mean there is a new Keeper?

24
00:01:04,000 --> 00:01:06,000
<i>There is always a Keeper.</i>
```

</details>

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

1. **Read.** Each subtitle becomes a unit. The first argument of `wy.Unit` is the text to translate,
   the second is yours. The number and the timing go there. They never reach the model, so it cannot
   damage them.
2. **Translate.** `translate` takes a list of units and returns one translation for each, in the same
   order. If the model leaves a paragraph out or merges two, the engine asks again, and finally stops
   with an error rather than returning text that belongs to another line.
3. **Write.** The number and the timing come back from `unit.meta`, and the translation takes the
   place of the text.

## The problem: every line is a new guess

The model sees one line at a time and does not know what was said before:

- Line 2 is "My sister wrote it.", and the model has no idea that "it" is a book.
- `Keeper` occurs in lines 5, 6, 15, 23 and 24. It can become 守灯人 (keeper of the lamp), 看守人
  (guard) or 守护者 (guardian). Each is fine in its own line, but if they are mixed, the audience
  thinks of several people.

So tell the model three more things:

| Tell the model | Argument | This settles |
|---|---|---|
| What you want | `prompts` | Tone, length and style |
| What was just said | `context` | Who a pronoun means, and how lines connect |
| How names are translated | `glossary` | The same name is the same every time |

`context.py` adds all three. Reading and writing have not changed:

```python
# context.py
from pathlib import Path

import wenyi_core as wy

INSTRUCTIONS = """
These are film subtitles.
Keep every line short enough to read in two seconds.
Use natural spoken language and keep each speaker's tone.
"""
NAMES = {
    "Keeper": "守灯人",
    "Ines": "伊内丝",
    "Gull Rock": "鸥岩岛",
    "Long Tide": "长潮",
}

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
    targets += engine.translate([unit], context=recent, glossary=NAMES)

blocks = []
for unit, target in zip(units, targets):
    lines = [unit.meta["number"], unit.meta["timing"], str(target)]
    blocks.append("\n".join(lines))
Path("context.srt").write_text("\n\n".join(blocks), encoding="utf-8")
```

- The text in `prompts` is added to Wenyi's built-in prompt.
- `context` is any text you like. The model reads it and does not translate it. Here it is the last
  three translations; a plot summary would work as well.
- `glossary` is a dictionary: the spelling in the source, and the translation you have chosen.

**Why a glossary, if there is context?** Because context only reaches a short way back. Before line
15, `Keeper` was last heard in line 6. That is no longer among the last three lines, so the model has
to guess again. More lines reach further, but make every request more expensive, and some name is
always out of reach. Distance does not matter to a glossary: one line later or a thousand, the model
is shown the same translation.

Next: [save your progress](save-progress.md), and send several lines at once.
