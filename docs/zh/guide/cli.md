# CLI 使用指南

CLI 用于翻译本地文件、续跑、检查术语、执行全书审校和导出译本。
本指南使用安装后的 `wenyi` 命令。图形界面操作分别见
[Desktop](desktop.md)、[Web](web.md) 和[工作台指南](workspace.md)。

- [CLI 参考](../reference/cli.md)：全部命令、自动化和退出码。
- [配置参考](../reference/configuration.md)：设置、默认值、提供商与模型路由。
- [翻译流程](pipeline.md)：译前准备、翻译、润色和审校的作用。
- [格式参考](../reference/formats.md)：输入支持、输出命名、排版和格式限制。
- [开发指南](../development/index.md)：从源码运行与参与开发。

<a id="installation"></a>

## 安装与配置

### 安装 CLI

使用 Python 3.10+ 和 [uv](https://docs.astral.sh/uv/) 安装已发布的
[wenyi-cli](https://pypi.org/project/wenyi-cli/)，无需获取源码：

```bash
uv tool install wenyi-cli
wenyi --version
```

如果找不到 `wenyi`，执行 `uv tool update-shell` 后重新打开终端。
后续使用 `uv tool upgrade wenyi-cli` 升级。也可以在已激活的虚拟环境中执行
`uv pip install wenyi-cli`；该环境还支持 `python -m wenyi_cli`。

独立 CLI 压缩包不需要 Python。选择匹配平台的发行文件，先用
`wenyi-cli-SHA256SUMS.txt` 核对，再解压。以下文件名中的 `1.2.3`
应替换为下载版本：

| 平台 | 压缩包 |
|---|---|
| Windows x64 | `wenyi-cli-1.2.3-windows-x64.zip` |
| Linux x64 / ARM64 | `wenyi-cli-1.2.3-linux-x64.zip` / `wenyi-cli-1.2.3-linux-arm64.zip` |
| macOS Apple Silicon / Intel | `wenyi-cli-1.2.3-macos-arm64.zip` / `wenyi-cli-1.2.3-macos-x64.zip` |

Windows 解压后使用 `.\wenyi.exe`。Linux/macOS 先执行一次 `chmod +x wenyi`，
再使用 `./wenyi`。macOS 版本使用 ad-hoc 签名，没有 Apple notarization；
确认校验和无误后，如被系统拦截，可在**系统设置 → 隐私与安全性**中批准运行。
`wenyi-desktop-*` 是独立的 [Desktop 安装包](desktop.md)。

### 创建并检查配置

在准备工作的目录运行：

```bash
wenyi models list
wenyi languages
```

默认位置的 `config.yaml` 缺失时，CLI 会创建带注释的配置文件，帮助和版本命令也会执行此检查。
显式指定的 `--config` 路径必须已存在：文件缺失时 CLI 会报配置错误并退出，不会自动创建。
`models list` 只预览实际模型路由，不发送请求。
翻译前检查提供商、语言、流程与输出设置。

使用根选项 `--config`（`-c`）指定其他文件，选项放在命令前：

```bash
wenyi --config my-config.yaml models list
wenyi -c my-config.yaml models check --for translate
```

`models check` 只在本地检查可达操作的凭据，不能证明远端账号或模型可用。
可选的真实连通性测试见[模型命令](../reference/cli.md#model-commands)。

<a id="api-keys"></a>

CLI 从环境变量或配置文件旁的 `.env` 文件读取 API Key，文件里每行写一个 `名称=Key`：

```ini
DEEPSEEK_API_KEY=YOUR_DEEPSEEK_API_KEY
```

已设置的环境变量优先。文件中只有已配置连接的 Key 和 `MINERU_API_KEY` 会被读取，不能改变其他设置。
文件须保存为 UTF-8，不要提交到版本库。不要将真实密钥写入 YAML、共享日志或对话。下方示例只使用占位符。

<a id="first-translation"></a>

## 首次翻译

默认配置使用 DeepSeek，目标语言为简体中文。Key 已写在 `.env` 里时，只运行第二行。Linux/macOS Shell：

```bash
export DEEPSEEK_API_KEY="YOUR_DEEPSEEK_API_KEY"
wenyi translate book.epub
```

Windows PowerShell：

```powershell
$env:DEEPSEEK_API_KEY = "YOUR_DEEPSEEK_API_KEY"
wenyi translate .\book.epub
```

使用解压版时，将命令替换为 `./wenyi` 或 `.\wenyi.exe`。
仅提交有权发送给所选提供商的文档。准备、翻译、润色和审校都可能产生付费模型请求；
PDF 导入还可能把文档发送给所选解析服务。

默认 EPUB 翻译会将译本写入源文件旁的 `output/`，通常为 `book.zh.epub`。
终端会显示实际路径、章节与术语数量、用量、耗时和审校结果。

> [!WARNING]
> 全书审校和自动修复默认开启，`translate` 译完全书后可能修改已保存的译文。
> 只想要建议时，在 YAML 中设置 `pipeline.review_autofix: false`；本次不做审校时，使用
> `--no-review`。详见[审校与自动修复](pipeline.md#review-and-autofix)。

### 选择语言

将以下片段合并到配置中，保留原有模型设置，即可直接中译英：

```yaml
language:
  source: zh
  target: en
```

```bash
wenyi --config config.yaml translate book.epub --bilingual
```

`source: auto` 会调用模型识别源语言；显式指定可跳过这次请求。
每次运行选择一个方向。后续状态、术语、审校和导出命令应使用同一目标语言配置。
[支持的语言代码](../reference/configuration.md#languages) 是实验性翻译支持，
不代表母语质量保证。CLI 帮助与诊断仍使用英语。

### 先解析或准备

```bash
wenyi parse book.epub
wenyi prepare book.epub
wenyi translate book.epub
```

- `parse` 列出**从零开始**的章节编号、标题和段落数，并在显示的状态目录缓存解析原文。
  不需要 LLM 凭据，不调用模型识别语言，也不初始化翻译状态。
  PDF 解析仍需要配置的 MinerU/BabelDOC 服务。
- `prepare` 解析原文、按需识别语言、分析风格，并在启用时生成章节摘要和全书概要。
  **它既不翻译正文，也不抽取或预填术语。** 此命令可能产生模型用量。
- `translate` 复用匹配的解析与准备结果，再处理待译内容。
  常规术语抽取从翻译过程中完成的原译文对开始。

已有 MinerU 结果 ZIP 时，运行 `wenyi mineru-epub result.zip source.epub` 即可离线生成原文 EPUB，
单文件版 CLI 也支持。也可传入解压后的 `*_content_list_v2.json` 和相邻的图片目录。
用 `--lang` 指定原文语言标签（默认 `en`）。

首次通过 MinerU 导入未缓存的 PDF，还需在环境变量或 `.env` 中设置 `MINERU_API_KEY`。
BabelDOC 配置、PDF 导出条件及其他格式要求见[格式参考](../reference/formats.md)。

<a id="translation-options"></a>

### 翻译参数

未传入的命令行选项沿用 YAML 设置。

| 选项 | 作用 |
|---|---|
| `--chapter N` | 翻译并保存一个从零开始编号的章节，跳过全书审校和导出。 |
| `--polish` / `--no-polish` | 覆盖待译任务的 `pipeline.polish`。 |
| `--translation-mode standard\|three_draft_synthesis` | 覆盖翻译方式；`three_draft_synthesis` 要求开启润色。 |
| `--review` / `--no-review` | 覆盖自动最终全书审校。 |
| `--format epub\|txt\|html\|markdown\|pdf\|docx` | 选择导出格式；PDF 仅适用于已保存的 BabelDOC 项目。 |
| `--out PATH` | 指定单语输出路径；双语命名从此派生。 |
| `--mono` / `--no-mono` | 覆盖单语输出开关。 |
| `--bilingual` / `--no-bilingual` | 覆盖双语输出开关。 |
| `--progress-json PATH` / `--result-json PATH` | 写入可选的[机器进度与回执](../reference/cli.md#machine-output)。 |

```bash
wenyi translate book.epub --chapter 3
wenyi translate book.epub --no-polish --no-review
wenyi translate book.epub --bilingual
wenyi translate book.epub --no-mono --bilingual
```

`--chapter 3` 指第四章。单章翻译不应与收尾选项混用：
`--out`、审校开关、单／双语开关和非 EPUB 的 `--format` 值都会被拒绝。
之后用 `assemble` 导出。默认格式、显式输出文件名和双语限制统一见
[格式参考](../reference/formats.md)。

<a id="precision-translation"></a>

### 三译合润

```bash
wenyi translate book.epub --translation-mode three_draft_synthesis --polish
```

独立翻译三稿，再对照原文综合成一稿。该模式必须开启润色，每批通常调用模型四次，而不是两次。
续跑时请保持相同的模式和设置；切换模式只影响未翻译的批次。
质量与费用的取舍见[三译合润](pipeline.md#three-draft-precision)。

<a id="prompt-genres"></a>

### 翻译风格

根选项 `--prompt-genre literary|academic` 选择本次 CLI 调用的翻译风格，放在子命令前。
默认 `literary`；`academic` 侧重论证、概念区分、限定条件和引文。
CLI、Web 与 Desktop 共用这两套提示词；这不是自动题材识别，也不是 Core YAML 设置。

```bash
wenyi --prompt-genre academic --config academic.yaml prepare book.docx
wenyi --prompt-genre academic --config academic.yaml translate book.docx
wenyi --prompt-genre academic --config academic.yaml review book.docx --no-autofix
```

每次执行 `prepare`、`translate` 和 `review`（包括续跑）都要传入相同的选项，它不会保存。
切换风格可能重做准备并影响待完成的工作，但不会重译已完成的文本。
对比两种风格时，请分别使用独立的 `paths.state_dir`。
使用旧选项 `--experimental-prompt-genre` 的脚本仍可运行。

<a id="terminology-context"></a>

### 增量术语备注

设置 `pipeline.glossary_note_workers: 4`，然后照常运行 `wenyi translate book.epub`。
每批译完后，文译会更新本批出现的术语备注，下一批等更新完成后再开始。

- 每条新事实都标有原文位置 `c章:s段:起点-终点`，编号从 0 开始，不含终点。
- 新证据可以纠正旧事实，其他事实继续有效。后续翻译只使用仍然有效且相关的事实。
- 没有原文依据的事实记为“未采纳”，不会中断翻译。续跑不会为同一批重试，但后文可以补充新证据。
- 备注更新不会修改译名、解决术语冲突或改写已保存的译文。

即使关闭备注更新，审校也会使用已有备注。如果术语本身与备注矛盾，审校会记录在审校目录的
`rounds/final/glossary_alerts.json` 中供人工检查，不会修改术语表。

增加并行数可以缩短等待，但不会减少计费调用。增加前，请比较 `glossary.note` 与 `translation.body` 的用量。

<a id="resume"></a>

## 续跑与检查状态

完成的批次保存在 `<paths.state_dir>/<书名>/targets/<目标语言>/`。
中断后，使用相同源文件和配置重复原命令：

```bash
wenyi translate book.epub
wenyi status book.epub
wenyi inspect-run book.epub
```

完成译文会跳过。更换模型或润色设置不会自动重做这些译文。
升级或改变提示词／语言策略可能在处理待完成工作前重建部分准备结果，
这会产生模型用量，但不替换已完成译文。

需要重新翻译或对比设置时，请使用新的 `paths.state_dir`，不要删除已保存的工作。
如果原文内容或语言与保存的状态不符，即使文件名相同，文译也会拒绝续跑。
CLI、Web 和 Desktop 不共享项目。

按 Ctrl+C 停止。已经发出的请求可能要等到超时才结束。
不要强行结束进程，否则可能丢失最后未保存的工作或用量数据。

- `status` 显示章节进度、术语统计和耗时。
- `inspect-run` 显示失败、重试、耗时和用量，不调用模型。
  加 `--verbose` 可查看最后一次 traceback，分享前请检查其中的私有文本。

token 总量包含以前的运行。缺少计数表示“未知”，不是零；总量也不等于账单金额。
耗时不包含两次运行之间的时间。

命令失败时，会显示[诊断日志](../reference/cli.md#diagnostic-logs)的路径。

如果同一本书、同一目标语言同时存在完整和缩短的目录名，文译会停止，不会自动选择。
请备份两个目录，再在状态根目录下只保留要继续使用的那个。

<a id="proofreading"></a>

## 术语检查与校对

```bash
wenyi glossary list book.epub
wenyi glossary conflicts book.epub
wenyi glossary resolve book.epub "source term" "chosen translation"
```

`resolve` 修改**已有**词条的权威译名并关闭冲突，不是术语导入或全书查找替换命令。
后续翻译和审校可以使用该选择；已完成段落仍需结合导出文本与审校结果检查。
没有独立的 `polish` 命令：润色发生在翻译过程中，后来打开开关不会润色已完成批次。

<a id="review"></a>

## 全书审校

先完成全部章节的翻译。只获取建议、不修改已保存的译文：

```bash
wenyi review book.epub --no-autofix
```

> [!WARNING]
> 不加此选项时，审校遵循 `pipeline.review_autofix`。它默认为 `true`，可能修改已保存的译文。
> 如果上次自动修复在写回时中断，即使使用 `--no-autofix`，审校也会先完成那次写回。

如果 YAML 关闭了自动修复，可以用 `--autofix` 开启。审校可能复用已完成的结果，或继续中断的运行，
规则见[审校与自动修复](pipeline.md#review-and-autofix)。

终端会显示结果目录：`state/<书名>/targets/<目标语言>/reviews/review-<时间戳>/`。
结果在 `result.json` 中；运行过自动修复时，`autofix/index.json` 列出修复判定和修改前后的文本。
请自行检查重要修改，再用 `assemble` 重新导出。

<a id="export"></a>

## 导出已有译文

```bash
wenyi assemble book.epub
wenyi assemble book.epub --format txt --out output/reading-copy.txt
wenyi assemble book.epub --bilingual
wenyi assemble book.epub --no-mono --bilingual
```

`assemble` 从完整或部分完成的保存状态导出，不调用模型。
接受 `--format`、`--out`、`--mono/--no-mono` 和
`--bilingual/--no-bilingual`，含义与 `translate` 相同。请保留匹配的原始文件。

另一个进程仍在翻译时，导出读取已保存工作的一致快照，之后完成的批次需要再次导出。
仅影响输出的设置通常只需重新导出，无需重译。
BabelDOC PDF 导出仍需请求外部 bridge。
默认格式、双语命名、样式保留、PDF 要求和不支持的组合见[格式参考](../reference/formats.md)。

<a id="automation"></a>
<a id="command-reference"></a>
<a id="model-commands"></a>
<a id="usage-ledgers"></a>
<a id="machine-output"></a>

## 自动化与命令速查

全部命令、模型检查、诊断日志、机器可读输出和退出码见 [CLI 参考](../reference/cli.md)。

编程 agent 可以借助单独的 [wenyi-skill](https://github.com/BigDawnGhost/wenyi-skill) 替你运行这些命令。
