# Set up

Install [uv](https://docs.astral.sh/uv/getting-started/installation/). It downloads Python if you do
not have it. Then make a folder and add the package:

```bash
uv init --bare my-translator
cd my-translator
uv add wenyi-core
```

From now on, start every program with `uv run`. There is no environment to activate.

If a program stops with `module 'wenyi_core' has no attribute 'Engine'`, the installed release does
not contain the SDK yet. Use the current source code instead. This needs Git and
[Rust](https://rustup.rs):

```bash
uv add "git+https://github.com/BigDawnGhost/wenyi.git#subdirectory=packages/core"
```

<a id="dry-run"></a>

## Try it without a key

The first program costs nothing. A function pretends to be the model: it prints what a real model
would be shown and always gives the same answer. Save it as `dry_run.py`:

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

You see two long messages. The first tells the model how to translate, the second contains your
sentence. The last line is the translation: `(a translation)`.

Use this engine in any later program to see what it would send. In the same way you can connect a
[provider of your own](../manual/models.md#own-provider).

## Choose a real model

Real translations need an API key. The programs here use DeepSeek:

```bash
export DEEPSEEK_API_KEY="YOUR_DEEPSEEK_API_KEY"
```

In PowerShell: `$env:DEEPSEEK_API_KEY = "YOUR_DEEPSEEK_API_KEY"`. If you keep the key in a `.env` file
instead, start your programs with `uv run --env-file .env`. The text you translate is sent to
the model provider, and requests cost money.

The three values in `wy.Engine("deepseek", "en", "zh")` are the model, the language of the source and
the language of the translation. To use another provider, change the first: `"gemini"` reads
`GEMINI_API_KEY`, and `"ollama/qwen3:14b"` uses a model on your own computer. See
[choose models](../manual/models.md).

Next: [your first translator](first-translator.md).
