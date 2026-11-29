# Python SDK: drive a batch at a time

Use an ordinary Python loop when you want to decide what runs next. Batches
are pulled on demand. This is **passage streaming**, not provider token streaming:
Wenyi does not start another step, extract terms, save a result or fetch the next
batch unless your code asks. Use a generator, database cursor, or `book.passages()`
as input. `parse_book` itself still reads the complete document.

## Bring your glossary and select the evidence

```python
from wenyi_core.sdk.batches import iter_batches
from wenyi_core.sdk.steps import Passage, edit_targets, select_passages
from wenyi_core.sdk.terms import collect_terms, term_snapshot

rows = (Passage(str(i), s) for i, s in enumerate(("Ada arrived.", "The tide turned.", "Ada left.")))
batches = iter_batches(rows, size=2)
first = next(batches)  # No third passage has been pulled.
glossary = {"tide": "潮汐"}
terms_for_request = term_snapshot(glossary)  # A detached, ordered snapshot.
scope = select_passages(first, only="0")
```

Text steps, model tasks, review evidence and `book.add_terms` accept a
`{source: target}` mapping or an iterable of rich `GlossaryTerm` records. Your
own code/database remains the source of truth. Want terms *before* translating?
Provide the extractor; there is **no built-in model or prompt** for that:

```python
def lookup_people(passages, current_terms):
    known = {t.source for t in current_terms}
    if "Ada" not in known and any("Ada" in p.source for p in passages):
        return {"Ada": "阿达"}
    return {}

proposals = collect_terms(first, lookup_people, only={"0"}, glossary_terms=glossary)
assert "Ada" not in glossary  # Nothing adopted implicitly.
for term in proposals:
    glossary.setdefault(term.source, term.target)  # Or reject/record a conflict in your DB.
```

The callback receives just the selected passages and a copy of your terms. It
can query your terminology service, call a model, or apply rules. Select IDs
from across chapters by passing that window of passages; omit `only` for the
entire supplied scope. With `only=[]` the extractor isn't called.

## Edit the outgoing request and the resulting draft

```python
from wenyi_core.config import Config
from wenyi_core.sdk.clients import model_client
from wenyi_core.sdk.steps.models import translate_step

config = Config(source_lang="en", target_lang="zh")
model = model_client(lambda r: '{"translations":["阿达到了。","潮水转向了。"]}')
step = translate_step(config, client=model, glossary_terms=glossary)
pending = step.prepare(first)
messages = pending.messages
messages[0]["content"] += "\nUse the editor's preferred short sentences."
draft = pending.run(messages=messages)
edited = edit_targets(draft, {"0": "阿达抵达了。"})
assert draft[0].target == "阿达到了。" and edited[0].target == "阿达抵达了。"
```

`run(messages=...)` explicitly sends the edited messages as a one-shot request:
no hidden official follow-up or fallback prompt. Keep the fixed translations
or polished output contract. The original prepared request is unchanged; call
`run()` without the argument to send it. `edit_targets` is model-free and
returns a new batch; editing one ID does not rewrite other candidates. When no
model work is needed there is no request to edit.

## Extract from the edits, or don't

```python
from wenyi_core.sdk.tasks import ModelTasks

term_model = model_client(lambda r: '{"terms":[{"source":"Ada","target":"阿达","type":"person"}]}')
tasks = ModelTasks(config, client=term_model)
observed = tasks.extract_glossary(edited, only={"0"}, glossary_terms=glossary)
# Deliberately do not change the glossary, start polishing, or write back the book.
second = next(batches)
next_step = translate_step(config, client=model, glossary_terms=glossary)
preview = next_step.prepare(second)
```

Unlike `collect_terms`, `extract_glossary` uses the **official source/draft
extractor**. Only the selected passages must have a target. Call it before or
after manual editing, after several batches using a window you retain, or never.
Use a fresh step to pick up glossary/config changes; SDK steps freeze these
inputs when constructed. For other model tasks, install a
[per-request prompt callback](models.md) and edit that task's messages
before they are sent. For a workflow with changing runtime instructions, prefer
these in-memory calls over changing the meaning of a revisioned saved-book run.
See the [complete offline loop](../../../examples/sdk/streaming.py).
