# Python SDK：模型任务与自定义

用 `ModelTasks` 对自己的文本逐项调用 Wenyi 的模型任务。它不会创建项目、写入检查点、
合并术语或发布译文。常规正文翻译和润色请使用[可组合的文本步骤](../python-sdk.md)。

## 检测源语并绑定语言方向

请按顺序运行本页的 Python 代码块。示例的假客户端返回固定回复，不会向模型提供商发送请求。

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

检测最多发送前 1,500 个字符；样本空白或语言代码无法识别时返回 `""`。
检测不会修改已有绑定。其他依赖语言方向的任务须显式指定源语。
绑定时会复制 `Config`；要更换配置，请重新构造 `ModelTasks`。
在应用中使用已配置的路由时，可用你自己的[提供商配置](../../reference/configuration.md)
构造 `ModelTasks(config)`，也可通过 `client=` [接入自己的模型](../python-sdk.md#custom-model)。
模型调用可能向提供商发送文本、术语和其他上下文，
产生费用，传输或解析错误也可能传给调用方。只提供你愿意让模型看到的内容。

## 生成章节摘要、分析风格并汇总全书梗概

```python
terms = [GlossaryTerm("harbor", "港口")]
digest = tasks.digest_chapter(sample)
analysis = tasks.analyze_style(sample, chapter_digests=[digest])
brief = tasks.style_brief(analysis)
terms_brief = tasks.style_brief(analysis, glossary_terms=terms)
synopsis = tasks.book_synopsis([digest], style_brief=terms_brief, glossary_terms=terms)
```

章节摘要和全书梗概返回自然语言，不是 JSON。长输入可能按原顺序分块处理，再通过多次调用归并。
空结果不代表摘要已完成。`analyze_style` 期待 JSON 对象，并规范化风格字段与原文中的人物身份，
不会抽取术语。`style_brief` 不调用模型：省略 `glossary_terms` 时使用分析结果中的人物，
传入列表时改用其中的人物词条（`[]` 不列出人物）。

## 翻译标题并抽取候选术语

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

标题任务的回复用 `{"titles": [...]}`，也接受裸数组。条目顺序和数量须与输入对应；
形状或数量错误时抛出 `TitleOutputError`，空标题保持为空。
术语抽取的回复用 `{"terms": [...]}`，条目示例见上文。抽取器会规范化并筛除不合用的条目，
空列表也可能表示没有可用结果。候选不会改动传入的术语。
标题或摘要列表应传字符串序列，而非单个字符串。段落 ID 必须在批内唯一。
抽取和扫描允许 `target=""`，不允许 `target=None`。

## 独立生成三份初稿，再合成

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

每份初稿都是新的请求，忽略已有译文。合成接收原文以及恰好三份初稿，也可以用外部初稿；
只要每份的 ID、原文及顺序都一致，而且每段都有译文。两个阶段都接受
`{"translations": [...]}` 或裸数组，按原文顺序每段返回一个字符串。
设置 `allow_empty_translations=True` 可接受模型返回的空译文；不需要翻译的原文
（例如只有标点）直接保留。如果提供注释上下文，每段原文对应一个引用字典列表。
回复不合规时可能有限次重试修复，仍失败会抛出 `PrecisionError`。
两个函数都返回新段落，不保存修改。

## 定位注释范围和插入点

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

偏移量是 Unicode 字符边界，不是字节位置；范围不含结束偏移处的字符，插入点的起止偏移相同。
局部范围使用唯一 `context` 内的精确 `target_quote`；插入点使用唯一 `search`，
`replacement` 只插入给定标记。带 `object_reference` 的插入点定位的是对象本身应插入的位置，
而不是所指译文之后。覆盖整段原文的范围可无需模型直接对齐。
不能定位时，可查看 `has_unresolved` 和没有偏移量的未解决条目。
偏移量只对应精确的 `target_digest`，修改译文后须重新对齐。
此任务不会在文件中插入注释，也不会重写译文。

## 扫描一个文本块，找出 Review 候选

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

回复须包含 `complete: true`、准确的 `reviewed_segments` 数量以及 `issues` 列表（可以为空）。
可选的术语提醒引用为该段提供的备注。SDK 将从零开始的索引映射回你提供的 ID。
回执或条目不合规时会抛出 `ReviewOutputError`；`scan.repaired` 表示修复过本地解析的
JSON，不是修过译文。`scan.passages` 是扫描时的精确输入快照；扫描既不核验也不修复。
后续步骤见[基于证据的 Review](review.md)。

## 替换官方模型操作的提示词

`with_prompts` 包装客户端，只影响使用这个客户端的调用。回调返回**完整且有序**的消息序列，
或返回 `None` 沿用本轮默认消息。默认消息只读，需要改写时先复制。
每条文本消息只包含 `role` 和 `content`；角色可用 `system`、`user` 或 `assistant`。
回调抛错或返回不合规时会抛出 `PromptReplacementError`。
替换提示词不会改变路由、工具、限制或回复协议，例如标题依然要与输入一一对应：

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

按**阶段**选择回调，而不是按路由选择。`PRECISION_DRAFT`、`TRANSLATION_BODY` 和
`TRANSLATION_FALLBACK` 共用 `translation.body`；`PRECISION_SYNTHESIS`、`POLISH_BODY`
和 `POLISH_CONTINUE` 共用 `polish.body`。章节摘要与归并、注释点与范围也各自共用路由。
`request.turn` 从零开始，`turn_kind` 区分 `INITIAL`、`TOOL` 和 `REPAIR`。
后续轮次的默认消息可能带有先前的消息、证据结果或修复反馈；调整措辞时应保留这些信息。
传输层重试沿用同一份已准备的请求。`TOOL` 示例见 [Review 核验](review.md#核验候选问题)。
下面只替换精校初稿的首轮提示词，保留官方修复轮次：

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

回调是可信的本地 Python 代码，可能并发运行，应避免共享可变状态。
同一底层客户端不要叠加多层包装。`translate_step` / `polish_step` 的预览有不同的约定：
只要包装客户端替换了该步骤路由上的任一阶段，即使是同路由的其他任务，也会被拒绝。
改用步骤自己的 `prompt=`：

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

在持久化的 SDK 整书流程中使用时，请提供非空的 `revision=`，并使用 SDK 管理的本地存储，
不要传 `storage=`。状态保存在 `<state_dir>/.sdk-prompts-v1/<profile-identity>/` 下，
与默认提示词的检查点分开。回调行为或输入改变时应更新修订号；Wenyi 不会对 Python 回调代码
计算哈希。重新打开同一修订的状态时，提供相同的提示词配置。
准备和翻译操作见[带检查点的整书流程](books.md)。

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

## 使用本地语言包

`LanguagePack` 为精确的源语和目标语方向自定义提示词片段或内置写入器选项，
不会注册全局语言或增加提供商能力。`Config` 中保留内置的基础语言，在 SDK 调用上用
`source=` 和 `target=` 选择包内变体。兼容变体可用 `inherit_rules=True` 复用基础语言的规则和能力；
默认只使用自己的提示词语言名称和通用指引，仍使用基础语言的内置执行逻辑。
变体不能替换已有内置语言代码，选中变体的基础语言须与配置一致。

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

覆盖优先级从低到高为：内置规则 → 方向默认值 → 阶段（`analysis`、`translation`、`review`）
→ 任务族 → 精确模板 → 正文步骤自己的 `policy=`。`None` 表示继承，`""` 清空可编辑片段。
只有使用相应片段的模板才会受到影响；在较宽范围设置的 `guidance` 和 `style` 进入系统提示词。
用 `pack.resolve(context)` 直接预览语言方向，或用 `resolve_language_policy` 同时检查配置中的基础语言。
`plan.preview()` 可查看解析结果及指纹，不含完整模板。任务指纹可用来比较特定任务族的有效规则。

导出策略独立于提示词。EPUB/HTML 使用 `language_tag`；EPUB 启用关于页时可指定
`about_locale="en"` 或 `"zh"`；内置 DOCX 写入器使用 `docx_target_font`（`""` 禁用字体覆盖）。
同一组语言选择可传给使用内置写入器的 `render_book` 或 `backfill_book`。
自定义写入器自行决定策略。下面核对导出计划和生成的 HTML：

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

可运行示例：[模型任务](../../../../examples/sdk/model_tasks.py)、
[精校与对齐](../../../../examples/sdk/precision_and_alignment.py)、
[操作级提示词](../../../../examples/sdk/operation_prompts.py)及
[语言包](../../../../examples/sdk/language_pack.py)。在仓库根目录用 `uv run python` 运行脚本，
例如 `uv run python examples/sdk/model_tasks.py`。
