# 错误

本页有专门名称的错误都以 `wy.WenyiError` 为基类。每种错误都有一个 `code`，说明文字改变时它也不变。

下列错误表示“请重试，或者改变做法”：

| 错误 | 何时出现 |
|---|---|
| `wy.ProviderRequestError` | 请求失败且重试无效，见[请求失败](#failed-requests)。 |
| `wy.TranslationError` | 模型多次没有给出可用译文，或译文里总有损坏的字符。本批没有保存任何内容，可以重试、缩小批次或换一个模型。 |
| `wy.ReviewOutputError` | 审校回答不完整。请减少一次审校的单元数。 |
| `wy.PrecisionError` | `precise` 翻译的某份初稿或综合结果始终不可用。 |
| `wy.TitleOutputError` | 翻译标题的步骤收到的标题数量不对。 |
| `wenyi_core.llm.json_parser.JsonParseError` | `ask_json` 或 `describe_style` 收到的回答不是 JSON。 |
| `wenyi_core.formats.pdf_bridge.BabeldocBridgeError` | 连不上 [bridge](../manual/pdf.md#出问题时)，或者它无法读取或写出 PDF。 |
| `wenyi_core.errors.MissingKeyError` | 没有设置存放 API 密钥的环境变量。 |
| `wenyi_core.errors.UnsupportedLanguageError` | 语言无法识别，或者原文与译文是同一种语言。 |
| `wenyi_core.errors.ProjectFileError` | 项目文件已损坏、不是文译项目，或者属于别的语言。文件保持原样。 |
| `wenyi_core.errors.SchemaTooNew` | 项目文件由更新版本的文译创建。 |
| `open` 或 `save` 抛出的 `TypeError` | `meta`、区间和占位符的数据，或 `data` 里的值不是普通 JSON。 |
| `ValueError` | 参数不可用，例如未知的模型或工作名称，重复的 `id`，或结果数量不对。 |

`MissingKeyError` 同时也是 `RuntimeError`，`UnsupportedLanguageError` 和 `ProjectFileError`
同时也是 `ValueError`。

<a id="failed-requests"></a>

## 请求失败

请求失败时抛出 `wy.ProviderRequestError`，不论发给哪个提供商，也不论密钥从哪里来：

| 属性 | 含义 |
|---|---|
| `status_code` | HTTP 状态码，没有则为 `None`。401（密钥被拒绝）和 402（余额不足）时，别的请求也不会成功。 |
| `reason` | 值得重试的原因，例如 `"http_429"`、`"timeout"` 或 `"connection"`，否则为 `None` |
| `__cause__` | 提供商自己的错误。只要有模型传入了 `api_key` 就没有它，因为其中可能带有密钥。 |

[自己的提供商](../manual/models.md#own-provider)里发生的请求失败也这样报告；
只要没有模型传入 `api_key`，消息末尾就带有你抛出的错误说明。
函数本身写错了，例如 `KeyError`，则原样抛出。

<a id="unusable-replies"></a>

## 回答不可用时

请求失败一定会报错，不论是哪个方法发出的。回答不可用则不一定：如果方法改进的是本来就能用的内容，
就保留原样，并通过 Python 的 `logging` 记录警告。此时保存结果会把这一批标为已完成，
所以请留意警告，必要时使用 `redo`：

| 方法 | 回答不可用时 |
|---|---|
| `translate`、`review` | 报错。译文里有损坏的字符时，会先重新请求。 |
| `describe_style`、`ask_json` | 不是 JSON 时报错 |
| `align` | 该项目留在 `unresolved` |
| `polish` | 保留原来的译文 |
| `revise` | 保留该单元原来的译文 |
| `verify` | 保留该问题，`verified=False` |
| `extract_terms` | 返回空列表 |
| `summarize` | 返回空文字 |

`BookWorkflow` 与各个应用一样，把润色、术语、对齐和概要看作可有可无，
这些步骤即使请求失败，也只记录警告。
