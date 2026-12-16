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

## BookResult

```python
wy.BookResult(files=(), issues=())
```

`files` 是写出的文件，`issues` 是仍然存在的审校问题。
