# 模型

用法见[选择模型](../manual/models.md)。

## Model

```python
wy.Model(
    name,
    call=None,
    api_key=None,
    base_url=None,
    timeout=None,
    max_retries=None,
    max_concurrency=None,
    stream=None,
    thinking=None,
    options=[],
    fallback=None,
)
```

| 参数 | 含义 |
|---|---|
| `name` | 提供商，例如 `"deepseek"`；或提供商加模型，例如 `"ollama/qwen3:14b"`。见[提供商列表](../../reference/configuration.md#提供商选项)。 |
| `call` | 自己的提供商：函数 `call(messages, model)`，返回文字或 [`Reply`](#reply)。使用并发时，它会在多个线程里运行。 |
| `api_key` | 密钥。不传时读取该提供商的环境变量。 |
| `base_url` | 使用别的地址，例如本地服务器 |
| `timeout` | 等待回答的秒数，默认 600 |
| `max_retries` | 临时故障的重试次数，默认 4 |
| `max_concurrency` | 同时进行的请求数上限 |
| `stream` | 设为 `True` 时逐段接收回答。网关会中断耗时较长的请求（例如返回 HTTP 524）时使用。`gemini` 不支持。 |
| `thinking` | `"off"`，或 `"low"`、`"high"` 等强度。有哪些取决于提供商。 |
| `options` | 随每次请求一起发送，例如 `{"temperature": 0.3}` |
| `fallback` | 另一个名称或 `Model`，本模型一直失败时由它接手 |

使用 `call` 时，`api_key`、`base_url`、`timeout`、`stream`、`thinking` 和 `options` 不起作用，传入会报错：
这些都由你的函数自己处理。

## Reply

```python
wy.Reply(text, input_tokens=0, output_tokens=0)
```

自己的提供商可以返回它来代替文字，这样就能统计 token。
