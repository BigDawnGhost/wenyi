# 编写自己的流程

流程就是调用引擎的普通代码。你可以像[入门](../getting-started/first-book.md)里那样从零写起，
也可以从官方流程改起。

## 复制官方流程

内置流程没有任何特权。它的文件开头和你的程序一样，例如
`from wenyi_core import Aligner, Analyst, Polisher, Reviewer`，引擎里也没有任何代码依赖它。
所以把这个目录复制一份，就是一套完整的、属于你自己的流程：

```bash
uv run python -c "import shutil, wenyi_core.pipeline as p; shutil.copytree(p.__path__[0], 'my_workflow')"
```

```python
from my_workflow.workflow import BookWorkflow
```

在你动手修改之前，这个类的行为与 `wy.BookWorkflow` 完全相同。之后可以调整调用顺序、多保存一些内容，
或者去掉某个阶段。
这份代码直接调用构成引擎的各个[步骤](../reference/steps.md)，因为它的记录比项目文件更细。除了公开名称，这份代码还用到 `wenyi_core.storage` 等辅助模块，它们更容易变动。
请固定 `wenyi-core` 的版本，升级之前先把你的副本与新版原件对比一遍。

<a id="read"></a>

## 各部分在哪里

| 目录 | 阶段 |
|---|---|
| [prepare](../../../../packages/core/wenyi_core/pipeline/prepare) | 读取文件、识别语言、概括全书 |
| [translate](../../../../packages/core/wenyi_core/pipeline/translate) | 批次、润色、术语、标题、三译合润 |
| [annotate](../../../../packages/core/wenyi_core/pipeline/annotate) | 把注释、链接和样式放回原位 |
| [review](../../../../packages/core/wenyi_core/pipeline/review)、[autofix](../../../../packages/core/wenyi_core/pipeline/autofix) | 审校全书，并加以修订 |
| [finalize](../../../../packages/core/wenyi_core/pipeline/finalize) | 用 [`BookExport`](../reference/workflow.md#bookexport) 写出成品文件 |

[orchestrator.py](../../../../packages/core/wenyi_core/pipeline/orchestrator.py) 按顺序调用各个阶段。翻译循环在
[translation.py](../../../../packages/core/wenyi_core/pipeline/translate/translation.py) 里，
从 `translate_chapter` 看起。你在自己的循环里做过的每件事，它都交给了一个小方法：

| 你的循环 | 内置流程 |
|---|---|
| `for batch in project.pending(...)` | `translate_chapter` 依次处理一章的各个批次 |
| 已完成的批次自动跳过 | `_resume_batch` 同样跳过，但会先补上因中断而漏掉的对齐和术语提取 |
| `engine.translate` 查找术语、上下文和后文 | `_plan_batch`、`recent_context` 和 `following_source` |
| `engine.translate`，然后 `batch.save` | `_save_batch`，以及 [translation_batch.py](../../../../packages/core/wenyi_core/pipeline/translate/translation_batch.py) 里的 `execute` |
| `engine.translate` 把样式放回原位 | `_align_batch_context` |
| `engine.extract_terms` | `extract_batch_glossary`，章末再由 `_finish_chapter` 对整章提取一次 |

执行顺序写在 `_translate_batch` 里。各阶段背后的取舍见[翻译流程](../../guide/pipeline.md)。

## 或者只借用思路

一整套流程需要维护不少代码。很多时候保留自己的循环，只借用其中一个想法就够了，
例如[每章提取一次术语](glossary.md#which-one)。

内置流程有自己的书籍状态，包括事件日志、术语冲突和人工修改。
所以不要拿 `wy.Project` 去调用它的函数，两者并不相容。
