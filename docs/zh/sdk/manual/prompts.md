# 提示词与上下文

一次请求由三部分组成：工作要求、供模型参考的资料，以及要处理的文本。前两部分由你控制。

## 追加要求

```python
engine = wy.Engine(
    "deepseek",
    "en",
    "zh",
    prompts={
        "translate": "Keep the names of ships in English.",
        "polish": "Prefer short sentences.",
    },
)
```

键就是引擎的方法名。你的文字会追加到文译内置的提示词后面。建议从这里开始：
常见的问题内置提示词已经处理过了，你只需要说明自己的文本特别在哪里。

<a id="replace-the-prompt"></a>

## 替换提示词

```python
prompt = wy.Prompt(system="You translate weather reports. Be brief.")
engine = wy.Engine("deepseek", "en", "zh", prompts={"translate": prompt})
```

`system` 会取代内置提示词。这时引擎只补上关于回答格式的规则，免得你的提示词让程序读不懂回答。
它可用于 `translate`、`polish`、`review` 和 `extract_terms`。

提示词按原样使用，不是模板：`$5` 和 `{name}` 不需要转义。

## 提供参考资料

参考资料只供阅读，不会被翻译。对于一个批次，`translate` 自己会找到前三种：

| 参数 | 是什么 | 批次的默认值 |
|---|---|---|
| `context` | 前面的译文，让语气和人称保持连贯 | `batch.recent()` |
| `following` | 下一条原文，用于一句话被分到两个批次的情况 | `batch.following()` |
| `glossary` | 译法固定的名字和说法，见[术语表](glossary.md) | `batch.terms()` |
| `synopsis`、`digest` | 整部作品的概要，以及当前部分的摘要 | |
| `style` | 文风指导 | |

想自己决定，就传入这个参数。下面的代码让上下文短一些，并加上模型从文本里归纳的文风指导：

```python
style = engine.describe_style(project)
context = batch.recent(tokens=300)
targets = engine.translate(batch, context=context, style=style)
```

上下文越多，译文越一致，每次请求也越贵。各个方法接受哪些参数，见[参考](../reference/engine.md)。

## 文学还是学术

内置提示词有两个版本。`genre="academic"` 选用适合论文和教材的版本，更看重准确和通行的术语。
默认是 `"literary"`。它也是 `wy.Engine` 的参数。

<a id="readings"></a>

## 标在文字上方的读音

日文书籍常在文字上方标注读音（ruby，也叫振假名）。`readings` 决定模型在翻译、润色、审校、核实和修订时
看到什么，文档本身不会改变。概要、文风说明和术语始终根据带标记的提示生成，
因为术语的[读音](../reference/glossary.md)就取自这些提示。

| 值 | 模型看到 | 适合 |
|---|---|---|
| `"hint"`（默认） | 读音，并注明是提示 | 读音有助于判断是谁的人名 |
| `"ignore"` | 只有文字 | 处处注音的书 |
| `"inline"` | 写在括号里的读音 | 上方的文字另有含义的书 |

想用自己的处理方式，就传入一个 `wy.Readings` 对象：一个函数返回模型在这个词后面看到的内容，
另加一段给模型的说明。下面这个例子隐藏平假名读音，显示其他注文：

```python
import re


def show(reading):
    if re.fullmatch(r"[ぁ-ん]+", reading):
        return ""
    return f"[{reading}]"


glosses = wy.Readings(
    show,
    "Text in square brackets was printed above the word. "
    "Translate it in brackets too.",
)
engine = wy.Engine("deepseek", "ja", "zh", readings=glosses)
```

## 自己的任务

现有方法做不到的事，可以发送自己的提示词。`engine.ask` 返回文字，`engine.ask_json` 会解析回答：

```python
line = str(batch.units[0].text)
question = 'Who speaks this line? Return JSON: {"speaker": "..."}'
answer = engine.ask_json(f"{question}\n\n{line}", label="my.speaker")
print(answer["speaker"])
```

请在提示词里写明需要的 JSON 结构，引擎不检查其中的内容。`label` 是这项任务在用量统计中的名称。

## 看看实际发送了什么

[假模型](../getting-started/setup.md#dry-run)会打印每次请求。
想知道模型为什么这样回答，这是最快的办法。
