# Several batches at once

A normal loop waits for one batch before it starts the next. That is the best way to
translate: every batch sees the batch before it. It is also the slowest.

This program works in waves of eight. It translates a text file; save any long English text as
`story.txt`.

```python
# waves.py
import wenyi_core as wy

SIZE = 8

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("waves.wenyi", "story.txt")


def translate(job):
    batch, context = job
    return engine.translate(batch, context=context)


batches = project.pending("translate", tokens=400)
for start in range(0, len(batches), SIZE):
    # Collect the context now, before any batch of this wave is saved.
    jobs = []
    for batch in batches[start : start + SIZE]:
        jobs.append((batch, batch.recent()))
    for job, targets in wy.parallel(translate, jobs, max_workers=SIZE):
        batch, context = job
        batch.save(targets)

project.write("waves.txt")
```

`wy.parallel` calls the function `translate` for several jobs at the same time, and returns the
results in the original order, whichever finishes first. Each job is a batch with its context.

The context is collected before the wave starts. Without `context=`, the engine would look it up
while other batches are being saved. The prompt would then depend on which of them happened to be
finished, and two runs could give different prompts. Do the same with `glossary=` if your glossary
grows while you translate.

## What it costs

The price is consistency. Batches of one wave cannot see each other's wording, and a
name that appears for the first time in two of them may get two translations. The larger
the wave, the more often this happens. Some ways to pay less:

- [Build the glossary first](glossary.md). Then all waves share the names from the start.
- Keep waves small, or translate independent parts, such as scenes, at the same time and
  each part in order.
- Use concurrency for tasks that do not depend on their neighbors. `revise` and `summarize`
  already work on several parts at once.

<a id="limits"></a>

## Failures and limits

If a request fails, no further ones are started. Those already running are still delivered
and saved, and then the error is raised. Run the program again to continue. The new waves
start at a different place, so their context is not exactly what an uninterrupted run would
have used.

Your provider may limit how many requests you can send at once. `wy.Model("deepseek",
max_concurrency=4)` stays below such a limit, however many threads you use.

`align`, `revise`, `summarize` and `precise=True` send up to four requests at once by themselves, and
so does `translate` when it puts styles and links in place. Called from eight threads, that makes up
to 32. With `wy.Engine("deepseek", "en", "zh", max_workers=1)`, every thread sends one at a time.

An engine can be shared between threads. Save results in your own loop, as the program does, and
not inside the function: then everything is written in order.
