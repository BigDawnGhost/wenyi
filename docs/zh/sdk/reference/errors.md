# 错误

下列错误表示“请重试，或者改变做法”：

| 错误 | 何时出现 |
|---|---|
| `wy.TranslationError` | 模型多次没有给出可用译文。本批没有保存任何内容，可以重试、缩小批次或换一个模型。 |
| `wy.ReviewOutputError` | 审校回答不完整。请减少一次审校的单元数。 |
| `wy.PrecisionError` | `precise` 翻译的某份初稿或综合结果始终不可用。 |
| `wy.PrecisionOutputError` | `precise` 回复数量正确但无法对应到请求的片段；该批次会被拆成两半重试。 |
| `wy.TitleOutputError` | 翻译标题的步骤收到的标题数量不对。 |
| `wenyi_core.llm.json_parser.JsonParseError` | `ask_json` 或 `describe_style` 收到的回答不是 JSON。 |
| `wenyi_core.formats.pdf_bridge.BabeldocBridgeError` | 连不上 [bridge](../manual/pdf.md#出问题时)，或者它无法读取或写出 PDF。 |
| 提供商自己的错误 | 请求失败且重试无效，例如密钥被拒绝。 |
| `Engine` 抛出的 `RuntimeError` | 没有设置存放 API 密钥的环境变量。 |
| `wenyi_core.errors.SchemaTooNew` | 项目文件由更新版本的文译创建。 |
| `open` 或 `save` 抛出的 `TypeError` | `meta`、区间和占位符的数据，或 `data` 里的值不是普通 JSON。 |
| `ValueError` | 参数不可用，例如未知的模型、语言或工作名称，项目属于别的语言，重复的 `id`，或结果数量不对。 |

表中文译自己的错误都是 `wenyi_core.errors.WenyiError` 的子类。

<a id="unusable-replies"></a>

## 回答不可用时

请求失败一定会报错，不论是哪个方法发出的。回答不可用则不一定：如果方法改进的是本来就能用的内容，
就保留原样，并通过 Python 的 `logging` 记录警告。此时保存结果会把这一批标为已完成，
所以请留意警告，必要时使用 `redo`：

| 方法 | 回答不可用时 |
|---|---|
| `translate`、`review` | 报错 |
| `describe_style`、`ask_json` | 不是 JSON 时报错 |
| `align` | 该项目留在 `unresolved` |
| `polish` | 保留原来的译文 |
| `revise` | 保留该单元原来的译文 |
| `verify` | 保留该问题，`verified=False` |
| `extract_terms` | 返回空列表 |
| `summarize` | 返回空文字 |

`BookWorkflow` 与各个应用一样，把润色、术语、对齐和概要看作可有可无，
这些步骤即使请求失败，也只记录警告。
