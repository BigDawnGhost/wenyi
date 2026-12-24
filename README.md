<div align="center">

<h1>
  <img src="docs/images/wenyi-emblem.png" alt="" width="280">
  <br>
  <img src="docs/images/wenyi-wordmark-en.svg" alt="Wenyi" width="180" height="54">
</h1>

**Bringing literature into your language.**

A desktop app for translating books and long-form writing, with the whole work in view.

[**Download**](https://github.com/BigDawnGhost/wenyi/releases/latest) · [**Documentation**](https://bigdawnghost.github.io/wenyi/) · [**Quick start**](#quick-start) · [**Community**](#community)

[![License](https://img.shields.io/badge/license-GPLv3-D4B56A?style=flat-square&labelColor=00263D)](LICENSE)
[![Stars](https://img.shields.io/github/stars/BigDawnGhost/wenyi?style=flat-square&labelColor=00263D&color=D4B56A)](https://github.com/BigDawnGhost/wenyi/stargazers)
[![Discord](https://img.shields.io/badge/Discord-join-D4B56A?style=flat-square&labelColor=00263D&logo=discord&logoColor=white)](https://discord.gg/sM3AQcF5D2)

**English** | [简体中文](docs/zh/README.md)


<a href="https://hellogithub.com/repository/BigDawnGhost/wenyi" target="_blank"><img src="https://abroad.hellogithub.com/v1/widgets/recommend.svg?rid=648c0ab0997c42479027e360f604fa23&claim_uid=EkLpt1FHIqRrade&theme=small" alt="Featured｜HelloGitHub" /></a>

</div>

## Why Wenyi

Made for long-form texts: novels, social-science monographs, narrative nonfiction, and more.

<table>
<tr>
<td width="50%" valign="top">

**Whole-book context**

Chapter summaries, a book synopsis, and recent translation keep each passage connected to the rest of the work.

</td>
<td width="50%" valign="top">

**Consistent terminology**

Names and terms are collected as the book is translated. Conflicts are shown for you to resolve, and your choices guide later passages.

</td>
</tr>
<tr>
<td width="50%" valign="top">

**Translation and review**

Polishing and evidence-based whole-book review work alongside paragraph editing with revision history.

</td>
<td width="50%" valign="top">

**Resumable progress**

Completed work is saved as you go. Reopen a project and continue where it stopped.

</td>
</tr>
</table>

### How it works

![Workflow: understand the book, translate chapters in order, unify terms, review the whole book, then export.](docs/images/workflow-en.svg)

For each stage and a detailed diagram, see the [translation workflow](docs/guide/pipeline.md).

## Quick start

| | Best for | Get started |
|---|---|---|
| **Desktop** (recommended) | Translating and proofreading on your own computer | [Download](https://github.com/BigDawnGhost/wenyi/releases/latest) · [Guide](docs/guide/desktop.md) |
| **CLI** | Terminal use and automation | [Install](#cli) · [Guide](docs/guide/cli.md) |
| **Agent** | Having an agent translate, check, and correct books for you | [Install the skill](https://github.com/BigDawnGhost/wenyi-skill) |
| **Web** | A self-hosted browser workspace | [Deployment guide](docs/guide/web.md) |

### Desktop

1. Download the `wenyi-desktop-*` package for Windows, macOS, or Linux from [GitHub Releases](https://github.com/BigDawnGhost/wenyi/releases/latest).
2. Open **Settings → Models & connections**, choose a provider, enter your API key if required, and save.
3. Create a project, import a book, and start translating. Proofread it in the app, then export.

The installer includes everything needed to run Wenyi. Projects stay on your computer; text is sent to the model service you choose.

### CLI

With Python 3.10+ and [uv](https://docs.astral.sh/uv/), install [wenyi-cli](https://pypi.org/project/wenyi-cli/) and create the default configuration:

```bash
uv tool install wenyi-cli
wenyi models list
```

Review the new `config.yaml`, then set your key and translate. DeepSeek is the default provider:

```bash
export DEEPSEEK_API_KEY="YOUR_DEEPSEEK_API_KEY"
wenyi translate book.epub
```

See the [CLI guide](docs/guide/cli.md) for Windows commands and other providers.

The same translation engine can be used from Python, for your own formats and workflows: [Python SDK](docs/sdk/index.md).

## Supported formats

| Input | Export | What to expect |
|---|---|---|
| **EPUB** | EPUB, DOCX, HTML, TXT, Markdown | Keeps the original styles, images, contents, and links where possible |
| **PDF** (MinerU, default) | EPUB, DOCX, HTML, TXT, Markdown | Converts pages to reflowable text; requires a MinerU API key |
| **PDF** (BabelDOC, optional) | PDF, EPUB, DOCX, HTML, TXT, Markdown | Preserves page layout where possible; requires a text layer |
| **DOCX** | DOCX, EPUB, HTML, TXT, Markdown | Keeps headings, lists, simple tables, and common styles where possible |
| **HTML, FB2, TXT, Markdown** | EPUB, DOCX, HTML, TXT, Markdown | Keeps chapters and paragraphs; other formatting varies |

Bilingual editions are available for supported formats. See the [format reference](docs/reference/formats.md) for details and limitations.

## Before you start

- **Quality** depends on the model you choose. Check important passages yourself.
- **Token use** grows with polishing and whole-book review, which can take several passes.
- **Disk space** grows with book length.

## Community

Wenyi is a personal project created to help bring books and long-form writing across languages. Bug reports, ideas, and pull requests are welcome.

- **Chat:** [Discord](https://discord.gg/sM3AQcF5D2) or QQ group 1055065098
- **Report a bug or request a feature:** [GitHub Issues](https://github.com/BigDawnGhost/wenyi/issues)
- **Share ideas and questions:** [GitHub Discussions](https://github.com/BigDawnGhost/wenyi/discussions)
- **Contribute:** [Contributing guide](CONTRIBUTING.md)
- **Mirror in China:** [AtomGit](https://atomgit.com/BigDawnGhost/wenyi)

<p align="center">
  <a href="https://www.readfrog.app/zh?utm_source=github&utm_medium=readme&utm_campaign=wenyi&utm_content=en" target="_blank"><img src="docs/images/read-frog-banner.png" alt="陪读蛙：在浏览器里沉浸式双语翻译网页、划词与 YouTube 字幕，免费安装，开始翻译。" /></a>
</p>

## Sponsors

<table>
  <tr>
    <td align="center" width="240">
      <a href="https://queryone.casa" target="_blank">
        <img src="docs/images/queryone-logo.svg" alt="QueryOne api" width="200" />
      </a>
    </td>
    <td>
      Thanks to <a href="https://queryone.casa" target="_blank"><b>QueryOne api</b></a> for sponsoring this project! Built for <b>ultra-low pricing</b>, QueryOne provides an official-protocol AI API relay (Claude / OpenAI / Gemini) ideal for token-heavy book translation in Wenyi, Claude Code, Codex, and custom SDKs — alongside <b>direct account top-ups</b> (Claude, ChatGPT, Gemini, Grok) and an integrated <b>Infinite Canvas</b> for multimodal image &amp; video creation. Get started at <a href="https://queryone.casa" target="_blank">queryone.casa</a>.
    </td>
  </tr>
</table>

## Star history

<div align="center">

<a href="https://star-history.dera.page/#BigDawnGhost/wenyi&type=date&legend=top-left">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://star-history.dera.page/svg?repos=BigDawnGhost/wenyi&type=date&theme=dark&legend=top-left" />
   <source media="(prefers-color-scheme: light)" srcset="https://star-history.dera.page/svg?repos=BigDawnGhost/wenyi&type=date&legend=top-left" />
   <img alt="Star History Chart" src="https://star-history.dera.page/svg?repos=BigDawnGhost/wenyi&type=date&legend=top-left" />
 </picture>
</a>

</div>

## License

Wenyi's own code is licensed under the [GNU General Public License v3.0](LICENSE) (`GPL-3.0-only`). Third-party components keep their own licenses; see the [notices for Rust dependencies](packages/core/THIRD_PARTY_NOTICES.md) in the Core native extension.

The optional BabelDOC bridge is a separate AGPL-licensed service that runs in its own process and is accessed over HTTP.
