# Save your progress

Two problems remain. Each subtitle is sent with a complete prompt, which is slow and
costly. And if your computer goes to sleep after line 900 of 1000, all 900 translations
are gone: they only exist in the list `targets`.

A project solves both. It is a file that stores your units and every finished translation.
Save this as `progress.py`:

```python
# progress.py
from pathlib import Path

import wenyi_core as wy

subtitles = Path("sample.srt").read_text(encoding="utf-8")
units = []
for block in subtitles.strip().split("\n\n"):
    number, timing, text = block.split("\n", 2)
    units.append(wy.Unit(text, {"number": number, "timing": timing}))

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("progress.wenyi", units)
for batch in project.pending("translate", tokens=400):
    batch.save(engine.translate(batch))

blocks = []
for unit in project.units():
    lines = [unit.meta["number"], unit.meta["timing"], str(unit.output)]
    blocks.append("\n".join(lines))
Path("progress.srt").write_text("\n\n".join(blocks), encoding="utf-8")
```

- `engine.open("progress.wenyi", units)` opens the project file, or creates it.
- `project.pending("translate")` returns the units that the step named `"translate"` has
  not finished, grouped into batches of about 400 tokens of source text. A token is a
  piece of a word; 400 tokens are roughly 300 English words. You choose the step's name.
- `engine.translate(batch)` adds the context of the last page by itself: it looks up the
  translations before this batch. It also shows the model the next source text, which helps with
  a sentence that runs across two batches.
- `batch.save(...)` writes the whole batch to disk, or nothing at all.
- `project.units()` returns all units again, now with their translations. `unit.output` is
  the translation, or the source text if there is none yet.

Run the program twice. The second time it finishes at once, without a single request. Stop it
with Ctrl+C in the middle of a longer file and it continues after the last saved batch. Add a
subtitle to `sample.srt` and only that one is translated.

Deleting `progress.wenyi` deletes the saved translations. Two habits avoid surprises:

- Use one project file per target language. The engine refuses a file of another language.
- Use one project file per program. Another program that also calls its step `"translate"`
  would find nothing left to do in this file.

## Translate something again

**Changing a prompt or a model does not redo anything by itself.** You have paid for the
old result and may want to keep it. When you do want a new one, say so:

```python
import wenyi_core as wy

project = wy.Project("progress.wenyi")
project.redo("translate")
```

Now `progress.py` translates everything again. To redo only some units, write a function that
answers yes or no for each one, and pass it as `where`:

```python
import wenyi_core as wy


def mentions_lighthouse(unit):
    return "Lighthouse" in str(unit.text)


project = wy.Project("progress.wenyi")
project.redo("translate", where=mentions_lighthouse)
```

Next: [keep variables and italics](rich-text.md).
