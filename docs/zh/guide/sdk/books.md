# Python SDK：可续跑的整书流程

需要 Wenyi 管理初始化、原文身份、语言检测、检查点、锁和累计用量时，用
`wenyi_core.sdk.books`。想自带解析器或回填器，用[文档适配器](documents.md)；
只需某个模型操作，用[模型任务](models.md)。两种内存接口都不需要打开书籍工作区。

## 准备、翻译指定章节、续跑

假设原文为 `harbor.txt`，用自己的目录保存状态。`Config` 选择的提供商从环境变量读取凭据；
运行模型步骤可能产生费用。需要无凭据、能直接运行的版本，见
[FakeClient 完整示例](../../../../examples/sdk/checkpointed_book.py)。

```python
from pathlib import Path
from wenyi_core.config import Config
from wenyi_core.sdk.books import open_workflow

source = Path("harbor.txt")
config = Config.from_dict({
    "language": {"source": "en", "target": "zh"},
    "paths": {"state_dir": "my-state"},
})

with open_workflow(source, config) as book:
    book.prepare()
    book.translate(chapter=0, progress=lambda done, total, label: print(label))
    print(book.status().pending)
```

章节从 0 编号。这些操作不会导出文件或发布审校修订。再次打开相同原文与目标语言即可续跑：

```python
with open_workflow(source, config) as book:
    book.translate()
    print(book.status().usage)
```

自带存储时向 `open_workflow` 传 `storage=your_store`。调用者负责关闭注入的存储；
上下文会关闭自己创建的文件适配器。不要让并发运行的书共用同一个模型客户端，
以免混用本次运行的计费与取消范围。
注入 Wenyi 路由客户端时，应使用与整书流程相同的模型路由配置；不匹配时会拒绝启动，
不会把另一套模型的结果登记在这套配置的检查点下。

## 在步骤之间调整术语

```python
from wenyi_core.models.glossary import GlossaryTerm

with open_workflow(source, config) as book:
    book.add_terms([GlossaryTerm("watch station", "观察站")])
    book.resolve_term("watch station", "值班站")
    print([(term.source, term.target) for term in book.glossary()])
```

这些操作需要项目已初始化。添加与已有词条冲突的候选不会静默替换原译名。
显式裁定影响后续工作，不会重译已完成段落。

## 查看报告、授权写回、导出

```python
with open_workflow(source, config) as book:
    report = book.review()
    print(report.issues, report.changes)
    review_id = report.result["review_id"]
```

`review()` 在影子译稿上审校，可能产生费用。即使已配置 Autofix，这个调用也不会写回正式章节。
授权是**独立调用**。核对报告、确实决定接受后，再执行：

```python
with open_workflow(source, config) as book:
    outcome = book.publish_review(review_id)
    print(outcome.result["autofix"]["status"])
    outputs = book.export("approved.epub", format="epub", overwrite=False)
    print(outputs)
```

发布要求配置已启用 Autofix，且所选报告仍匹配当前译文、术语和审校配置；
过期批准不会被自动重跑的报告替代。不写回也可以单独导出，导出读取当前状态的一致快照。
显式指定的文件名冲突时，默认换用编号后缀；`overwrite=True` 才覆盖。

已授权发布中途停止时，只读审校不会另起一轮掩盖这次发布。请显式恢复已有索引：

```python
with open_workflow(source, config) as book:
    recovered = book.resume_publication()  # None if nothing was pending.
```

## 使用自定义提示词续跑

```python
from wenyi_core.llm.factory import build_client
from wenyi_core.sdk.prompts import PromptStage, with_prompts

def nautical(request):
    return [
        {"role": "system", "content": 'Use nautical terms. Return {"translations":[...]}.'},
        dict(request.default_messages[-1]),
    ]

client = with_prompts(build_client(config), {PromptStage.TRANSLATION_BODY: nautical},
                      revision="nautical-v1")
with open_workflow(source, config, client=client) as book:
    book.translate()
```

这里必须给出非空修订号。回调逻辑或外部输入变化时，要更新 `revision`。
修订号或替换阶段集合不同时，在 `state_dir/.sdk-prompts-v1` 下另开账本，
不会挪用默认流程的缓存或清除别人已确认的译文。修订化提示词需要 SDK 管理的本地存储。
非内置语言变体和逐任务语言包使用[内存接口](models.md)，不借用已有整书账本。
