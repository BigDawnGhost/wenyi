# Models

[Choose models](../manual/models.md) explains how to use these.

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
    thinking=None,
    options=[],
    fallback=None,
)
```

| Argument | Meaning |
|---|---|
| `name` | A provider, such as `"deepseek"`, or a provider and a model, such as `"ollama/qwen3:14b"`. See the [list of providers](../../reference/configuration.md#provider-options). |
| `call` | Your own provider: a function `call(messages, model)` that returns text or a [`Reply`](#reply). It runs in several threads if you use concurrency. |
| `api_key` | The key. Without it, the provider's environment variable is used. |
| `base_url` | Another address, for example of a local server |
| `timeout` | Seconds to wait for a reply; 600 by default |
| `max_retries` | How often a temporary failure is repeated; 4 by default |
| `max_concurrency` | The largest number of simultaneous requests |
| `thinking` | `"off"`, `"minimal"`, `"low"`, `"medium"`, `"high"`, `"xhigh"`, or `"max"`; the provider maps it to its own reasoning field. |
| `options` | Sent along with every request, such as `{"temperature": 0.3}` |
| `fallback` | Another name or `Model`, for the case that this one keeps failing |

With `call`, the arguments `api_key`, `base_url`, `timeout`, `thinking` and `options` have no
effect and are refused: these things happen inside your function.

## Reply

```python
wy.Reply(text, input_tokens=0, output_tokens=0)
```

What your own provider may return instead of text, so that tokens are counted.
