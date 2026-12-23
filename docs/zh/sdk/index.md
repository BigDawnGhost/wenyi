# Python SDK

文译各个应用背后的翻译引擎，就是一个普通的 Python 包。你可以用它翻译文译还不支持的格式，
自己决定怎么翻译，或者改造官方整书流程里的某几处。

```python
import wenyi_core as wy

engine = wy.Engine("deepseek", "en", "zh")
print(engine.translate(["The ferry leaves at nine."])[0])
```

翻译整本书也长不了多少。下面的程序随时可以停下，再次运行就会接着翻译：

```python
import wenyi_core as wy

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("book.wenyi", "book.epub")
for batch in project.pending("translate"):
    batch.save(engine.translate(batch))
project.write("book.zh.epub")
```

> [!NOTE]
> 这套 SDK 仍是实验性的，名称和参数可能随版本变化。
> 请在自己的程序里固定 `wenyi-core` 的版本。

只想翻译一本书？用[文译应用](../guide/index.md)就行，不需要编程。
不调用模型、只做校改，请从[编辑内容](manual/editing.md)开始。

## 三种用法

| 你想要 | 使用 | 从这里开始 |
|---|---|---|
| 自己决定先做什么后做什么、加入自己的步骤，或者翻译的根本不是书 | 像上面那样自己写循环 | [核心概念](getting-started/key-concepts.md) |
| 整本书用官方流程，只是有几处想按自己的方式来 | `wy.BookWorkflow` | [改造内置流程](manual/built-in-workflow.md) |
| 重新编排官方流程本身 | 复制一份官方流程 | [编写自己的流程](manual/own-workflow.md) |

三种用法使用同一个引擎，在一处找到的改进，在另外两处同样有效。

## 文档怎么读

- **入门**按顺序读，从一段电影字幕开始，到翻译一整本书结束。每个程序都从上往下执行，而且是完整的：
  复制到文件里就能运行。写过 Python 的 `for` 循环就够了，不需要了解大模型，
  也不需要了解文译的内部实现。
- **手册**每页讲一个主题，没有先后顺序：怎么做，以及每种选择的代价。需要哪页看哪页。
- **参考**列出所有公开名称和参数，用来查阅。

想修改引擎本身，请看[架构说明](../development/architecture.md#engine)。

`wenyi-core` 采用 [GPL-3.0-only](../../../LICENSE) 许可证。
如果要分发包含它或复制了其代码的程序，请先阅读许可条款。
