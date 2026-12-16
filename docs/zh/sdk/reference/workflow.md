# 内置流程

## BookWorkflow

```python
wy.BookWorkflow(
    engine,
    folder=...,
    select=None,
    note_context=True,
    steps=None,
    **settings,
)
workflow.run(
    source, destination, bilingual=False, progress=None
)  # -> BookResult
workflow.translate(source, progress=None)
workflow.review(source, progress=None)  # -> BookResult
workflow.export(source, destination, bilingual=False)  # -> BookResult
```

把各个应用使用的整书流程包装成一个对象，包括准备、翻译、润色、审校、修订和导出。
模型、语言、提示词、文体和读音都取自引擎。各个选项怎么用，见[改造内置流程](../manual/built-in-workflow.md)。

| 方法 | 含义 |
|---|---|
| `run(source, destination)` | 完成所有尚未完成的工作，并写出结果。 |
| `translate(source)` | 只做准备和翻译。 |
| `review(source)` | 审校并修订已经全部译完的书。 |
| `export(source, destination)` | 写出当前状态，不论是否完成，也不请求模型。 |

`bilingual=True` 时，文件名会加上 `-bi`。

| 选项 | 含义 |
|---|---|
| `folder` | 保存进度的目录，其中是书籍状态，不是项目文件。 |
| `select` | 一个函数，逐个决定单元是否翻译，与 `engine.open` 相同。被排除的单元不参与任何步骤，按原文写出，即使之前已经译过。 |
| `note_context` | 设为 `False` 时，翻译引用注释的句子不再附带注释正文。 |
| `steps` | 一个字典，从[步骤](steps.md)类对应到你的子类，流程会改用子类。 |
| 其他关键字 | [`pipeline` 配置](../../reference/configuration.md#流程设置)中的设置 |

更改后的选择只影响尚未翻译的内容；`select` 例外，它还决定已译的内容是否写出。如果设置里关闭了某项工作，却为它提供了提示词，会抛出 `ValueError`。

## BookExport

```python
wy.BookExport(
    state,
    original,
    format=None,
    bilingual=False,
    source_first=False,
    preserve_source_style=False,
    about_page=True,
)
export.format
export.policy
export.check(destination)
export.write(destination=None, pdf_timeout=600.0)  # -> str
```

写出内置流程（或[你复制的流程](../manual/own-workflow.md)）保存的书籍状态，一次写一个版本。
`workflow.export` 和各个应用都通过它写出。创建时会读取整份状态，确定格式和语言计划，但不写任何文件：
做不到的选择在任何文件出现之前就会报错。

| 参数 | 含义 |
|---|---|
| `state` | 书籍状态，即 `wenyi_core.storage` 打开的状态，或它的快照 |
| `original` | 读取这本书时用的原文件，不能改动 |
| `format` | `"epub"`、`"docx"`、`"html"`、`"markdown"`、`"txt"` 或 `"pdf"`。不提供时，HTML 和 DOCX 保持原格式，用桥接服务读取的 PDF 写成 PDF，其他写成 EPUB。 |
| `bilingual`、`source_first` | 原文和译文一起写出，译文在前或原文在前 |
| `preserve_source_style`、`about_page` | 与 [`output.bilingual_preserve_source_style` 和 `output.about_page`](../../reference/configuration.md#输出) 相同 |

| 成员 | 含义 |
|---|---|
| `format` | 将要写出的格式 |
| `policy` | 这个版本的语言计划。内置流程会在写出之前把它保存到书籍状态里。 |
| `check(destination)` | 如果 `destination` 是原文件或由原文件生成的文件，抛出 `ValueError`。`write` 自己也会检查；先写到临时文件时再单独调用它。 |
| `write(destination)` | 写出这个版本并返回路径。不提供路径时写到原文件旁边的 `output/`，例如 `book.zh.epub`。`pdf_timeout` 是桥接服务写出 PDF 最多可用的秒数。 |

## BookResult

```python
wy.BookResult(files=(), issues=())
```

`files` 是写出的文件，`issues` 是仍然存在的审校问题。
