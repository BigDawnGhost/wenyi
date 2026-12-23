# CLI 参考

本页用于查询命令、模型检查、日志、机器可读输出和退出码。
安装和翻译书籍请从 [CLI 指南](../guide/cli.md)开始。

<a id="command-reference"></a>

## 命令表

所有书籍命令接收原始源文件路径，不是导出的译本。
根选项放在命令前，命令选项放在命令后。
通过 `wenyi --help`、`wenyi COMMAND --help` 或
`wenyi models COMMAND --help` 查看已安装版本的语法。

| 命令 | 参数／选项 | 用途 |
|---|---|---|
| `info` | `--json` | CLI、Core 版本及对应的 Python 解释器路径（独立打包版为 `null`）。 |
| `skill install` | `--into DIR` | 离线安装或更新 `wenyi-editor`。有文件被本地改过时不覆盖，也不写入任何文件。 |
| `parse` | `INPUT [--json]` | 缓存原文解析，JSON 含源文件摘要、分章方式，以及带段落数和字符数的章节清单。 |
| `prepare` | `INPUT` | 仅准备，可能调用模型。 |
| `translate` | `INPUT`、[翻译参数](../guide/cli.md#translation-options) | 全流程或单章翻译，重复执行续跑。 |
| `review` | `INPUT`、`--autofix/--no-autofix` | 全书审校，可覆盖发布设置。 |
| `assemble` | `INPUT`、[导出参数](../guide/cli.md#export) | 导出保存的译文，不调用模型。 |
| `status` | `INPUT [--json]` | 章节进度与术语统计。JSON 还提供最近一次可用的审校摘要。 |
| `inspect-run` | `INPUT [--json] [--verbose]` | 已保存的失败、重试、耗时和用量。仅 `--verbose` 附带错误堆栈。 |
| `glossary list` | `INPUT` | 已有术语与状态。 |
| `glossary conflicts` | `INPUT` | 未解决术语冲突。 |
| `glossary resolve` | `INPUT SOURCE TARGET` | 裁定已有词条。 |
| `languages` | 无选项 | 无需凭据，列出内置语言代码。 |
| `models` | [下方子命令](#model-commands) | 路由、检查、真实探测和用量账本转换。 |
| `language-policy` | 开发诊断 | 见[语言策略诊断](../development/pipeline.md#language-policies)，不是翻译设置。 |

根选项为 `--config/-c PATH`（默认 `config.yaml`）、
`--prompt-genre literary|academic`（默认 `literary`）、
`--version` 和 `--help`。
已移除的 `report` 命令不可用，请使用 `status`、`inspect-run`、术语命令和审校结果。

加上 `--json` 后，`parse`、`status` 和 `inspect-run` 失败时向标准输出打印 `{"error": "..."}`，
退出码非零，给人看的提示写到标准错误。参数错误或配置文件不存在时命令尚未开始，标准输出为空。

官方流程用 CLI，定制校改见 [SDK 内容编辑](../sdk/manual/editing.md)。
`wenyi info --json` 可查出当前安装对应的解释器。独立打包的可执行文件不是 Python 解释器，
这种情况请另行安装版本匹配的 `wenyi-core`。

<a id="model-commands"></a>

## 模型命令

| 命令 | 选项 | 网络行为 |
|---|---|---|
| `models list` | `--json` | 查看实际路由，无需凭据、不发送请求。 |
| `models explain` | 必填 `--operation ID` | 输出一个路由的 JSON 说明，无需凭据、不发送请求。 |
| `models check` | `--for prepare\|translate\|review`（默认 `translate`） | 本地检查可达凭据，不发送请求。 |
| `models ping` | `--for prepare\|translate\|review`、`--timeout SECONDS`（默认 `30`，最小 `0.1`）、`--json` | 对每个可达模型配置发送真实请求，包括备用模型。 |
| `models migrate-usage` | `RUN_DIR` | 离线转换所选 CLI 用量账本。 |

`list --json`、`explain` 和 `ping --json` 向标准输出打印结构化 JSON。
其他表格／进度面向人阅读，不是稳定解析接口。
`check` 和 `ping` 根据 YAML 的流程开关检查；`translate` 则先应用自己的阶段覆盖再校验凭据。

`ping` 需显式调用，会消耗 token，但不计入书籍账本。它不重试，使用短请求，
通常输出预算为 16 token 或提供商最低要求（如 thinking 模式的 4096）。
空或截断回复也算可连通，但不代表任务质量。任一配置失败则退出码为 1，
失败按类别报告，不回显原始提供商响应。

<a id="diagnostic-logs"></a>

## 诊断日志

每次执行命令都会在所选配置文件旁写入单独的日志：
`logs/wenyi-cli-<UTC 时间戳>-<进程号>-<唯一后缀>.log`。
例如，`--config /work/settings.yaml` 的日志位于 `/work/logs/`，与 `paths.state_dir` 无关。
命令失败时会显示日志的完整路径；无法创建日志时，命令会报错并停止。

设置 `WENYI_LOG_FORMAT=json` 可写入 JSON 格式的记录。每个日志达到 5 MiB 时轮转，
最多保留 `.1` 和 `.2` 两份备份。以前命令的日志不会自动删除。分享前请检查其中的私有文本和路径。

<a id="usage-ledgers"></a>

## 用量账本

```bash
wenyi models migrate-usage state/BOOK/targets/zh
```

用量账本属于运行数据，不随设置重建。非空的路由升级前账本需要此显式转换，
未知提供商／模型历史标为 `unknown`。Schema-2 缓存用量可读取，
在下次正常保存时持久化为当前格式，不会猜测缺失的历史缓存分类。

转换用量前先停止所选目标的工作流。命令处理该 CLI 目标及其审校账本，保留总量，
并在变更文件旁保存原始字节备份 `usage.before-routing-<timestamp>.json`。
先校验后写入，逐文件原子发布。中断后重复同一命令，已转换账本会跳过。
它不迁移源书或 Web/Desktop 工作区。

<a id="machine-output"></a>

## 机器进度与输出回执

```bash
wenyi translate book.epub \
  --progress-json /absolute/progress.json \
  --result-json /absolute/result.json
```

两项均可选，仅用于 `translate`。写入 protocol version 1 JSON，
通过目标目录中的原子替换发布，终端输出不变。
请使用专用路径，彼此及与源文件、配置、所有输出文件均不相同；
CLI 会拒绝与源文件、配置及显式 `--out` 路径冲突。

每次调用生成新的 `run_id`。文件包含 `protocol_version`、`run_id` 和 `updated_at`。

| 文件／状态 | 字段与含义 |
|---|---|
| 运行中进度 | `status: "running"`、`done`、可为空的 `total`、`label`；计数只描述当前阶段，不是全流程百分比。可选的 `payload` 对象携带当前进度经白名单筛选的结构化定位字段（如 `chapter`、`batch`、`batch_size`）；当前阶段没有定位信息时省略该字段。 |
| 预检前结果 | `status: "running"`、空 `outputs`，替换旧回执。 |
| 成功结果 | `status: "success"`、`source_sha256`、绝对 `state_dir`；`outputs` 含绝对 `path`、字节 `size` 和 `sha256`。 |
| 失败结果 | `status: "failed"`、空 `outputs` 和通用 `error`；详情在终端／日志中。 |

`label` 是显示文案，不是阶段标识。已知的阶段键会转换成英文
（例如 `progress.stage.chapter:3` 会显示为 `Chapter 3`）；源文章节标题等其他标签原样保留。

单章翻译不导出，成功回执的输出清单为空。
在回执初始化前失败或无法写入回执时，可能没有本次新回执。
强杀的进程可能留下 `running`。

管理程序发布附件前必须检查**进程退出状态**、匹配当前 `run_id` 并校验文件哈希，
不能仅凭进度文件判断存活。这些文件不是任务队列、常驻服务或取消接口。
路径、报告与回执可能透露私有文档信息，分享前请检查。

<a id="exit-status"></a>

## 退出状态

- `0`：命令执行成功，不表示翻译质量已认证或审校没有发现问题。
- `1`：可预期的运行／配置错误、缺少状态或凭据、请求预算停止、模型连通性探测失败等。
- `2`：命令行用法／参数错误，包括不支持的输出格式值和超出范围的章节选择。

自动化应将所有非零退出或强制终止视为失败，不要假定每个错误都属于某个固定类别。
结合诊断与回执排查，解决原因后用原源文件和配置续跑。
