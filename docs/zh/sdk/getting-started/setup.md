# 安装与准备

先安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，电脑上没有 Python 时它会自动下载。
然后新建一个文件夹，添加这个包：

```bash
uv init --bare my-translator
cd my-translator
uv add wenyi-core
```

以后每个程序都用 `uv run` 启动，不需要激活环境。

如果运行时提示 `module 'wenyi_core' has no attribute 'Engine'`，说明装到的发行版还不包含这套 SDK。
请改用当前源码，这需要 Git 和 [Rust](https://rustup.rs)：

```bash
uv add "git+https://github.com/BigDawnGhost/wenyi.git#subdirectory=packages/core"
```

<a id="dry-run"></a>

## 没有密钥也能先试试

第一个程序不花钱。它用一个函数冒充模型：打印真模型会看到的内容，然后永远给出同一个回答。
存成 `dry_run.py`：

```python
# dry_run.py
import wenyi_core as wy


def pretend(messages, model):
    for message in messages:
        print(f"--- {message['role']}")
        print(message["content"])
    return '{"translations": ["(a translation)"]}'


engine = wy.Engine(wy.Model("pretend", call=pretend), "en", "zh")
print(engine.translate(["The ferry leaves at nine."])[0])
```

```bash
uv run dry_run.py
```

你会看到两段很长的消息：第一段告诉模型怎么翻译，第二段里有你的句子。
最后一行是译文：`(a translation)`。

后面的程序也可以换上这个引擎，看看会发送什么。用同样的办法还能接入[自己的提供商](../manual/models.md#own-provider)。

## 选择真正的模型

真正翻译需要 API 密钥。这里的程序使用 DeepSeek：

```bash
export DEEPSEEK_API_KEY="YOUR_DEEPSEEK_API_KEY"
```

PowerShell 写作 `$env:DEEPSEEK_API_KEY = "YOUR_DEEPSEEK_API_KEY"`。
如果把密钥写在 `.env` 文件里，就用 `uv run --env-file .env` 启动程序。
要翻译的文本会发送给模型提供商，请求会产生费用。

`wy.Engine("deepseek", "en", "zh")` 的三个值是模型、原文语言和译文语言。想换提供商就改第一个：
`"gemini"` 读取 `GEMINI_API_KEY`，`"ollama/qwen3:14b"` 使用自己电脑上的模型。
详见[选择模型](../manual/models.md)。

下一步：[第一个翻译器](first-translator.md)。
