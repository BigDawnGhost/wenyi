# Python SDK

Install `wenyi-core` to build your own translation workflow in Python. Start with
a file, an external draft, a model task, or a saved book; none requires the CLI or
an HTTP server. Only the checkpointed book API needs a project store.

| I want to… | API and runnable examples |
| --- | --- |
| Translate or polish selected passages, plug in a Python function, preview a complete replacement prompt | `wenyi_core.sdk.steps`, below |
| Bring my own model or run inference entirely outside Wenyi | [Two ways to use your own model](#custom-model) |
| Pull batches lazily, edit prompts or drafts between steps, choose when and where to extract terms | [Streaming batches and glossary control](sdk/stream.md) |
| Parse my own format, change segmentation or batching, fill the original template, or generate a new edition | [Documents and editions](sdk/documents.md) |
| Run preparation, title, terminology, precision or alignment tasks; supply language packs and model prompts | [Model tasks, languages and prompts](sdk/models.md) |
| Inspect evidence, verify or arbitrate reports, preview and accept selected revisions | [Evidence review and adoption](sdk/review.md) |
| Resume a local book, edit its glossary or explicitly publish a reviewed revision | [Checkpointed book workflows](sdk/books.md) |

### Composition contract

Public entry points are named functions and types in the modules linked here, not
private agent attributes or the layout of a state directory. `prepare` on a text
step inspects; a model call produces a candidate; `edit_targets`/`with_passages`
return new values; `render_book`/`backfill_book` publish an edition to the named
file. Only the checkpointed book API edits book state. Review or extracting a term
is not authorization to adopt it. Stable passage IDs bind evidence to its source,
not to text equality or list position.

The [reference reading-edition recipe](../../examples/sdk/reference_workflow.py)
uses these same public interfaces for parsing, chapter and book guidance,
context-aware initial drafts, polishing, term extraction, review and TXT export.
Run it without credentials:

```bash
uv run python examples/sdk/reference_workflow.py
```

The example is tested without the book orchestrator or a hidden project. It is
an in-memory recipe, **not** a second implementation of checkpoints, formal
Autofix, or a claim to reproduce the default book workflow's model quality.

## Install Core

Core requires Python 3.10+. In a Python project, add the release with
`uv add wenyi-core`. To use the same revision as this guide, activate a virtual
environment and run `uv pip install ./packages/core` from the repository root.
Building from source requires [Rust and a native linker](../../CONTRIBUTING.md#run-the-cli-from-source).

Use `wenyi_core.sdk.steps` for passages and composition helpers, and
`wenyi_core.sdk.steps.models` for model-backed text steps.

<a id="custom-model"></a>

## Two ways to use your own model

**Use Wenyi only for the document.** Call your own Python/HTTP/local model
however you like. In the example `local_translate` stands for your inference
function; replacing its body does not require a Wenyi preset, client or prompt:

```python
from dataclasses import replace
from wenyi_core.sdk.steps import Passage

def local_translate(text):
    return {"The tide turned.": "潮水转向了。"}[text]  # Offline stand-in for your model.

rows = (Passage("p1", "The tide turned."),)
translated = tuple(replace(p, target=local_translate(p.source)) for p in rows)
```

When `rows` came from `book.passages()`, pass `translated` to
`book.with_passages()` and use [your chosen writer](sdk/documents.md). Nothing
inspects how you produced the draft.

**Keep Wenyi's task, supply only inference.** `model_client(generate)` turns a
synchronous callback into the `client=` accepted by SDK steps, `ModelTasks`,
evidence review and book workflows. No provider registration or Wenyi model
account is involved. Here is a title task using a local test model:

```python
from wenyi_core.config import Config
from wenyi_core.sdk.clients import ModelRequest, model_client
from wenyi_core.sdk.tasks import ModelTasks

def generate(request: ModelRequest) -> str:
    assert request.operation == "translation.title" and request.json_mode
    # In production: send request.messages to your own client and return its raw text.
    return '{"titles": ["港口"]}'

mine = model_client(generate, revision="my-local-title-model-v1")
titles = ModelTasks(Config(source_lang="en", target_lang="zh"), client=mine)
assert titles.translate_titles(["Harbor"]) == ["港口"]
```

Dispatch on `request.operation` to use different engines for different tasks.
`messages` is detached, `json_mode` and `max_tokens` tell your host what is being
requested. To pass ordinary dictionaries to an existing chat client:

```python
def adapt_chat(chat):
    def generate(request):
        return chat([dict(m) for m in request.messages],
                    json_mode=request.json_mode, max_tokens=request.max_tokens)
    return model_client(generate, revision="my-chat-v1")
```

Keep private transport diagnostics in your host; SDK callbacks that raise an
exception produce `ModelCallError` without logging the original request.
Official tasks still validate their usual response; if you want an
unrelated protocol, use the first path. For a service that reports token usage:

```python
from wenyi_core.sdk.clients import ModelReply, UsageSample

def metered(request):
    return ModelReply(generate(request), UsageSample(8, 4, 12))  # Example reported counts.

metered_client = model_client(metered)
```

Your host owns credentials, transport retries, timeouts and any concurrency.
Supply `cancel=your_cancel_function` if it can interrupt requests. Returning
plain text does not invent token totals. Persisted books require a nonsecret
`revision=` for this adapter; change it when weights, dispatch or inference
settings change. See the [executable custom-model example](../../examples/sdk/custom_model.py).

## Run a step without a model

Suppose you have a two-passage batch. The first already has a draft, but a name
needs correcting. The second has not been translated. This example changes only
the first passage; it needs no credentials and makes no model calls.

```python
from wenyi_core.sdk.steps import Passage, apply_step

batch = (
    Passage("1:0", "At the watch station.", "在观察站。"),
    Passage("1:1", "The tide turned."),
)

def house_terms(passages):
    targets = {}
    for p in passages:
        if p.target is None:
            raise ValueError(f"Missing draft for {p.id}")
        targets[p.id] = p.target.replace("观察站", "值班站")
    return targets

revised = apply_step(batch, house_terms, only="1:0")
assert revised[0].target == "在值班站。"
assert revised[1].target is None and batch[0].target == "在观察站。"
```

`Passage(id, source, target=None)` is immutable. Choose a stable, unique ID
within the batch; `None` means pending, while `""` is a saved blank target.
`apply_step` passes the selected passages to your callable in input order. The
callable must return **one target string per selected ID**. Missing or unexpected
IDs are rejected; results are matched by ID, not by dictionary order. The original
batch is never modified. Omit `only` to select all passages, or use `only=[]` to
select none. A check that only produces a report can simply read the tuple.

## Compose translation and polishing

Continue from `revised` above. Polish the external draft directly, then translate
the missing passage. Both steps use the same `apply_step` as your own function:

```python
from wenyi_core.config import Config
from wenyi_core.sdk.steps.models import polish_step, translate_step

config = Config(source_lang="en", target_lang="zh")
polished = apply_step(revised, polish_step(config), only="1:0")
translated = apply_step(polished, translate_step(config), only="1:1")
```

The built-in steps need an explicit source language. With a hosted model, they send
the selected text to your provider and can incur charges. Supply the provider's
credentials via its environment variable, or inject a client via `client=`.
See the [configuration reference](../reference/configuration.md) for model routes.

| Step factory | What it does |
| --- | --- |
| `translate_step(config, ...)` | Runs standard body translation only for `None` targets. Existing drafts, including blanks, are kept. Accepts prior text via `context=`. |
| `polish_step(config, ...)` | Requires a draft for every selected passage. Preserves blank drafts and sends the source and current nonblank drafts in a fresh conversation. Invalid model output raises an error. |

Both accept `glossary_terms=` and `style=`. Build a new step to use changed settings
or terminology. You choose the batch size, context, and where to inspect or save the
result. These are candidates, not book checkpoints: the SDK does not prepare a book,
align formatting, record project usage, or publish the result.

```python
from wenyi_core.models.glossary import GlossaryTerm

translation = translate_step(
    config, glossary_terms=[GlossaryTerm("watch station", "值班站")],
    context="The keeper is on night duty.", style="Use short sentences.",
)
first_request = translation.prepare(batch, only="1:1")
```

### Change language rules without rewriting a prompt

Pass `policy=` to either factory. Unspecified rules inherit Wenyi's defaults;
`""` clears the corresponding editable rule. For example, this changes punctuation
only for this editor. Preparing and inspecting the selected draft does not contact
the provider or need credentials:

```python
from wenyi_core.sdk.steps.models import LanguagePolicy

house = LanguagePolicy(punctuation="Use corner brackets for direct speech.")
editor = polish_step(config, policy=house)
prepared = editor.prepare(revised, only="1:0")
assert "Use corner brackets" in prepared.messages[0]["content"]
```

The available fields are `source_guidance`, `target_guidance`, `pair_guidance`
(e.g. forms of address), and `punctuation`. You can also pass a function that
takes a `PolicyContext` and returns a `LanguagePolicy`, for example to select a
rule by `context.source` and `context.target`. It runs once when binding the step.
These rule overrides do not install global settings. For task-specific guidance,
pack-local language variants, and independent export policy, see
[SDK language packs](sdk/models.md).

```python
def by_direction(direction):
    if (direction.source, direction.target) == ("en", "zh"):
        return LanguagePolicy(target_guidance="Use concise shipboard notices.")
    return LanguagePolicy()

editor = polish_step(config, policy=by_direction)
```

### Replace the complete prompt

Pass `prompt=` to supply the actual text messages for a translation or polishing
request. For example, the following editor needs neither Wenyi's wording nor a
preceding translation conversation:

```python
import json
from wenyi_core.sdk.steps.models import PromptInput

def editorial_prompt(request: PromptInput) -> list[dict[str, str]]:
    pairs = [{"source": p.source, "draft": p.target} for p in request.passages]
    return [
        {"role": "system", "content": (
            f"Edit the drafts in {request.target_lang}. Keep names unchanged. "
            'Return JSON: {"polished": [...]} with one string per pair, in order.'
        )},
        {"role": "user", "content": json.dumps(pairs, ensure_ascii=False)},
    ]

editor = polish_step(config, prompt=editorial_prompt)
prepared = editor.prepare(revised, only="1:0")
print(prepared.messages)  # May contain private text; inspect locally.
# result = prepared.run()  # Sends this request and returns the complete updated batch.
```

- `PromptInput.passages` contains only the model-bound rows, in input order.
  The builder can read their IDs, the languages, `style`, prior `context`,
  `next_source`, glossary snapshot and resolved `policy`. To use the bound rules
  in your own wording, read `request.language_guidance` and `request.punctuation`.
  Wenyi **does not append** any of these to your messages. To adapt the official prompt instead,
  explicitly start from `request.default_messages()`.
- Return a nonempty sequence of `{role, content}` text messages (`system`, `user`
  or `assistant`). The response contract stays fixed: request `{"translations": [...]}`
  for translation or `{"polished": [...]}` for polishing, with one nonblank string
  per model-bound passage, in order. A replacement prompt does not trigger a
  hidden official tool turn or switch to the official prompt on bad output.
- `prepared.messages` is a copy of the **first** request, or `[]` when there is
  no model work. `prepared.run()` sends those messages without rerunning your
  builder. Calling it twice may incur charges twice. With the official translation
  prompt, later requests (e.g. alignment recovery) can still depend on the reply;
  ordinary provider transport retries also remain in effect.
