# Choose models

The first argument of `wy.Engine` is the model. It can be a name, a name with settings, or a
provider of your own. All three work in the same places.

## A name

```python
engine = wy.Engine("deepseek", "en", "zh")
engine = wy.Engine("gemini/gemini-2.5-pro", "en", "zh")
engine = wy.Engine("ollama/qwen3:14b", "en", "zh")
```

`"deepseek"` and `"gemini"` alone use a model that Wenyi has chosen. For the others, write the
provider, a slash, and the provider's name for the model. The
[configuration reference](../../reference/configuration.md#provider-options) lists the providers and
the environment variable each one reads its key from.

## Settings

```python
model = wy.Model(
    "openai-compatible/my-model",
    base_url="http://localhost:1234/v1",
    api_key=my_key,
    timeout=60,
    max_concurrency=4,
    options={"temperature": 0.3},
)
engine = wy.Engine(model, "en", "zh")
```

Pass `api_key` if your program gets the key from somewhere else, such as a key store or a
settings page. Do not write a key into the program itself. Without `api_key`, the environment
variable is used. The engine never stores keys.

`thinking="off"` answers faster and costs less, `thinking="high"` takes longer. All
providers share the levels `off`, `minimal`, `low`, `medium`, `high`, `xhigh`, and
`max`, and each provider maps them to its own request fields. If a provider or model
does not know a value, the error message lists those it does.

`options` are sent along with every request. What they mean is up to the provider.

## A model for each task

Translation deserves a good model. Finding names in a text is easier. The keys are the names of the
engine's methods:

```python
engine = wy.Engine(
    "deepseek",
    "en",
    "zh",
    models={
        "extract_terms": "ollama/qwen3:14b",
        "review": wy.Model("gemini", thinking="high"),
    },
)
```

Everything that is not listed uses the first model.

## When a model fails

The engine repeats a request after a temporary failure, such as a lost connection or too many
requests. `max_retries` is how often. `fallback` names another model for the case that this does not
help:

```python
engine = wy.Engine(wy.Model("deepseek", fallback="gemini"), "en", "zh")
```

Checking an issue with `verify` is a conversation, which another model cannot finish. There, the
fallback is not used.

<a id="own-provider"></a>

## A provider of your own

Write a function that sends the messages and returns the answer, and pass it as `call`:

```python
# models.py
import os

import httpx
import wenyi_core as wy


def ask_company(messages, model):
    response = httpx.post(
        "https://llm.example.com/chat",
        headers={"Authorization": "Bearer " + os.environ["COMPANY_KEY"]},
        json={"model": model, "messages": messages},
        timeout=120,
    )
    response.raise_for_status()
    answer = response.json()
    return wy.Reply(
        answer["text"],
        input_tokens=answer["input_tokens"],
        output_tokens=answer["output_tokens"],
    )


company = wy.Model("company/large", call=ask_company, max_concurrency=4)
engine = wy.Engine(company, "en", "zh")
print(engine.translate(["The ferry leaves at nine."])[0])
print(engine.usage())
```

`messages` is a list of dictionaries with `role` and `content`. `model` is the part of the name
after the slash. Return the text, or a `wy.Reply` if you also know the number of tokens.

Your function is treated like every built-in provider. Temporary failures are repeated, the limit
of `max_concurrency` applies, the fallback takes over, and the tokens are counted. So do not catch
the errors of your HTTP library. For a temporary failure of another kind, raise `ConnectionError`.

## The settings of the applications

If you use the CLI or Web, its configuration file already says which model does what. Use it
unchanged:

```python
engine = wy.Engine.from_config("config.yaml")
```

The languages also come from the file, unless you pass `source` or `target`.

## What it costs

```python
print(engine.usage())
```

This shows the requests and tokens since the engine was created: in total, for each model and for
each task.
