# Python SDK

安装 `wenyi-core` 就可以用 Python 搭建自己的翻译流程。可以从文件、外部初稿、
单个模型任务或已保存的书开始，不需要 CLI 或 HTTP 服务。只有需要断点续跑的整书接口才用到项目存储。

| 我想做什么 | 接口与可运行示例 |
| --- | --- |
| 只译或润色选定段落，插入自己的 Python 函数，预览完整替换的提示词 | `wenyi_core.sdk.steps`，见本页下方 |
| 接入自己的模型，或者让推理完全在 Wenyi 之外运行 | [两种自带模型的方式](#custom-model) |
| 惰性读取批次，在步骤之间改提示词、改稿，自选术语抽取的时机与范围 | [逐批流程与术语控制](sdk/stream.md) |
| 解析自有格式，更改切分或组批，回填原模板或生成新版本 | [文档、回填与导出](sdk/documents.md) |
| 单独理解原文、翻标题、抽术语、三稿合成或对齐；使用语言包和模型提示词 | [模型任务、语言包与提示词](sdk/models.md) |
| 查证据、复核或裁定建议、预览并选择要采纳的修订 | [证据审校与采纳](sdk/review.md) |
| 续跑本地项目、维护术语表、显式发布已核对的修订 | [可续跑的整书流程](sdk/books.md) |

### 组合接口的约定

稳定入口是本指南链接的模块中的公开函数与类型，不是 Agent 的私有属性或状态目录结构。
文本步骤的 `prepare` 只准备请求；模型调用产出候选；`edit_targets`／`with_passages`
返回新值；`render_book`／`backfill_book` 才向指定文件发布产物。只有可续跑的整书接口
修改书籍状态。审校发现问题或抽到术语都不等于同意采纳。段落 ID 绑定对应原文，
不靠文本相同或列表位置匹配。

[公开接口自举样例](../../../examples/sdk/reference_workflow.py)用同一套接口组合了解析、
章节／全书理解、带上下文的初译、润色、术语抽取、审校与 TXT 导出。无需凭据即可运行：

```bash
uv run python examples/sdk/reference_workflow.py
```

该样例有测试保证不使用整书编排器、不创建隐藏项目。它是内存配方，**不重复实现**
检查点或正式 Autofix，也不表示已复刻默认整书流程的模型质量。

## 安装 Core

Core 需要 Python 3.10+。在 Python 项目里可以用 `uv add wenyi-core` 添加发行版。
要使用与本页相同修订的源码，先激活虚拟环境，再从仓库根目录运行
`uv pip install ./packages/core`。源码构建需要 [Rust 和本机链接器](../CONTRIBUTING.md#从源码运行-cli)。

段落类型和组合函数从 `wenyi_core.sdk.steps` 导入，调用模型的文本步骤从
`wenyi_core.sdk.steps.models` 导入。

<a id="custom-model"></a>

## 两种自带模型的方式

**只让 Wenyi 负责文档。** 你可以直接调用自己的 Python 函数、HTTP 服务或本地推理引擎。
下面用 `local_translate` 代表你的模型；替换函数体即可，不需要任何 Wenyi 模型配置、客户端或提示词：

```python
from dataclasses import replace
from wenyi_core.sdk.steps import Passage

def local_translate(text):
    return {"The tide turned.": "潮水转向了。"}[text]  # Offline stand-in for your model.

rows = (Passage("p1", "The tide turned."),)
translated = tuple(replace(p, target=local_translate(p.source)) for p in rows)
```

如果 `rows` 来自 `book.passages()`，将 `translated` 传给 `book.with_passages()`，
再选用[自己的或内置的 writer](sdk/documents.md)。Wenyi 不要求知道译稿是怎样产生的。

**保留 Wenyi 的任务，只把推理交给自己的模型。** `model_client(generate)` 将同步回调适配成
SDK 文本步骤、`ModelTasks`、证据审校和整书流程都能接受的 `client=`。
不需要注册 provider，也不需要 Wenyi 模型账户。以下用本地测试模型运行标题翻译：

```python
from wenyi_core.config import Config
from wenyi_core.sdk.clients import ModelRequest, model_client
from wenyi_core.sdk.tasks import ModelTasks

def generate(request: ModelRequest) -> str:
    assert request.operation == "translation.title" and request.json_mode
    # In production: send request.messages to your own client and return its raw text.
    return '{"titles": ["港口"]}'

mine = model_client(generate, revision="my-local-title-model-v1")
titles = ModelTasks(Config(source_lang="en", target_lang="zh"), client=mine)
assert titles.translate_titles(["Harbor"]) == ["港口"]
```

可以按 `request.operation` 将不同任务分派给不同模型。`messages` 与内部请求隔离，
`json_mode`、`max_tokens` 表示本次请求的模式和输出限制。现有聊天客户端如果需要普通字典，可以这样对接：

```python
def adapt_chat(chat):
    def generate(request):
        return chat([dict(m) for m in request.messages],
                    json_mode=request.json_mode, max_tokens=request.max_tokens)
    return model_client(generate, revision="my-chat-v1")
```

原始传输错误留在自己控制的宿主中调试；推理回调抛出异常时，SDK 返回 `ModelCallError`，
不记录原始请求内容。内置任务仍按原有协议校验返回值；
若需要完全不同的协议，用第一种方式。模型服务返回用量时可以这样接：

```python
from wenyi_core.sdk.clients import ModelReply, UsageSample

def metered(request):
    return ModelReply(generate(request), UsageSample(8, 4, 12))  # Example reported counts.

metered_client = model_client(metered)
```

凭据、网络重试、超时和并发由你自己的推理端负责；支持中断时可传 `cancel=your_cancel_function`。
只返回文本不会虚构 token 用量。使用此适配器续跑整书必须传非敏感的 `revision=`，
权重、分派规则或影响推理的设置变化时要更新。见[自带模型的可运行示例](../../../examples/sdk/custom_model.py)。

## 不调用模型，先跑一个自己的步骤

假设拿到两段文字：第一段已有初稿，其中一个术语待改；第二段还没有翻译。
下面只处理第一段，不需要凭据，也不会调用模型。

```python
from wenyi_core.sdk.steps import Passage, apply_step

batch = (
    Passage("1:0", "At the watch station.", "在观察站。"),
    Passage("1:1", "The tide turned."),
)

def house_terms(passages):
    targets = {}
    for p in passages:
        if p.target is None:
            raise ValueError(f"Missing draft for {p.id}")
        targets[p.id] = p.target.replace("观察站", "值班站")
    return targets

revised = apply_step(batch, house_terms, only="1:0")
assert revised[0].target == "在值班站。"
assert revised[1].target is None and batch[0].target == "在观察站。"
```

`Passage(id, source, target=None)` 不可变。ID 由调用者指定，须在批内唯一且稳定；
`None` 表示待译，`""` 表示已保存的空译文。`apply_step` 按原始顺序把选中段落传给函数。
函数必须为**每个选中 ID 返回一个译文字符串**。缺少或多出 ID 都会报错；结果按 ID
合回，不依赖字典顺序，也不改动输入批次。省略 `only` 表示选中整批，传 `only=[]`
表示一段也不选。只生成报告的检查函数直接读取元组即可。

## 组合初译和润色

接着使用上例的 `revised`：只润色已有初稿，再单独翻译缺失的段落。
内置步骤和自己的函数都使用同一个 `apply_step`：

```python
from wenyi_core.config import Config
from wenyi_core.sdk.steps.models import polish_step, translate_step

config = Config(source_lang="en", target_lang="zh")
polished = apply_step(revised, polish_step(config), only="1:0")
translated = apply_step(polished, translate_step(config), only="1:1")
```

内置步骤须显式指定源语言。使用托管模型时，选中的文本会发送到提供商，可能产生费用。
通过提供商对应的环境变量配置凭据，或通过 `client=` 注入客户端。模型路由见
[配置参考](../reference/configuration.md)。

| 步骤工厂 | 行为 |
| --- | --- |
| `translate_step(config, ...)` | 只对 `target is None` 的段落做标准初译；已有初稿（包括空译文）保留。可通过 `context=` 传入前文。 |
| `polish_step(config, ...)` | 要求每个选中段落已有初稿。空白译文原样保留；其余段落使用原文和当前译文开启新对话。模型返回不合规时会报错。 |

两个步骤都支持 `glossary_terms=` 和 `style=`；调整配置或术语后，重新构造步骤即可。
由你决定批次大小、上下文，以及何时核对或保存结果。返回的是候选译文，不是书籍检查点：
SDK 不会准备全书、对齐版式、写入项目用量或发布译文。

```python
from wenyi_core.models.glossary import GlossaryTerm

translation = translate_step(
    config, glossary_terms=[GlossaryTerm("watch station", "值班站")],
    context="The keeper is on night duty.", style="Use short sentences.",
)
first_request = translation.prepare(batch, only="1:1")
```

### 只改语言规则，不重写提示词

两个步骤都接受 `policy=`。不指定的规则沿用官方设置，传 `""` 则清空相应的可编辑规则。
例如，下面只改变这一个润色步骤的标点规则。准备并查看选中段落的请求不需要凭据，也不会联系模型提供商：

```python
from wenyi_core.sdk.steps.models import LanguagePolicy

house = LanguagePolicy(punctuation="Use corner brackets for direct speech.")
editor = polish_step(config, policy=house)
prepared = editor.prepare(revised, only="1:0")
assert "Use corner brackets" in prepared.messages[0]["content"]
```

可覆盖 `source_guidance`（源语）、`target_guidance`（目标语）、`pair_guidance`（语言对，例如称谓）
和 `punctuation`（标点）。也可以传一个接收 `PolicyContext`、返回 `LanguagePolicy` 的函数，
按 `context.source` 和 `context.target` 选择规则。这个函数只在构造步骤时执行一次。
这种覆盖不安装全局设置。如需任务级规则、语言包内的变体或独立的导出策略，
见 [SDK 语言包](sdk/models.md)。

```python
def by_direction(direction):
    if (direction.source, direction.target) == ("en", "zh"):
        return LanguagePolicy(target_guidance="Use concise shipboard notices.")
    return LanguagePolicy()

editor = polish_step(config, policy=by_direction)
```

### 完整替换提示词

给初译或润色传入 `prompt=`，即可自行生成发给模型的文本消息。下面的润色器不依赖官方文案，
也不需要先前的初译对话：

```python
import json
from wenyi_core.sdk.steps.models import PromptInput

def editorial_prompt(request: PromptInput) -> list[dict[str, str]]:
    pairs = [{"source": p.source, "draft": p.target} for p in request.passages]
    return [
        {"role": "system", "content": (
            f"Edit the drafts in {request.target_lang}. Keep names unchanged. "
            'Return JSON: {"polished": [...]} with one string per pair, in order.'
        )},
        {"role": "user", "content": json.dumps(pairs, ensure_ascii=False)},
    ]

editor = polish_step(config, prompt=editorial_prompt)
prepared = editor.prepare(revised, only="1:0")
print(prepared.messages)  # 可能含私人原稿，仅在本地查看。
# result = prepared.run()  # 发送这份请求，返回更新后的完整批次。
```

- `PromptInput.passages` 只含实际送给模型的段落，并保持输入顺序。构造函数可读取段落 ID、
  语言、`style`、前文 `context`、后文参考 `next_source`、术语快照和解析后的 `policy`。
  要在自定义提示词中使用已生效的语言规则，可以读取 `request.language_guidance` 和 `request.punctuation`。
  SDK **不会把这些内容再追加**到你返回的消息里。若只想微调官方文案，可以在函数里显式调用
  `request.default_messages()`，以它的返回值为起点。
- 返回非空的 `{role, content}` 文本消息序列；角色可用 `system`、`user` 或 `assistant`。
  返回协议不随提示词改变：初译要求 `{"translations": [...]}`，润色要求 `{"polished": [...]}`，
  都应按模型输入顺序每段返回一个非空白字符串。替换提示词后，不会暗中添加官方工具追问，
  返回不合规时也不会换回官方文案再试。
- `prepared.messages` 是**首个请求**的副本；没有模型工作时为 `[]`。`prepared.run()` 发送已查看的消息，
  不会再次调用提示词构造函数。运行两次可能计费两次。使用官方初译提示词时，后续请求（例如数量不符时的恢复）
  可能取决于模型回复，不能提前预览；提供商传输层重试仍按原配置运行。
