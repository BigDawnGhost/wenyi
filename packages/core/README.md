# Wenyi Core

Shared translation engine for multilingual long-form documents. It provides
document ingestion, terminology management, contextual translation, polishing,
whole-book review, resumable state, and export services.

The [Python SDK guide](https://github.com/BigDawnGhost/wenyi/blob/main/docs/guide/python-sdk.md)
has examples for document readers and backfill, independent model tasks, language
packs, custom prompts, evidence review, and resumable book workflows. Standalone
steps need neither the CLI nor a project store.

For the local command-line application, install **`wenyi-cli`** instead; it
installs this package automatically. Core does not install the Web API or Desktop
application.

PDF layout preservation uses an optional, independently installed
`wenyi-babeldoc-bridge` service over HTTP. BabelDOC is not a dependency of this
package.

- [Wenyi source (GPL-3.0-only)](https://github.com/BigDawnGhost/wenyi)
- [Core's third-party native notices](https://github.com/BigDawnGhost/wenyi/blob/main/packages/core/THIRD_PARTY_NOTICES.md)
- [Architecture](https://github.com/BigDawnGhost/wenyi/blob/main/docs/development/architecture.md)
- [CLI guide](https://github.com/BigDawnGhost/wenyi/blob/main/docs/guide/cli.md)
- [简体中文](https://github.com/BigDawnGhost/wenyi/blob/main/docs/zh/README.md)
