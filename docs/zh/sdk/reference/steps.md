# 步骤

引擎的每个方法背后都有一个步骤：它是一个类，知道某项工作的提示词，并负责检查回答。
只有要[替换内置流程的步骤](../manual/built-in-workflow.md#steps)，或者
[编写有自己记录方式的流程](../manual/own-workflow.md)时，才需要这一页。这些方法比其他部分更容易变动。
实际用法请看 [pipeline](../../../../packages/core/wenyi_core/pipeline) 里的调用方。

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

所有步骤的基类。`model` 是名称、`Model` 或客户端。撰写或检查译文的步骤还接受 `readings`。
`from_config` 用流程共享的 `Config` 和冻结的提示词创建步骤；`refresh_languages`
在识别出语言之后，重新采用配置里的语言。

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

`translate` 等同于 `engine.translate` 加上 `align=False`，而且不会自己去查任何资料；
不同的是，`"titles"` 组的单元它也当作正文来翻。
`translate_titles` 把一组标题放在一起翻译，周围不带正文。一次请求最多 40 个标题、不超过
`max_request_tokens`，更多的按顺序分成几次请求发出。

`draft` 用一次请求翻译普通段落。`translate` 抛出 `TranslationError` 的情况，`draft` 抛出的是
`wenyi_core.steps.translator.AlignmentError`，它不是 `WenyiError`。

```python
wy.Draft(targets, conversation=None, indices=())
```

`targets` 是译文。`conversation` 是产生译文的对话，没有时为 `None`。
`indices` 是对话里包含的段落；纯数字和符号不需要模型。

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

`precise=True` 背后的步骤，以及它的两个阶段。`recorder` 会收到每一次调用。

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

三份初稿和综合阶段共用的输入。

## Aligner

```python
wy.Aligner(model, source, target, max_workers=4)
aligner.align(sources, targets)  # -> list[RichText]
aligner.align_unit(unit)  # -> AlignmentResult
```

译文原样保留的文字，例如引文和变量，不用请求就能找到。区间很长时，先定位它外面的文字，剩下的就是它。
其余每项需要一次小请求。

`align_unit` 在普通文本里定位点和区间，供自己维护偏移量的格式使用。

## Polisher

```python
polisher.polish(
    units, glossary=(), style="", following=""
)  # -> list[RichText]
polisher.refine(
    draft, sources, glossary=(), style="", following=""
)  # -> list[str]
```

`refine` 在同一段对话里继续润色初稿；没有对话时新开一段。

## Reviewer

```python
reviewer.review(units, glossary=())  # -> list[Issue]
reviewer.scan(
    sources, targets, glossary=(), trace=None, object_contexts=None
)  # -> ReviewResult
```

`scan` 用一次请求审校普通的原译文段落。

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

`review_chunk` 和 `arbitrate` 使用你自己的证据索引和记录，核实一个区块，或裁定一处矛盾。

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

`propose` 返回一处修订，并绑定到它要替换的那份译文。回答不符合规则时抛出 `ReviewFixerProtocolError`。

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

`extract_and_store` 提取术语并写入流程的存储，遇到冲突时记录下来，而不是覆盖。

```python
wy.TranslatedSegmentEvidence(chapter, segment, source, target)
```

一个段落、它的译文以及所在位置。`history` 由它们组成。

## TermNotes

```python
notes.update(term, units)  # -> Term
notes.propose(term, window, hits)  # -> NoteResult
```

`update` 返回同一条术语，并把这些已译单元提供的事实写进它的备注，例如谁用这个称呼、彼此是什么关系。
`propose` 返回拟写入的备注，不改动术语；`hits` 是窗口里出现该术语的段落。

```python
wy.NoteWindow(chapter, start, pairs, history=[])
```

模型可以阅读的段落，每项是一对原文和译文。

## Analyst

```python
analyst.analyze(sample, chapter_digests=None)  # -> dict[str, Any]
analyst.style_brief(analysis)  # -> str
analyst.digest_chapter(text)  # -> str
analyst.book_synopsis(digests, analysis_brief="")  # -> str
```

`analyze` 从样本（例如 [`sample_text`](text.md#sample_text) 的返回值）里归纳体裁、语气、叙述和对白，
`style_brief` 把它浓缩成可用于 `style=` 的文字。人物和名称归术语表管理，不在分析结果里。
`digest_chapter` 概括一章，`book_synopsis` 把各章摘要合成概要。两者都保留人名的原文拼写，
译名由每次翻译请求里的术语表决定。

## detect_language

```python
wy.detect_language(model, sample)  # -> str
```

根据一段样本返回语言代码，无法识别则返回空字符串。没有内置配置的语言返回 ISO 639 代码，如 `"th"`。
