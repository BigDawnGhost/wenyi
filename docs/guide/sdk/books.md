# Python SDK: checkpointed book workflows

Use `wenyi_core.sdk.books` when you want Wenyi to manage book initialization,
source identity, language detection, checkpoints, locking, and cumulative usage.
Use [document adapters](documents.md) instead if you want your own reader or
backfiller, or [model tasks](models.md) if you only need a single model operation.
These are independent paths: neither in-memory API opens a book workspace.

## Prepare, translate a chapter, and resume

Given your source file `harbor.txt`, select a state root you control. The provider
selected by `Config` reads credentials from the environment; model requests may
incur charges. For an executable, credential-free alternative see the
[complete FakeClient example](../../../examples/sdk/checkpointed_book.py).

```python
from pathlib import Path
from wenyi_core.config import Config
from wenyi_core.sdk.books import open_workflow

source = Path("harbor.txt")
config = Config.from_dict({
    "language": {"source": "en", "target": "zh"},
    "paths": {"state_dir": "my-state"},
})

with open_workflow(source, config) as book:
    book.prepare()
    book.translate(chapter=0, progress=lambda done, total, label: print(label))
    print(book.status().pending)
```

Chapter indices are zero-based. None of these commands starts an export or
publishes Review changes. Open the same source and target again to continue:

```python
with open_workflow(source, config) as book:
    book.translate()
    print(book.status().usage)
```

To inject a store, pass `storage=your_store` to `open_workflow`. The caller closes
an injected store; the context closes its own file adapter. Do not share one client
between concurrently running books: its accounting and cancellation are per run.
If injecting a Wenyi routed client, construct it from the same routing configuration
as the workflow; mismatches are rejected rather than recorded under the wrong model identity.

## Change the glossary between stages

```python
from wenyi_core.models.glossary import GlossaryTerm

with open_workflow(source, config) as book:
    book.add_terms([GlossaryTerm("watch station", "观察站")])
    book.resolve_term("watch station", "值班站")
    print([(term.source, term.target) for term in book.glossary()])
```

These operations require initialized state. Adding a conflicting candidate does
not silently replace the existing term. Explicit resolution applies to future
work and does not retranslate completed passages.

## Inspect, authorize publication, and export

```python
with open_workflow(source, config) as book:
    report = book.review()
    print(report.issues, report.changes)
    review_id = report.result["review_id"]
```

`review()` uses shadow text and may incur charges; it never publishes to formal
chapters, even if Autofix is configured. Approval is a **separate call**. Only
publish after actually deciding to accept this report:

```python
with open_workflow(source, config) as book:
    outcome = book.publish_review(review_id)
    print(outcome.result["autofix"]["status"])
    outputs = book.export("approved.epub", format="epub", overwrite=False)
    print(outputs)
```

Publishing requires Autofix to be enabled and the exact review still to match
the current content, terminology and review configuration; it does not rerun
Review to make an outdated approval look valid. Export alone needs no approval
and reads a consistent current snapshot. Existing explicit names get a numbered
alternative unless `overwrite=True`.

If an authorized publication was interrupted, inspect-only review refuses to
start a new one. Resume the recorded index explicitly:

```python
with open_workflow(source, config) as book:
    recovered = book.resume_publication()  # None if nothing was pending.
```

## Use custom prompts with checkpoints

```python
from wenyi_core.llm.factory import build_client
from wenyi_core.sdk.prompts import PromptStage, with_prompts

def nautical(request):
    return [
        {"role": "system", "content": 'Use nautical terms. Return {"translations":[...]}.'},
        dict(request.default_messages[-1]),
    ]

client = with_prompts(build_client(config), {PromptStage.TRANSLATION_BODY: nautical},
                      revision="nautical-v1")
with open_workflow(source, config, client=client) as book:
    book.translate()
```

A nonempty revision is mandatory here. Change it whenever your callback or its
external inputs change. A different revision or set of stages opens a separate
ledger under `state_dir/.sdk-prompts-v1`; it does not relabel default work or
clear someone else's approved translations. Revisioned profiles require SDK-managed
local storage. For variants outside the built-in language registry and per-task
language packs, use the [in-memory SDK](models.md), not an existing book ledger.
