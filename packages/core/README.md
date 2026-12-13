# Wenyi Core

Shared translation engine for multilingual long-form documents. It provides
document ingestion, terminology management, contextual translation, polishing,
whole-book review, resumable state, and export services.

For the local command-line application, install **`wenyi-cli`** instead; it
installs this package automatically. Core does not install the Web API or Desktop
application.

## Use it from Python

```bash
uv add wenyi-core
```

```python
import wenyi_core as wy

engine = wy.Engine("deepseek", "en", "zh")
project = engine.open("book.wenyi", "book.epub")
for batch in project.pending("translate"):
    batch.save(engine.translate(batch))
project.write("book.zh.epub")
```

Set `DEEPSEEK_API_KEY` first and start the script with `uv run`. Run it again after an interruption and it continues
with the next unfinished batch. The loop is yours to change: add a glossary, polishing, review,
your own prompts, other models or a provider of your own, and units of any format you can read.
This API is experimental and may change between releases.

- [Getting started](https://github.com/BigDawnGhost/wenyi/blob/main/docs/sdk/getting-started/key-concepts.md):
  from a short film scene to a whole book
- [Manual and reference](https://github.com/BigDawnGhost/wenyi/blob/main/docs/sdk/index.md)

## More

PDF layout preservation uses an optional, independently installed
`wenyi-babeldoc-bridge` service over HTTP. BabelDOC is not a dependency of this
package. See [PDF files](https://github.com/BigDawnGhost/wenyi/blob/main/docs/sdk/manual/pdf.md).

- [Wenyi source (GPL-3.0-only)](https://github.com/BigDawnGhost/wenyi)
- [Core's third-party native notices](https://github.com/BigDawnGhost/wenyi/blob/main/packages/core/THIRD_PARTY_NOTICES.md)
- [Architecture](https://github.com/BigDawnGhost/wenyi/blob/main/docs/development/architecture.md)
- [CLI guide](https://github.com/BigDawnGhost/wenyi/blob/main/docs/guide/cli.md)
- [简体中文](https://github.com/BigDawnGhost/wenyi/blob/main/docs/zh/README.md)
