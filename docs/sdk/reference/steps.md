# Steps

Behind every method of the engine there is a step: a class that knows the prompt for one task and
checks the replies. You need this page only to
[replace a step](../manual/built-in-workflow.md#steps) of the built-in workflow or to
[write a workflow](../manual/own-workflow.md) with its own records. These methods change more often
than the rest. For worked examples, read their callers in
[pipeline](../../../packages/core/wenyi_core/pipeline).

## ModelStep

```python
wy.ModelStep(
    model,
    source,
    target,
    instructions="",
    system=None,
    genre="literary",
    readings="hint",
)
wy.ModelStep.from_config(llm, config)  # -> ModelStep
step.refresh_languages()
step.llm  # -> LLMClient
step.config  # -> Config
step.languages  # -> tuple[str, str]
```

The base class of every step. `model` is a name, a `Model` or a client. Steps that write or check a
translation also accept `readings`. `from_config` creates a step from a workflow's shared `Config`
and frozen prompts. `refresh_languages` adopts the languages of that configuration again after they
were detected.

## Translator

```python
wy.Translator(
    model,
    source,
    target,
    instructions="",
    system=None,
    genre="literary",
    readings="hint",
    max_request_tokens=4000,
)
translator.translate(
    units,
    glossary=(),
    context="",
    following="",
    style="",
    synopsis="",
    digest="",
)  # -> list[RichText]
translator.translate_titles(titles, glossary=())  # -> list[str]
translator.draft(
    texts,
    references=None,
    glossary=(),
    style="",
    context="",
    following="",
    synopsis="",
    digest="",
    allow_empty=False,
    readings=None,
)  # -> Draft
```

`translate` does the same as `engine.translate` with `align=False`, and finds nothing by itself,
but it translates units of the group `"titles"` as running text too.
`translate_titles` translates headings together, without running text around them. One request
holds at most 40 titles and `max_request_tokens`; more are sent as several requests, in order.

`draft` translates plain paragraphs in one request. Where `translate` raises `TranslationError`,
`draft` raises `wenyi_core.steps.translator.AlignmentError`, which is not a `WenyiError`.

```python
wy.Draft(targets, conversation=None, indices=())
```

`targets` are the translations. `conversation` is the exchange that produced them, or `None`.
`indices` are the paragraphs it contains; numbers and symbols need no model.

## PrecisionTranslator

```python
wy.PrecisionTranslator(
    model,
    source,
    target,
    instructions="",
    system=None,
    genre="literary",
    readings="hint",
    max_workers=3,
)
wy.PrecisionTranslator.from_config(
    llm, config, recorder=None
)  # -> PrecisionTranslator
translator.translate(
    units,
    glossary=(),
    context="",
    following="",
    style="",
    synopsis="",
    digest="",
)  # -> list[RichText]
translator.draft(inputs)  # -> list[str]
translator.synthesize(inputs, drafts)  # -> list[str]
```

The step behind `precise=True`, and its two stages. `recorder` receives every call.

```python
wy.PrecisionInputs(
    sources,
    terms,
    context,
    style,
    book_synopsis,
    chapter_digest,
    annotation_contexts,
    next_source,
    allow_empty_translations=False,
)
```

What all drafts and the synthesis are given.

## Aligner

```python
wy.Aligner(model, source, target, max_workers=4)
aligner.align(sources, targets)  # -> list[RichText]
aligner.align_unit(unit)  # -> AlignmentResult
```

Text the translation kept, such as a citation or a variable, is found without a request. For a long
span, the aligner locates the words outside it first and takes the rest. Everything else costs one
small request per item.

`align_unit` locates points and ranges in plain text, for formats that keep their own offsets.

## Polisher

```python
polisher.polish(
    units, glossary=(), style="", following=""
)  # -> list[RichText]
polisher.refine(
    draft, sources, glossary=(), style="", following=""
)  # -> list[str]
```

`refine` polishes a draft by continuing its conversation, or in a new one if there is none.

## Reviewer

```python
reviewer.review(units, glossary=())  # -> list[Issue]
reviewer.scan(
    sources, targets, glossary=(), trace=None, object_contexts=None
)  # -> ReviewResult
```

`scan` reviews plain paragraph pairs in one request.

## EvidenceReviewer

```python
wy.EvidenceReviewer.from_config(
    llm, config, operation="review.verify"
)  # -> EvidenceReviewer
checker.verify(
    units, issues, glossary=(), synopsis="", max_workers=4, cache=None
)  # -> list[Issue]
checker.review_chunk(evidence, trace, **chunk)  # -> ReviewLoopOutcome
checker.arbitrate(evidence, trace, conflict)  # -> dict[str, Any]
```

`review_chunk` and `arbitrate` verify one block, or settle one contradiction, with your own evidence
index and trace.

## Reviser

```python
wy.Reviser.from_config(llm, config, operation="review.fix")  # -> Reviser
reviser.revise(
    units, issues, glossary=(), style="", synopsis="", max_workers=4
)  # -> list[RichText]
reviser.propose(
    round_number,
    segment_ref,
    chapter,
    index,
    source,
    current_target,
    issues,
    **context,
)  # -> ProvisionalPatch
wy.Reviser.target_hash(target)  # -> str
```

`propose` returns one patch, bound to the exact translation it replaces. It raises
`ReviewFixerProtocolError` if the reply breaks the rules.

```python
wy.ProvisionalPatch(
    patch_id,
    round,
    segment_ref,
    chapter,
    index,
    before_hash,
    before,
    after,
    issue_ids,
    status="provisional",
)
patch.as_dict()  # -> dict[str, Any]
```

## TermExtractor

```python
extractor.extract(units, known=(), history=())  # -> list[Term]
extractor.extract_and_store(
    store,
    source_text,
    target_text,
    chapter,
    history=(),
    before=None,
    source_corpus=None,
    admit=None,
)  # -> dict[str, int]
```

`extract_and_store` extracts into a workflow's storage and records conflicts instead of overwriting.

```python
wy.TranslatedSegmentEvidence(chapter, segment, source, target)
```

A passage, its translation and where it is. `history` consists of these.

## TermNotes

```python
notes.update(term, units)  # -> Term
notes.propose(term, window, hits)  # -> NoteResult
```

`update` returns the same term with facts from these translated units added to its note, such as who
uses a name and in which relationship. `propose` returns proposed lines without changing the term;
`hits` are the passages of the window in which the term occurs.

```python
wy.NoteWindow(chapter, start, pairs, history=[])
```

The passages the model may read, as pairs of source and translation.

## Analyst

```python
analyst.analyze(sample, chapter_digests=None)  # -> dict[str, Any]
analyst.style_brief(analysis)  # -> str
analyst.digest_chapter(text)  # -> str
analyst.book_synopsis(digests, analysis_brief="")  # -> str
```

`analyze` describes genre, tone, narration and dialogue from a sample such as
[`sample_text`](text.md#sample_text) returns, and `style_brief` condenses that into text for
`style=`. People and their names belong to the glossary, not to the analysis. `digest_chapter`
summarizes one chapter, and `book_synopsis` merges such summaries. Both keep names in their
original spelling: the glossary of each translation request decides their translation.

## detect_language

```python
wy.detect_language(model, sample)  # -> str
```

Returns the language code of a sample of text, or an empty string if no language was
recognized. Languages without a built-in profile come back as ISO 639 codes, such as `"th"`.
