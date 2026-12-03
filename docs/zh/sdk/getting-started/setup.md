# 安装与准备

先安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)。它负责为你的程序建立环境，
电脑上没有 Python 时也会自动下载。然后新建一个文件夹存放程序，并添加这个包：

```bash
uv init --bare my-translator
cd my-translator
uv add wenyi-core
```

以后每个程序都用 `uv run` 启动。它自己会用对 Python 和各个包，不需要激活环境。

如果运行程序时提示 `module 'wenyi_core' has no attribute 'Engine'`，说明装到的
发行版还不包含这套 SDK。请改用当前源码，这需要 Git 和 [Rust](https://rustup.rs)：

```bash
uv add "git+https://github.com/BigDawnGhost/wenyi.git#subdirectory=packages/core"
```

<a id="dry-run"></a>

## 没有密钥也能先试试

第一个程序不花钱。它用的是假模型，也就是一个函数：把真模型会看到的内容打印出来，
然后永远给出同一个回答。存成 `dry_run.py`：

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
最后一行就是译文：`(a translation)`。

后面的任何程序都可以换上这个引擎，看看它会发送什么。
用同样的办法还能接入[自己的提供商](../manual/models.md#own-provider)。

## 选择真正的模型

真正翻译需要 API 密钥。这里的程序使用 DeepSeek：

```bash
export DEEPSEEK_API_KEY="YOUR_DEEPSEEK_API_KEY"
```

PowerShell 写作 `$env:DEEPSEEK_API_KEY = "YOUR_DEEPSEEK_API_KEY"`。
要翻译的文本会发送给模型提供商，请求会产生费用。

想换提供商，就改 `wy.Engine("deepseek", "en", "zh")` 里的名称。例如 `"gemini"` 读取
`GEMINI_API_KEY`，`"ollama/qwen3:14b"` 使用自己电脑上的模型。后面两个值是语言：从英文译到中文。
详见[选择模型](../manual/models.md)。

下一步：[第一个翻译器](first-translator.md)。
