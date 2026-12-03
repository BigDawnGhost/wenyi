# Wenyi CLI

Local command-line application for multilingual long-form translation, powered
by `wenyi-core`. It supports terminology management, contextual translation,
polishing, whole-book review, resumable workflows, and multiple document formats.

Install it with [uv](https://docs.astral.sh/uv/) and Python 3.10+:

```bash
uv tool install wenyi-cli
wenyi --version
wenyi --help
```

The executable is `wenyi`. In a project that depends on `wenyi-cli`, the module entry point is
`uv run python -m wenyi_cli`.
The translation engine is installed automatically. API keys are read from
environment variables; do not put credentials in configuration files.

PDF layout preservation additionally requires an independently installed
`wenyi-babeldoc-bridge` HTTP service. This package does not install BabelDOC,
the Web API, or the Desktop application.

- [CLI guide](https://github.com/BigDawnGhost/wenyi/blob/main/docs/guide/cli.md)
- [Configuration](https://github.com/BigDawnGhost/wenyi/blob/main/docs/reference/configuration.md)
- [Wenyi source (GPL-3.0-only)](https://github.com/BigDawnGhost/wenyi)
- [简体中文](https://github.com/BigDawnGhost/wenyi/blob/main/docs/zh/guide/cli.md)
