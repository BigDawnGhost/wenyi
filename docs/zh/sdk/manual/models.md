# 选择模型

`wy.Engine` 的第一个参数是模型。它可以是一个名称、带设置的名称，或者你自己的提供商，
三种写法在任何地方都通用。

## 名称

```python
engine = wy.Engine("deepseek", "en", "zh")
engine = wy.Engine("gemini/gemini-2.5-pro", "en", "zh")
engine = wy.Engine("ollama/qwen3:14b", "en", "zh")
```

单独写 `"deepseek"` 或 `"gemini"`，会使用文译选好的模型。其他提供商要写成“提供商/模型名”，
模型名以提供商自己的叫法为准。有哪些提供商、各自从哪个环境变量读取密钥，
见[配置参考](../../reference/configuration.md#提供商选项)。

## 设置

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

如果密钥来自别处，例如密钥库或设置页面，就用 `api_key` 传入，不要把密钥直接写在程序里。
不传 `api_key` 时读取环境变量。引擎从不保存密钥。

`thinking="off"` 回答更快、更便宜，`thinking="high"` 花的时间更长。所有提供商共用
`off`、`minimal`、`low`、`medium`、`high`、`xhigh`、`max` 这些等级，再由各提供商映射到
自己的请求字段。如果提供商或模型不认识这个值，错误信息会列出它认识的。

`options` 随每次请求一起发送，含义由提供商决定。

## 每项工作用不同的模型

翻译值得用好模型，从文本里找人名则容易得多。键就是引擎的方法名：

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

没有列出的工作都使用第一个模型。

## 模型出错时

遇到临时故障，例如断线或请求太多，引擎会重试，`max_retries` 是重试次数。
`fallback` 指定另一个模型，重试也没用时由它接手：

```python
engine = wy.Engine(wy.Model("deepseek", fallback="gemini"), "en", "zh")
```

用 `verify` 核实问题是一段多轮对话，别的模型无法接着谈，所以这一步不使用备用模型。

<a id="own-provider"></a>

## 自己的提供商

写一个函数，发送消息并返回回答，再作为 `call` 传入：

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

`messages` 是字典列表，每项包含 `role` 和 `content`。`model` 是名称里斜杠后面的部分。
返回回答的文字；如果知道 token 数，就返回 `wy.Reply`。

你的函数与内置提供商待遇相同：临时故障会重试，`max_concurrency` 的上限有效，备用模型会接手，
token 也会统计。所以不要捕获 HTTP 库的错误。如果是别的临时故障，请抛出 `ConnectionError`。

## 沿用应用的设置

如果你在使用 CLI 或 Web，它们的配置文件已经写明了哪项工作用哪个模型，可以直接拿来用：

```python
engine = wy.Engine.from_config("config.yaml")
```

语言也取自这个文件，除非另外传入 `source` 或 `target`。

## 花了多少

```python
print(engine.usage())
```

这会显示引擎创建以来的请求数和 token 数：总量、每个模型的，以及每项工作的。
