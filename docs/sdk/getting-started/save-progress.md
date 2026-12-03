# Save your progress

Two problems remain. Each subtitle is sent with a complete prompt, which is slow and costly. And the
translations only exist in the list `targets`: if your computer goes to sleep after line 900, all of
them are gone.

A **project** solves both. It is a file that stores your units and every finished translation. Save
this as `progress.py`:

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
for batch in project.pending("translate", tokens=80):
    batch.save(engine.translate(batch))

blocks = []
for unit in project.units():
    lines = [unit.meta["number"], unit.meta["timing"], str(unit.output)]
    blocks.append("\n".join(lines))
Path("progress.srt").write_text("\n\n".join(blocks), encoding="utf-8")
```

- `engine.open` opens the project file, or creates it.
- `project.pending("translate")` groups the units that are not translated yet into batches.
  `"translate"` is the name of the step, and you choose it.
- `tokens=80` is the approximate length of a batch in the source text. A token is a piece of a word.
  The sample is short, so a small value is needed to get three batches. For a real file, leave it out
  and use the default of 1800.
- `engine.translate(batch)` looks up the translations before this batch by itself, so you no longer
  pass `context`.
- `batch.save` writes the whole batch to disk, or nothing at all.
- `unit.output` is the translation, or the source text if there is none yet.

Run the program twice. The second time it finishes at once, without a single request. Stop it with
Ctrl+C and it continues after the last saved batch. Add a subtitle to `sample.srt` and only that one
is translated.

Use one project file per target language and per program. The engine refuses a file of another
language, and another program that also calls its step `"translate"` would find nothing left to do.

## Translate something again

**Changing a prompt or a model does not redo anything by itself**, because you have paid for the old
result. When you do want a new one, say so:

```python
import wenyi_core as wy

project = wy.Project("progress.wenyi")
project.redo("translate")
```

Now `progress.py` translates everything again. The next page shows how to redo only a few lines.

Next: [keep names consistent](consistent-names.md).
