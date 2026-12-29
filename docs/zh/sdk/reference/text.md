# 文本与单元

## Unit

```python
wy.Unit(text, meta=None, id="", group="", role="body", target=None)
```

一段待翻译的文本。单元不能修改，需要改动时用 `dataclasses.replace`。

| 成员 | 含义 |
|---|---|
| `text` | 原文，类型为 `RichText`，传入字符串会自动转换。 |
| `meta` | 归你所有。引擎只保存，从不读取。 |
| `id` | 把已保存的结果与这个条目绑定，必须唯一。不填时按文本内容识别单元。 |
| `group` | 一个批次只包含同一组的单元。上下文不跨组，但文档的章节之间例外。 |
| `role` | 只有 `"body"` 和 `"title"` 会充当上下文，其他名称由你自定。 |
| `target` | 译文，没有时为 `None`。 |
| `output` | 译文，还没有译文时是原文。回写时用它。 |

要把单元存进项目，`meta` 必须由普通 JSON 值组成。

## RichText

```python
wy.RichText(text, placeholders=(), spans=(), unresolved=(), readings=False)
text.render(placeholder=None, span=None, text=None)  # -> str
text.iter_runs()  # -> Iterator[TextRun]
text.with_fallback()  # -> RichText
text.items  # -> tuple[Placeholder | Span, ...]
```

文字，加上其中有位置的区间和占位符。引擎也接受普通字符串，返回 `RichText`。
用 [`RichTextBuilder`](#richtextbuilder) 或 [`protect`](#protect) 来创建。

| 成员 | 含义 |
|---|---|
| `str(...)` | 便于阅读的文字：不含样式，只显示数据为字符串的占位符。 |
| `render(placeholder=, span=, text=)` | 按你的格式写出文本。三个函数分别负责渲染对象、包裹区间、转义普通文字。 |
| `iter_runs()` | 按阅读顺序逐个返回连续的 [`TextRun`](#textrun)，跳过 `unresolved` 中的项。要把未定位的对象补到末尾，用 `text.with_fallback().iter_runs()`。 |
| `unresolved` | 出现在译文上，列出原文中还没有可靠位置的区间和占位符。覆盖全部原文的区间不会出现在这里，它直接覆盖全部译文。`render` 不会写出它们；其中有注释以外的对象时，会记录一条警告。 |
| `with_fallback()` | 把 `unresolved` 中的占位符补到末尾，放弃其中的区间。 |
| `items` | 全部占位符和区间。 |
| `readings` | 这段文字里的 `〘…〙` 是否代表标在文字上方的读音，由 `read` 设置。 |

## TextRun

```python
wy.TextRun(text, start, end, spans=(), placeholder=None)
```

`RichText` 中一个不可变的片段。每当区间开始或结束，就切分片段。每个占位符独占一个片段。
纯文本只有一个片段，空文本没有片段。

| 字段 | 含义 |
|---|---|
| `start`、`end` | 在 `RichText.text` 中按字符计数的位置，和 Python 切片一样，不含 `end`。 |
| `text` | 切片中的文字；如果是占位符，则为 `""`。 |
| `spans` | 覆盖这个片段的 `Span` 元组，从外层到内层排列。保留原对象的范围、键和数据。 |
| `placeholder` | 普通文字为 `None`，否则是原来的 `Placeholder` 对象。即使数据是字符串，也只占一个 `OBJECT_CHAR`。 |

## RichTextBuilder

```python
builder.text(value)  # -> RichTextBuilder
builder.placeholder(data, hint="", note=False)  # -> RichTextBuilder
builder.open(data)  # -> RichTextBuilder
builder.close()  # -> RichTextBuilder
builder.build()  # -> RichText
```

按阅读顺序拼出 `RichText`。`open` 开始一个区间，`close` 结束最近的一个。这些方法可以连续调用。

## Span

```python
wy.Span(start, end, data=None, key="")
```

带样式或链接的区间，可以嵌套，不能交叉。`data` 归你所有，例如标签名或链接地址。

## Placeholder

```python
wy.Placeholder(data=None, hint="", key="", note=False)
```

模型可以移动、但不能改写的对象。

| 字段 | 含义 |
|---|---|
| `data` | 归你所有，放入回写这个对象所需的内容。如果是字符串，也会给模型看。 |
| `hint` | 告诉模型这个对象代表什么。 |
| `note` | 附着在前面文字上的东西（例如脚注号）设为真。模型翻译时不带着它，由引擎放回去。 |

`key` 用来在译文里认出同一个区间或占位符，由 `RichTextBuilder` 分配。

## protect

```python
wy.protect(text, pattern)  # -> RichText
```

把正则表达式匹配到的每一处变成占位符，匹配到的文字就是它的数据。

## split_text

```python
wy.split_text(text, max_tokens)  # -> list[str]
```

在句末把一段长文本切成若干部分，每部分不超过 `max_tokens` 个 token。单个句子仍然超长时，在句子内部再切。
放得下的文本就是一部分；把各部分拼起来，正好是原来的文本。内置流程按这种方式分段保存长段落，
`Translator` 遇到一次请求放不下的单元也这样切。

## sample_text

```python
wy.sample_text(units, tokens=6000, windows=5, labeled=True)  # -> str
```

挑出约 `tokens` 个 token 的连续正文，代表 `units` 的全貌，例如交给 `Analyst.analyze`。只有角色为
`"body"` 的单元参与（一个也没有时才用全部单元），因此目录、注释和正文前后的页面不会入选；普通字符串算作正文。
正文放得下时原样返回。否则样本由 `windows` 段组成，取自正文中均匀分布的位置：五段时位于 10%、30%、50%、
70% 和 90% 处。每段是同一 `group` 里相邻的单元，只在句末截断。`labeled` 为真时，每段开头有一行标注，
说明它所在的位置和之前最近的标题。`describe_style` 读的就是这样的样本。内置流程检测语言时，
从中间取一段不带标注的文字：`wy.sample_text(units, 400, windows=1, labeled=False)`。

## join_text

```python
wy.join_text(parts, translations)  # -> str
```

把同一段文本各部分的译文拼起来。模型翻译时会丢掉首尾的空白，这里会补回两段译文之间：
原文那里有空白就补，没有空格的文字译成用空格的文字时，在句末补一个空格。其余一概不变。

## chapter_texts

```python
wy.chapter_texts(units)  # -> dict[str, str]
```

按 `group` 给出每组用来写摘要的文字：角色为 `title` 或 `body` 的单元按原顺序排列，每个一行。
脚注、图片说明、图注和页眉不算在内；没有 `body` 单元的组也不算，比如只有一个标题的页面。
`Engine.summarize` 和内置流程都按这段文字概括各章。

## OBJECT_CHAR

字符 U+FFFC，在 `RichText.text` 里占据每个占位符的位置。
