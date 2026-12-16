# Write your own workflow

A workflow is ordinary code that calls the engine. You can write one from nothing, as in
[getting started](../getting-started/first-book.md), or begin with the official one.

## Copy the official workflow

The built-in workflow has no privileges. Its files start like your programs do, for example
with `from wenyi_core import Aligner, Analyst, Polisher, Reviewer`, and nothing in the engine
depends on them. So a copy of the folder is a complete workflow of your own:

```bash
uv run python -c "import shutil, wenyi_core.pipeline as p; shutil.copytree(p.__path__[0], 'my_workflow')"
```

```python
from my_workflow.workflow import BookWorkflow
```

This class behaves like `wy.BookWorkflow` until you edit the copy: reorder the calls, save
more, skip a stage. The copy calls the [steps](../reference/steps.md) that the engine is made of,
because it keeps more detailed records than a project file. Besides the public names, the copy uses supporting modules such as
`wenyi_core.storage`, which change more often. Pin the version of `wenyi-core`, and compare
your copy with the original before you upgrade.

<a id="read"></a>

## Find your way in it

| Folder | Stage |
|---|---|
| [prepare](../../../packages/core/wenyi_core/pipeline/prepare) | Reads the file, detects the language, summarizes the book |
| [translate](../../../packages/core/wenyi_core/pipeline/translate) | Batches, polishing, terms, titles, three-draft translation |
| [annotate](../../../packages/core/wenyi_core/pipeline/annotate) | Puts notes, links and styles back in place |
| [review](../../../packages/core/wenyi_core/pipeline/review), [autofix](../../../packages/core/wenyi_core/pipeline/autofix) | Reviews the whole book, corrects it |
| [finalize](../../../packages/core/wenyi_core/pipeline/finalize) | Writes the output files with [`BookExport`](../reference/workflow.md#bookexport) |

[orchestrator.py](../../../packages/core/wenyi_core/pipeline/orchestrator.py) calls the stages in
order. The translation loop is in
[translation.py](../../../packages/core/wenyi_core/pipeline/translate/translation.py). Start at
`translate_chapter`; it calls one small method for each thing you know from your own loop:

| In your loop | In the built-in workflow |
|---|---|
| `for batch in project.pending(...)` | `translate_chapter` goes through the batches of one chapter |
| Finished batches are skipped | `_resume_batch` skips them, but first catches up on alignment and terms that an interruption left out |
| `engine.translate` looks up terms, context and following text | `_plan_batch`, `recent_context` and `following_source` |
| `engine.translate`, then `batch.save` | `_save_batch`, with `execute` in [translation_batch.py](../../../packages/core/wenyi_core/pipeline/translate/translation_batch.py) |
| `engine.translate` puts styles in place | `_align_batch_context` |
| `engine.extract_terms` | `extract_batch_glossary`, and `_finish_chapter` once more for the whole chapter |

The order is in `_translate_batch`. The [translation pipeline](../../guide/pipeline.md) explains
the choices behind the stages.

## Or borrow ideas

A whole workflow is a lot of code to look after. Often it is enough to keep your own loop and
take over one idea, such as learning terms [once per chapter](glossary.md#which-one).

The built-in workflow keeps its own book state, with an event log, term conflicts and
manual edits. So do not call its functions with a `wy.Project`: the two do not fit together.
