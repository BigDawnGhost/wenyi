# Python SDK: model tasks and customization

Use `ModelTasks` to call one Wenyi model task at a time over text you own. It
doesn't create a project, write checkpoints, merge glossary terms, or publish
translations. For ordinary body translation and polishing, use the
[composable text steps](../python-sdk.md).

## Detect the source and bind the direction

Run the Python blocks on this page in order. The shared fake client supplies
fixed replies; nothing is sent to a provider.

```python
import json

from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.glossary import GlossaryTerm
from wenyi_core.sdk.steps import Passage
from wenyi_core.sdk.tasks import ModelTasks

replies = {
    "language.detect": {"language": "en"},
    "synopsis.chapter": "Ada 离开了港口。",
    "analysis.style": {"tone": "克制", "style_guide": ["保留短句。"]},
    "synopsis.book": "故事从 Ada 离开港口开始。",
    "translation.title": {"titles": ["离港"]},
    "glossary.extract": {"terms": [{"source": "Ada", "target": "阿达", "type": "person"}]},
}

def reply(_messages, operation, json_mode):
    value = replies[operation]
    return json.dumps(value, ensure_ascii=False) if json_mode else value

client = FakeClient(reply)
sample = "Ada left the harbor."
detector = ModelTasks(Config(source_lang="auto", llm={"preset": "fake"}), client=client)
source = detector.detect_source_language(sample)
if not source:
    raise ValueError("Choose a supported source language explicitly.")
config = Config(source_lang=source, target_lang="zh", llm={"preset": "fake"})
tasks = ModelTasks(config, client=client)
```

Detection sends at most the first 1,500 characters; blank samples and
unrecognized language codes return `""`. It never changes a binding. Set an
explicit source for language-dependent tasks. Each binding copies `Config`;
rebind to change configuration. To use the configured routes in your
application, construct `ModelTasks(config)` with your own
[provider configuration](../../reference/configuration.md), or
[bring your own model](../python-sdk.md#custom-model) through `client=`.
Model calls can send text, glossary entries, and other supplied context to the provider and incur
charges; transport and parsing errors can propagate. Only hand over context
you intend the model to see.

## Digest, analyze, and summarize

```python
terms = [GlossaryTerm("harbor", "港口")]
digest = tasks.digest_chapter(sample)
analysis = tasks.analyze_style(sample, chapter_digests=[digest])
brief = tasks.style_brief(analysis)
terms_brief = tasks.style_brief(analysis, glossary_terms=terms)
synopsis = tasks.book_synopsis([digest], style_brief=terms_brief, glossary_terms=terms)
```

Digests and synopses return prose, not JSON; large inputs may take multiple
ordered map/reduce calls. An empty digest or synopsis is not a completed
summary. `analyze_style` expects a JSON object and normalizes style fields and
source character identities; it does not extract terminology. `style_brief`
makes no model call: omit `glossary_terms` to use analysis characters, or pass
a list to use its person entries instead (`[]` suppresses the character list).

## Translate titles and extract candidate terms

```python
titles = tasks.translate_titles(["Leaving the harbor"], glossary_terms=terms)
draft = (Passage("opening", sample, "阿达离开了港口。"),)
terms_found = tasks.extract_glossary(draft, glossary_terms=terms)
assert titles == ["离港"] and terms_found[0].source == "Ada"

try:
    tasks.extract_glossary([Passage("pending", sample)])
except ValueError as error:
    print(error)
```

Title replies use `{"titles": [...]}` (a bare array also works). Order and
count must match; a count or shape mismatch raises `TitleOutputError`, and a
blank title stays blank. Glossary replies use `{"terms": [...]}` with entries
such as the one above. The extractor normalizes and filters rows; an empty
list can also mean no usable terms. Candidates don't change supplied terms.
Pass a sequence of strings, not one string, for lists of titles or digests.
Passages need unique IDs within the batch. For extraction and scanning,
`target=""` is allowed but `target=None` is not.

## Generate three independent drafts, then synthesize

```python
from wenyi_core.sdk.tasks import PrecisionError

initial = iter([["阿达离港了。"], ["阿达离开港口了。"], ["阿达走出了港口。"]])

def precision_reply(_messages, operation, _json_mode):
    if operation == "translation.body":
        return json.dumps(next(initial), ensure_ascii=False)
    assert operation == "polish.body"
    return '{"translations":["阿达离开了港口。"]}'

precision = ModelTasks(config, client=FakeClient(precision_reply))
sources = (Passage("opening", sample),)
options = dict(
    glossary_terms=terms, context="Ada said goodbye.", style=brief,
    book_synopsis=synopsis, chapter_digest=digest, next_source="The tide turned.",
    annotation_contexts=[[]], allow_empty_translations=False,
)
drafts = [precision.precision_draft(sources, **options) for _ in range(3)]
final = precision.precision_synthesize(sources, drafts, **options)

try:
    precision.precision_synthesize(sources, drafts[:2])
except PrecisionError as error:
    print(error)

blank_model = ModelTasks(config, client=FakeClient(lambda *_: '[""]'))
assert blank_model.precision_draft(sources, allow_empty_translations=True)[0].target == ""
```

Each draft is a fresh request and ignores existing targets; synthesis takes
the sources and exactly three drafts, including external ones if their IDs
and sources match in order and all targets are present. Both stages accept
`{"translations": [...]}` or a bare array with one string per source in order.
Set `allow_empty_translations=True` to permit blank model targets. Sources
that need no translation (such as punctuation-only text) pass through.
Annotation context, if supplied, is one list of reference dicts per source.
Invalid model output can trigger bounded repairs, then `PrecisionError`; the
functions return new passages, not a saved change.

## Locate annotation ranges and points

```python
from wenyi_core.alignment import AlignmentUnit, target_digest

def alignment_reply(messages, _operation, _json_mode):
    data = json.loads(messages[-1]["content"].split("\n", 1)[1])
    if "markers" in data:
        return json.dumps({
            "id": data["id"], "search": "阿达离开", "replacement": f"阿达{data['markers'][0]}离开",
        }, ensure_ascii=False)
    return '{"target_quote":"阿达","context":"阿达离开"}'

aligner = ModelTasks(config, client=FakeClient(alignment_reply))
target = final[0].target
assert target is not None
unit = AlignmentUnit("opening", sample, target, (
    {"id": "name", "mode": "range", "source_start": 0, "source_end": 3},
    {"id": "note", "mode": "point", "source_start": 3, "source_end": 3},
))
[placement] = aligner.align_annotations([unit])
assert not placement.has_unresolved and placement.target_digest == target_digest(target)
assert placement.placements[0]["target_end"] == placement.placements[1]["target_start"] == 2
```

Offsets are Unicode character boundaries, not byte offsets; ranges exclude
the end offset and points have equal start and end offsets.
Partial ranges use an exact `target_quote` within unique
`context`. Points use a unique `search` and a `replacement` that only inserts
the supplied marker. A point with `object_reference` locates an object's
insertion boundary rather than following a translated referent. A whole-source
range can align without a model. If an item can't be placed, inspect
`has_unresolved` and the unresolved placement (no offsets). Offsets belong
to the exact `target_digest`; re-align after editing. This does not place
annotations in a file or rewrite target text.

## Scan a chunk for Review candidates

```python
def scan_reply(*_):
    return json.dumps({
        "complete": True, "reviewed_segments": 1,
        "issues": [{"index": 0, "type": "terminology", "detail": "Check Ada.",
                    "suggestion": "Use the established name."}],
        "glossary_alerts": [{"index": 0, "note_id": 0, "detail": "Check the name."}],
    })

note = GlossaryTerm("Ada", "阿达", note="Use her name, not her title.")
objects = [[{"target_key": "fig1", "source": "Harbor map", "marker": "obj", "source_offset": "0"}]]
scan = ModelTasks(config, client=FakeClient(scan_reply)).scan_chunk(
    final, glossary_terms=[note], object_contexts=objects,
)
assert scan.issues[0]["passage_id"] == scan.glossary_alerts[0]["passage_id"] == "opening"
```

The reply must include `complete: true`, the exact `reviewed_segments` count,
and an `issues` list even when empty. Optional glossary alerts reference
notes supplied for that paragraph. The SDK maps zero-based indices back to
your IDs. Invalid receipts or rows raise `ReviewOutputError`; `scan.repaired`
indicates local JSON repair, not a text correction. `scan.passages` is the
exact input snapshot. Nothing is verified or fixed. Continue with
[evidence Review](review.md).

## Replace an official operation's prompts

`with_prompts` wraps a client for the calls you pass it to. The callback can
return the **entire** ordered message sequence or `None` to leave that turn
unchanged. Default messages are read-only; copy them to edit. Return only
`{"role": ..., "content": ...}` text messages with roles `system`, `user`, or
`assistant`; an invalid result or callback error raises
`PromptReplacementError`. Replacing wording does not change routing, tools,
limits, or response rules. For example, a title-only replacement still needs
one title per input:

```python
from wenyi_core.sdk.prompts import PromptRequest, PromptStage, PromptTurn, with_prompts

def titles_prompt(request: PromptRequest):
    assert request.operation == "translation.title" and request.json_mode
    return [
        {"role": "system", "content": 'Translate into Chinese. Return {"titles": [...]}.'},
        dict(request.default_messages[-1]),
    ]

titled = with_prompts(client, {PromptStage.TRANSLATION_TITLE: titles_prompt})
assert ModelTasks(config, client=titled).translate_titles(["Leaving the harbor"]) == ["离港"]
```

Select by **stage**, not by route. `PRECISION_DRAFT`, `TRANSLATION_BODY`, and
`TRANSLATION_FALLBACK` share `translation.body`; `PRECISION_SYNTHESIS`,
`POLISH_BODY`, and `POLISH_CONTINUE` share `polish.body`. Other shared routes
include chapter digest/merge and annotation point/range. `request.turn` starts
at zero and `turn_kind` distinguishes `INITIAL`, `TOOL`, and `REPAIR`.
Continuation defaults can carry earlier messages, evidence results, or repair
feedback. Keep them when adapting; transport retries reuse the prepared request.
See [Review verification](review.md#verify-a-candidate) for a `TOOL` example.
For example, override the initial precision draft but preserve official repairs:

```python
def draft_prompt(request: PromptRequest):
    assert request.stage == PromptStage.PRECISION_DRAFT
    assert request.operation == "translation.body"
    if request.turn_kind is not PromptTurn.INITIAL:
        assert request.turn == 1 and request.turn_kind is PromptTurn.REPAIR
        return None
    messages = [dict(message) for message in request.default_messages]
    messages[0]["content"] += "\nUse plain prose."
    return messages

attempts = iter(["[]", '["阿达离开了港口。"]'])
fake = FakeClient(lambda *_: next(attempts))
profile = {PromptStage.PRECISION_DRAFT: draft_prompt}
wrapped = with_prompts(fake, profile)
assert ModelTasks(config, client=wrapped).precision_draft(sources)[0].target == target
```

Callbacks are trusted local Python and can run concurrently. Avoid shared
mutable state in them. Wrap the underlying client only once. The
`translate_step` / `polish_step` preview contract is different: a wrapped
client that replaces any stage on that step's route is rejected, even if the
stage is a different task on the same route. Use the step's `prompt=` instead:

```python
from wenyi_core.sdk.steps.models import translate_step

try:
    translate_step(config, client=wrapped)
except ValueError as error:
    print(error)

def step_prompt(request):
    messages = request.default_messages()
    messages[0]["content"] += "\nUse plain prose."
    return messages

step_client = FakeClient(lambda *_: '{"translations":["阿达离开了港口。"]}')
prepared = translate_step(config, client=step_client, prompt=step_prompt).prepare(sources)
assert prepared.run()[0].target == target
assert step_client.calls[0]["messages"] == prepared.messages
```

For persisted SDK book workflows, pass a nonblank `revision=` and use
SDK-managed local storage, not `storage=`. State is isolated below
`<state_dir>/.sdk-prompts-v1/<profile-identity>/`, separate from default
checkpoints. Update the revision when callback behavior or its inputs change;
Wenyi does not hash your Python code. Supply the same profile when reopening
that revision's state. See the [checkpointed book workflow](books.md)
for preparing and translating a book.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from wenyi_core.sdk.books import open_workflow

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    path = root / "harbor.txt"
    path.write_text(sample, encoding="utf-8")
    persisted = config.model_copy(update={"state_dir": str(root / "state")})
    versioned = with_prompts(
        FakeClient(reply), {PromptStage.TRANSLATION_TITLE: titles_prompt}, revision="press-v1",
    )
    with open_workflow(path, persisted, client=versioned):
        assert any((root / "state" / ".sdk-prompts-v1").iterdir())
```

## Use a local language pack

A `LanguagePack` customizes prompt fragments or native writer options for an
exact source/target direction. It isn't a global registry or a new provider
capability. Put built-in execution bases in `Config`, and select pack variants
with `source=` and `target=` on the SDK call. `inherit_rules=True` is for
compatible variants that should reuse base language rules and capabilities;
by default a variant uses its own label and shared guidance while retaining
the base's packaged execution behavior. A variant cannot replace a built-in
language code, and the selected bases must match the configuration.

```python
from wenyi_core.sdk.languages import (
    DirectionPolicy, ExportLanguage, LanguagePack, LanguagePolicy, LanguageVariant,
    PolicyContext, resolve_language_policy,
)

pack = LanguagePack(
    "Harbor Press",
    variants=[
        LanguageVariant("en-AU", base="en", label="Australian English", inherit_rules=True),
        LanguageVariant("zh-x-press", base="zh", label="Harbor Press Chinese"),
    ],
    directions={("en-AU", "zh-x-press"): DirectionPolicy(
        defaults=LanguagePolicy(
            source_guidance="Keep the original point of view.",
            target_guidance="Write concise dialogue.",
            pair_guidance="Keep port names as glossary entries.",
        ),
        phases={"translation": LanguagePolicy(style="Use plain prose.")},
        tasks={
            "chapter_digest": LanguagePolicy(digest_length="50 words"),
            "book_synopsis": LanguagePolicy(synopsis_length="100 words"),
            "glossary_extractor": LanguagePolicy(term_guidance="Prefer recurring names."),
            "title_translator": LanguagePolicy(title_rule="Use short titles."),
            "title_translator_user": LanguagePolicy(guidance="Keep chapter numbers."),
            "translator_system": LanguagePolicy(pair_guidance=""),
        },
        export=ExportLanguage(language_tag="zh-x-press", about_locale="zh",
                              docx_target_font="Noto Serif CJK SC"),
    )},
)
selection = dict(language_pack=pack, source="en-AU", target="zh-x-press")
title_context = PolicyContext("en", "zh", task_groups=("title_translator",))
plan = resolve_language_policy(title_context, **selection)
assert plan.context.target == "zh-x-press" and plan.target_profile == "zh"
assert pack.resolve(plan.context).fingerprint == plan.fingerprint
assert plan.task_fingerprint("title_translator") != (
    resolve_language_policy(title_context).task_fingerprint("title_translator")
)
assert ModelTasks(config, client=client, **selection).translate_titles(["Leaving"]) == ["离港"]
assert "Keep chapter numbers." in client.calls[-1]["messages"][-1]["content"]

house_step = translate_step(
    config, client=step_client, **selection,
    policy=lambda context: LanguagePolicy(punctuation="Use full-width punctuation."),
)
assert "Use full-width punctuation." in house_step.prepare(sources).messages[0]["content"]
```

Precedence is packaged rules → direction defaults → phase (`analysis`,
`translation`, `review`) → task family → exact template → local body-step
`policy=`. `None` inherits and `""` clears an editable fragment. Rules only
affect templates that consume them; `guidance` and `style` at the broader
scopes go to system prompts. Use `pack.resolve(context)` to preview a direction
directly, or `resolve_language_policy` to also check the configured bases.
`plan.preview()` exposes decisions and fingerprints without the full templates.
Use task fingerprints to compare effective rules for a specific prompt family.

Export policy is independent. EPUB/HTML use `language_tag`; an enabled EPUB
about page can use `about_locale="en"` or `"zh"`; native DOCX uses
`docx_target_font` (`""` disables the override). Pass the same selection to
native `render_book` or `backfill_book`. Custom writers define their own
policies. For example, check the export plan and the resulting HTML:

```python
from wenyi_core.sdk.documents import parse_book
from wenyi_core.sdk.editions import backfill_book, render_book

export_context = PolicyContext("en", "zh", phase="export", format="html")
export_plan = resolve_language_policy(export_context, **selection)
assert export_plan.preview()["export"]["language_tag"] == "zh-x-press"
assert export_plan.fingerprint != resolve_language_policy(export_context).fingerprint

with TemporaryDirectory() as tmp:
    source_file = Path(tmp) / "harbor.html"
    source_file.write_text(f'<!doctype html><html lang="en"><body><p>{sample}</p></body></html>',
                           encoding="utf-8")
    book = parse_book(source_file, config)
    for write in (render_book, backfill_book):
        output = write(book, Path(tmp) / "edition.html", **selection)
        assert 'lang="zh-x-press"' in output.read_text(encoding="utf-8")
```

Runnable examples: [model tasks](../../../examples/sdk/model_tasks.py),
[precision and alignment](../../../examples/sdk/precision_and_alignment.py),
[operation prompts](../../../examples/sdk/operation_prompts.py), and
[language packs](../../../examples/sdk/language_pack.py). From the repository root,
run a script with `uv run python`, for example
`uv run python examples/sdk/model_tasks.py`.
