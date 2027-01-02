# 引擎

## Engine

```python
wy.Engine(
    model,
    source,
    target,
    models=None,
    prompts=None,
    genre="literary",
    readings="hint",
    max_workers=4,
)
wy.Engine.from_config(
    path="config.yaml",
    source=None,
    target=None,
    prompts=None,
    readings="hint",
    max_workers=4,
)  # -> Engine
```

| 参数 | 含义 |
|---|---|
| `model` | 提供商或模型的名称，或者 [`Model`](models.md#model) |
| `source`、`target` | [语言代码](../../reference/configuration.md#语言)，例如 `"en"` 和 `"zh"` |
| `models` | 一个字典，从方法名对应到别的模型，例如 `{"extract_terms": "gemini"}` |
| `prompts` | 一个字典，从方法名对应到你的要求，或对应到 [`Prompt`](#prompt) |
| `genre` | 内置提示词的版本：`"literary"` 或 `"academic"` |
| `readings` | 如何处理[文字上方的读音](../manual/prompts.md#readings)：`"hint"`、`"ignore"`、`"inline"` 或 [`Readings`](#readings) 对象 |
| `max_workers` | 一次调用最多同时发出几个请求，`align`、`revise`、`summarize` 和 `precise=True` 会用到。如果你[用多个线程调用引擎](../manual/concurrency.md#limits)，请设为 1。 |

`models` 和 `prompts` 里可以使用的名称是 `translate`、`align`、`polish`、`review`、`verify`、
`revise`、`extract_terms`、`summarize` 和 `describe_style`，其中 `align` 没有提示词。

`from_config` 从各个应用的[配置文件](../../reference/configuration.md)读取模型、语言和文体。

引擎在两次调用之间不保留状态，可以由多个线程共用。

## 打开项目

```python
engine.open(
    path, content=None, select=None, steps=None, pdf=None
)  # -> Project
```

打开 `path` 处的项目文件，没有就新建一个，返回 [`Project`](project.md)。`content` 是
[`read`](documents.md#read) 能读取的文档名，或者单元列表，每次运行都要传入。
`select` 是一个函数，对文档的每个段落回答是否翻译，其余内容保持原文。
`pdf` 是一个 [`PdfBridge`](documents.md#pdf)，用来保留 PDF 的页面。

## 翻译

```python
engine.translate(
    units,
    glossary=None,
    context=None,
    following=None,
    style="",
    synopsis="",
    digest="",
    precise=False,
    align=True,
)  # -> list[RichText]
engine.align(units, targets)  # -> list[RichText]
```

`translate` 按顺序为每个单元返回一份译文。`units` 是一个批次，或者由单元、字符串组成的列表。

| 参数 | 含义 | 批次的默认值 |
|---|---|---|
| `glossary` | 术语：`Glossary`、列表或字典 | `batch.terms()` |
| `context` | 前面的译文，或你自己写的任何文字 | `batch.recent()` |
| `following` | 下一条原文 | `batch.following()` |
| `style` | 文风指导 | |
| `synopsis` | 整部作品的概要 | |
| `digest` | 当前部分的摘要 | |
| `precise` | 写三份初稿再合成一份，请求数是四倍 | |
| `align` | 把链接、样式和丢失的对象放回原位，只看文字定不下来的，每项一次小请求。设为 `False` 时它们留在 `unresolved` 里。 | |

“批次的默认值”是你不传参数时引擎去查的内容；如果传入的不是批次，则为空。
其他方法的同名参数也是如此。

`"titles"` 组的单元，即 [`read`](documents.md#read) 放在最后的目录标题和书名，和内置流程一样交给
[`translate_titles`](steps.md#translator) 一起翻译。各参数中只有 `glossary` 对它们起作用。

`align` 方法单独完成最后一步，用于别处得到的译文。

## 改进

```python
engine.polish(
    units, glossary=None, following=None, style="", align=True
)  # -> list[RichText]
engine.review(units, glossary=None)  # -> list[Issue]
engine.verify(
    units, issues, glossary=None, synopsis="", cache=None
)  # -> list[Issue]
engine.revise(
    units, issues, glossary=None, style="", synopsis="", align=True
)  # -> list[RichText]
```

| 方法 | 结果 |
|---|---|
| `polish` | 为已有译文的单元给出更好的措辞 |
| `review` | [`Issue`](#issue) 列表，不改动译文 |
| `verify` | 对照全文之后没有被驳回的问题。传入整个项目，问题的位置以它的全部单元为准。已完成的核实保存在项目里，或 `cache` 里。 |
| `revise` | 每个单元的译文，有问题的单元会被修订 |

## 理解

```python
engine.extract_terms(
    units, targets=None, known=None, history=()
)  # -> list[Term]
engine.summarize(units, style="")  # -> str
engine.describe_style(units)  # -> str
```

| 方法 | 结果 |
|---|---|
| `extract_terms` | 人名和固定说法，以及这些单元实际使用的译法。`targets` 是 `translate` 返回的译文，先提取、再保存，中断后就不会漏掉这一批的术语；不传时使用已保存的译文。它不存储任何内容：接受哪些，由你加进术语表。`known` 是给模型看的已有术语，对批次来说就是项目的术语。用 `history` 传入前面的单元时，新术语以首次出现处的译法为准。 |
| `summarize` | 原文的概要，或空文字。传入项目，或单元列表。每章按它的 [`chapter_texts`](text.md#chapter_texts) 概括。`style` 告诉模型体裁和语气，比如 `describe_style` 的结果。 |
| `describe_style` | 文风指导，根据 [`sample_text`](text.md#sample_text) 从原文正文各处挑出的段落归纳 |

## 提问

```python
engine.ask(prompt, system="", label="custom.step")  # -> str
engine.ask_json(prompt, system="", label="custom.step")
engine.usage()  # -> dict[str, dict[str, int]]
```

`ask` 发送自己的提示词，返回回答。`ask_json` 还会解析回答，但不检查内容。
`usage` 返回到目前为止的请求数和 token 数：总量、每个模型的，以及每项工作的。
你自己的请求以 `label` 为名称。

## Issue

```python
wy.Issue(index, type, detail, suggestion, evidence=(), verified=False)
```

| 字段 | 含义 |
|---|---|
| `index` | 单元在所审校的批次或列表中的位置 |
| `type` | `missing`（漏译）、`added`（多译）、`mistranslation`（误译）、`terminology`（术语）或 `pronoun`（代词） |
| `detail`、`suggestion` | 问题是什么，怎样改 |
| `verified` | 经 `verify` 确认后为真 |
| `evidence` | 支持这个问题的段落 |

## Prompt

```python
wy.Prompt(instructions="", system=None)
```

`instructions` 追加到内置提示词后面。`system` 取代内置提示词，并会补上关于回答格式的规则。
`system` 可用于 `translate`、`polish`、`review` 和 `extract_terms`。

## Readings

```python
wy.Readings(show, instructions)
```

自定义文字上方读音的处理方式。`show(reading)` 返回模型在这个词后面看到的文字，
`instructions` 告诉模型应当如何对待它。

## parallel

```python
wy.parallel(function, items, max_workers=4)  # -> Iterator[tuple[Any, Any]]
```

同时执行多个调用，按输入顺序产出 `(item, result)`。某个调用失败时不再发起新的调用；
已经在进行的仍会交出结果，然后抛出第一个错误。见[同时翻译几个批次](../manual/concurrency.md)。
