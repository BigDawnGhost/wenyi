# Keep names consistent

In [your first translator](first-translator.md) you wrote the glossary yourself. A long text has too
many names for that, and some you only meet while reading. So let the program take notes on the way:

```text
translate a batch → find new names in it → add them to the glossary → use them in the next batch
```

Save this as `names.py`:

```python
# names.py
from pathlib import Path

import wenyi_core as wy

subtitles = Path("sample.srt").read_text(encoding="utf-8")
units = []
for block in subtitles.strip().split("\n\n"):
    number, timing, text = block.split("\n", 2)
    units.append(wy.Unit(text, {"number": number, "timing": timing}))

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("names.wenyi", units)

# Start with the names you have already decided on.
project.glossary.add("Keeper", "守灯人")
project.glossary.add("Ines", "伊内丝")

for batch in project.pending("translate", tokens=80):
    targets = engine.translate(batch)
    # Learn the new names first, then save the batch.
    for term in engine.extract_terms(batch, targets):
        project.glossary.add(term)
    batch.save(targets)

for term in project.glossary:
    print(term.source, "→", term.target)

blocks = []
for unit in project.units():
    lines = [unit.meta["number"], unit.meta["timing"], str(unit.output)]
    blocks.append("\n".join(lines))
Path("names.srt").write_text("\n\n".join(blocks), encoding="utf-8")
```

- `project.glossary` is a glossary stored in the project file. When you translate a batch, the engine
  looks there by itself, so you no longer pass `glossary`.
- `engine.extract_terms(batch, targets)` compares the source with the translation, and returns the
  names in it with the translations that were used. This is one extra request per batch.
- With `add`, the first one wins: a name that already has a translation keeps it. Your own names are
  added first, so your choice counts. Every other name keeps the translation of its first appearance.
- Names are added before the batch is saved. If the program stops in between, the next run repeats
  the batch, and its names are not lost.

At the end, the program prints the glossary. It may look like this:

```text
Keeper → 守灯人
Ines → 伊内丝
The Lighthouse → 《灯塔》
Gull Rock → 鸥岩岛
Long Tide → 长潮
```

## What each batch is shown

The engine only tells the model about names that occur in the batch. However long the glossary gets,
the translation requests do not grow with it. With the names printed above, the three batches are:

| Batch | Names in the request | Learned afterwards |
|---|---|---|
| Lines 1–8 | Keeper, Ines | The Lighthouse, Gull Rock, Long Tide |
| Lines 9–17 | Keeper, Ines, Long Tide | |
| Lines 18–24 | Keeper, Ines, Gull Rock | |

`Gull Rock` does not occur in the second batch at all, and the third still uses the translation that
the first one chose.

## Change a name

Suppose you prefer 大潮 to 长潮 for `Long Tide`. Change the glossary, and redo the lines that do not
follow it. Save this as `rename.py`:

```python
# rename.py
import wenyi_core as wy

project = wy.Project("names.wenyi")
project.glossary.set("Long Tide", "大潮")


def is_outdated(unit):
    for term in project.glossary.matching([unit]):
        if term.target not in str(unit.target):
            print(unit.target)
            return True
    return False


project.redo("translate", where=is_outdated)
```

```bash
uv run rename.py
uv run names.py
```

- `set` replaces a translation that is already there. Copy the source spelling exactly as it was
  printed, or you add a second term.
- `where` takes a function that answers yes or no for each unit. `is_outdated` looks for the
  glossary's translation in the line. If it is missing, the line is printed and will be redone.
- The second run of `names.py` translates only these lines. All others stay as they are.

The same function checks the names in the whole text. It only compares characters, so it also lists
lines that say "he" instead of the name, and those are not necessarily wrong.

To settle all names before translating, or to let a person decide between two translations, see
[glossaries](../manual/glossary.md) in the manual.

Next: [keep variables and italics](rich-text.md).
