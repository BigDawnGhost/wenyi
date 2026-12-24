<div align="center">

<h1>
  <img src="../images/wenyi-emblem.png" alt="" width="280">
  <br>
  <img src="../images/wenyi-wordmark-zh.svg" alt="文译" width="180" height="54">
</h1>

**将被语言阻隔的作品，带到读者的语言中。**

面向书籍与长篇文字的桌面翻译应用，在全书语境中完成翻译。

[**下载**](https://github.com/BigDawnGhost/wenyi/releases/latest) · [**使用文档**](https://bigdawnghost.github.io/wenyi/zh/) · [**快速开始**](#快速开始) · [**社区**](#社区)

[![License](https://img.shields.io/badge/license-GPLv3-D4B56A?style=flat-square&labelColor=00263D)](../../LICENSE)
[![Stars](https://img.shields.io/github/stars/BigDawnGhost/wenyi?style=flat-square&labelColor=00263D&color=D4B56A)](https://github.com/BigDawnGhost/wenyi/stargazers)
[![Discord](https://img.shields.io/badge/Discord-join-D4B56A?style=flat-square&labelColor=00263D&logo=discord&logoColor=white)](https://discord.gg/sM3AQcF5D2)

[English](../../README.md) | **简体中文**


<a href="https://hellogithub.com/repository/BigDawnGhost/wenyi" target="_blank"><img src="https://abroad.hellogithub.com/v1/widgets/recommend.svg?rid=648c0ab0997c42479027e360f604fa23&claim_uid=EkLpt1FHIqRrade&theme=small" alt="Featured｜HelloGitHub" /></a>

</div>

## 为什么选择文译

为长文本设计：长篇小说、社科专著、纪实文学……

<table>
<tr>
<td width="50%" valign="top">

**全书上下文**

章节摘要、全书概要和最近的译文，让每一段翻译都与全书保持联系。

</td>
<td width="50%" valign="top">

**术语一致**

边翻译边收集人名和术语。译法有冲突时由你裁决，结果用于后续翻译。

</td>
</tr>
<tr>
<td width="50%" valign="top">

**翻译与审校**

润色和取证式全书审校，配合带改动记录的段落编辑，完成校阅。

</td>
<td width="50%" valign="top">

**断点续跑**

已完成的工作随时保存，重新打开项目即可从中断处继续。

</td>
</tr>
</table>

### 工作流程

![工作流程：理解全书、逐章翻译、统一术语、全书审校、导出译本。](../images/workflow-zh.svg)

各阶段的说明和详细时序图见[翻译流程](guide/pipeline.md)。

## 快速开始

| | 适合 | 从这里开始 |
|---|---|---|
| **Desktop**（推荐） | 在自己的电脑上翻译和校阅 | [下载](https://github.com/BigDawnGhost/wenyi/releases/latest) · [指南](guide/desktop.md) |
| **CLI** | 终端操作和自动化 | [安装](#cli) · [指南](guide/cli.md) |
| **Agent** | 让 agent 替你翻译、检查和修改书籍 | [安装 Skill](https://github.com/BigDawnGhost/wenyi-skill) |
| **Web** | 自部署的浏览器工作台 | [部署指南](guide/web.md) |

### Desktop

1. 从 [GitHub Releases](https://github.com/BigDawnGhost/wenyi/releases/latest) 下载适合 Windows、macOS 或 Linux 的 `wenyi-desktop-*` 安装包。
2. 打开**设置 → 模型与接口**，选择提供商，按需填写 API 密钥并保存。
3. 创建项目，导入书籍，开始翻译。在应用内校阅后导出。

安装包自带运行所需的一切。项目保存在你的电脑上，文本会发送给你选择的模型服务。

### CLI

准备好 Python 3.10+ 和 [uv](https://docs.astral.sh/uv/)，安装 [wenyi-cli](https://pypi.org/project/wenyi-cli/) 并生成默认配置：

```bash
uv tool install wenyi-cli
wenyi models list
```

检查新生成的 `config.yaml`，再设置密钥并翻译。默认提供商是 DeepSeek：

```bash
export DEEPSEEK_API_KEY="YOUR_DEEPSEEK_API_KEY"
wenyi translate book.epub
```

Windows 命令和其他提供商见 [CLI 指南](guide/cli.md)。

同一套翻译引擎也可以在 Python 里直接使用，翻译自己的格式、编排自己的流程：[Python SDK](sdk/index.md)。

## 支持格式

| 输入 | 导出 | 效果 |
|---|---|---|
| **EPUB** | EPUB、DOCX、HTML、TXT、Markdown | 尽量保留原书样式、图片、目录和链接 |
| **PDF**（MinerU，默认） | EPUB、DOCX、HTML、TXT、Markdown | 转为可重排的文本，需要 MinerU API 密钥 |
| **PDF**（BabelDOC，可选） | PDF、EPUB、DOCX、HTML、TXT、Markdown | 尽量保留页面版式，需要文本层 |
| **DOCX** | DOCX、EPUB、HTML、TXT、Markdown | 尽量保留标题、列表、简单表格和常见样式 |
| **HTML、FB2、TXT、Markdown** | EPUB、DOCX、HTML、TXT、Markdown | 保留章节和段落，其他排版因格式而异 |

支持的格式还可以导出双语对照版。详细说明和限制见[格式参考](reference/formats.md)。

## 使用前须知

- **译文质量**取决于所选模型，重要内容请自行检查。
- **token 用量**会随润色和全书审校增加，审校可能进行多轮。
- **磁盘占用**随书籍长度增长。

## 社区

文译是一个个人兴趣项目，希望帮助更多书籍与长篇文字跨越语言。欢迎反馈问题、交流想法或提交 PR。

- **交流**：[Discord](https://discord.gg/sM3AQcF5D2) 或 QQ 群 1055065098
- **反馈问题、建议功能**：[GitHub Issues](https://github.com/BigDawnGhost/wenyi/issues)
- **讨论想法**：[GitHub Discussions](https://github.com/BigDawnGhost/wenyi/discussions)
- **参与开发**：[贡献指南](CONTRIBUTING.md)
- **国内镜像**：[AtomGit](https://atomgit.com/BigDawnGhost/wenyi)

<p align="center">
  <a href="https://www.readfrog.app/zh?utm_source=github&utm_medium=readme&utm_campaign=wenyi&utm_content=zh-CN" target="_blank"><img src="../images/read-frog-banner.png" alt="陪读蛙：在浏览器里沉浸式双语翻译网页、划词与 YouTube 字幕，免费安装，开始翻译。" /></a>
</p>

## 赞助商

<table>
  <tr>
    <td align="center" width="240">
      <a href="https://queryone.casa" target="_blank">
        <img src="../images/queryone-logo.svg" alt="QueryOne api" width="200" />
      </a>
    </td>
    <td>
      感谢 <a href="https://queryone.casa" target="_blank"><b>QueryOne api</b></a> 赞助本项目！主打<b>极致低价</b>的一站式 AI 平台：提供兼容 Anthropic / OpenAI / Gemini 官方协议的高性价比 <b>API 中转站</b>（非常适合文译长文全书翻译、Claude Code、Codex 及各类客户端），同时支持 Claude、ChatGPT、Gemini、Grok 等官方账号<b>直充代充</b>，并内置<b>无限画布</b>与多模态生图/视频创作体验。访问 <a href="https://queryone.casa" target="_blank">queryone.casa</a> 立即开始。
    </td>
  </tr>
</table>

## 星标历史

<div align="center">

<a href="https://star-history.dera.page/#BigDawnGhost/wenyi&type=date&legend=top-left">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://star-history.dera.page/svg?repos=BigDawnGhost/wenyi&type=date&theme=dark&legend=top-left" />
   <source media="(prefers-color-scheme: light)" srcset="https://star-history.dera.page/svg?repos=BigDawnGhost/wenyi&type=date&legend=top-left" />
   <img alt="Star History Chart" src="https://star-history.dera.page/svg?repos=BigDawnGhost/wenyi&type=date&legend=top-left" />
 </picture>
</a>

</div>

## 许可证

文译自有代码采用 [GNU 通用公共许可证 v3.0](../../LICENSE)（`GPL-3.0-only`）。第三方组件保留各自的许可证，Core 原生扩展的声明见 [Rust 依赖许可与版权声明](../../packages/core/THIRD_PARTY_NOTICES.md)。

可选的 BabelDOC bridge 是独立的 AGPL 服务，在单独的进程中运行，通过 HTTP 调用。
