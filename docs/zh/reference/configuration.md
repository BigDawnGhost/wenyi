# 配置参考

本页按设置与默认值提供查询，不描述界面布局或内部协议。
具体操作见 [CLI](../guide/cli.md)、[Desktop](../guide/desktop.md)、
[Web](../guide/web.md) 和[工作台](../guide/workspace.md)指南。
质量／成本取舍见[翻译流程](../guide/pipeline.md)，
格式兼容与输出限制见[格式参考](formats.md)。

<a id="scope"></a>

## 配置来源与作用范围

CLI 读取当前工作目录的 `config.yaml`；使用 `wenyi --config PATH ...` 选择其他文件。
缺少文件时会创建带注释的默认配置，帮助／版本命令也会如此。
省略的设置使用内置默认值。已保存设置含有不兼容字段时会[先备份再重建](#saved-settings-reconstruction)；
新提交到 Web/Desktop 的 API/YAML 设置，以及直接调用 Core 的配置校验，仍拒绝未知字段。

| 配置节 | 控制内容 |
|---|---|
| `language` | 源语言与目标语言。 |
| `llm` | 提供商连接、模型配置、操作路由、配额和预算。 |
| `segment` | 源文分批与超长段落切分。 |
| `pipeline` | 准备、翻译、润色、审校和 PDF 后端。 |
| `output` | 单／双语版本、双语样式和说明页。 |
| `paths` | CLI 状态位置。 |

**平台边界**

- Web 从 `WENYI_CONFIG`（默认 `config.yaml`）初始化总设置；
  保存后的设置位于 PostgreSQL，不改写 CLI 文件。
- Desktop 从内置默认值初始化设置，保存到选定
  [数据根目录的目录库](../guide/desktop-data.md#数据位置与备份)，
  不读取 CLI 当前目录配置，也不导入 Web 项目。
- Web/Desktop 总设置管理连接、模型定义、预设与提供商配额。
  项目通过 `llm.routes` 及备用路由选用已注册模型，
  可以设置 `llm.budget`，但不能定义私有模型注册库。请先在总设置登记模型。
- 项目创建时复制默认值；之后修改全局默认值不会重置已有项目选择。
  模型库编辑影响新启动／恢复的任务；排队和运行中的任务保留其配置快照。
- Web/Desktop 的翻译方式与提示词题材在创建时确定；只要选择仍有效，其他设置或默认值变化不改变它们。
  项目保存的 `pipeline.prompt_genre` **不属于** Core/CLI YAML 或总设置字段；
  CLI 使用 [`--prompt-genre literary|academic`](../guide/cli.md#prompt-genres)
  选择本次调用的风格，默认 `literary`。
- 在设置界面修改已登记的连接名或模型名会更新项目选择，不改写历史用量和排队快照。
  被引用的注册项必须先调整引用才能删除。

CLI/Web 的密钥只从环境变量读取。Desktop 另支持手动凭据：
系统凭据库可用时自动使用，否则只保存在当前会话内存中。
真实密钥不能进入 YAML、URL、模型选项或共享文件。
输入、保存和重置凭据的操作见各平台指南，尤其是 [Desktop](../guide/desktop.md)。

<a id="languages"></a>

## 语言

| 设置 | 默认值 | 取值／含义 |
|---|---|---|
| `language.source` | `auto` | 模型识别，或显式语言代码。 |
| `language.target` | `zh` | 显式语言代码或英文名称，不接受 `auto`。 |

```yaml
language:
  source: auto
  target: zh
```

| 代码 | 语言 |
|---|---|
| `zh`、`zh-Hant` | 简体中文、繁体中文 |
| `en`、`en-US`、`en-GB` | 英语、美式英语、英式英语 |
| `ja`、`ko` | 日语、韩语 |
| `fr`、`de`、`es`、`it` | 法语、德语、西班牙语、意大利语 |
| `pt`、`pt-BR`、`pt-PT`、`ru` | 葡萄牙语、巴西／欧洲葡萄牙语、俄语 |
| `vi` | 越南语 |

`wenyi languages` 无需凭据即可列出内置语言。已注册别名包括
`zh-Hans` / `zh-CN` → `zh`、`zh-TW` → `zh-Hant`、
`ja-JP` → `ja`、`ko-KR` → `ko`、`vi-VN` → `vi`。
已注册的文字／地区变体保留，不截断为两字母。

CLI 和 Python SDK 的**源语言和目标语言**都可以是 ISO 639 目录中的任意语言。
可用两字母或三字母代码（如 `th`、`ar`、`yue`），可附带文字或地区（`sr-Latn`、`es-MX`），
也可以写英文语言名。例如 `language: {source: auto, target: Thai}` 表示自动识别原文并译成泰语。
在 YAML 中给 `"no"`、`"yes"` 等代码加引号，避免被解析为布尔值。
Web 和 Desktop 创建项目时的目标语言仍限于上表的内置语言。

`tha` 和 `Thai` 都会规范化为 `th`，共用同一份翻译状态。
没有内置配置时，提示词会写明语言名称并使用通用指引。语言变体可沿用兼容的指引：
例如 `es-MX` 沿用西班牙语写作规则，但提示词、状态和导出仍保留墨西哥地区标签。
无法识别的代码，以及规范化／识别后源目标完全相同的语言会被拒绝。

翻译在所选语言间直接进行，不经中文中转。生成的说明性元数据要求使用目标语言，
原文名称与别名保留用于匹配。CLI 文案和提示词指令仍使用英语。
没有 `ui_locale` 或 `prompt_locale` YAML 字段，界面语言是独立的平台偏好。

更换目标语言会选择独立状态。准备、翻译、审校、导出和查看时使用相同目标配置。
源语言与保存状态冲突时拒绝续跑。显式源语言只省去检测，不能解决后续提供商／账号错误。
多语言质量仍属实验性；RTL 目标及全部格式／语言组合尚未认证。

内置语言策略不是可配置的操作覆盖。策略变化可能在续跑时重建受影响的分析，
保留已完成译文和术语。仅影响输出的变化只需重新导出。
开发诊断与策略资源见[语言策略](../development/pipeline.md#language-policies)。

<a id="models-and-operation-routing"></a>

## 模型与操作路由

模型用 `连接名/远端模型名` 唯一标识，不再另取模型 ID。只有第一个 `/` 用作分隔符，例如 `gateway/org/model:v2`。同一连接下模型名不能重复，不同连接可以使用同名模型。每个阶段单独指定模型，没有共享模型设置，也不继承其他阶段。旧档位、模型别名和 `llm.default_model` 不会转换。

<a id="presets"></a>

### 预设

```yaml
llm:
  preset: deepseek
```

省略或留空 `llm` 会使用 DeepSeek 预设。
每个预设以提供商名称登记一个连接和一个模型，并为各阶段分别指定该模型：

| 预设 | 各阶段初始模型 | 模型选项 |
|---|---|---|
| `deepseek` | `deepseek/deepseek-flash` | `thinking: true`、`reasoning_effort: high` |
| `gemini` | `gemini/gemini-3.6-flash` | 不设置 thinking／temperature，沿用服务默认。 |
| `fake` | `fake/fake` | 离线测试适配器，无真实翻译、无需凭据。 |

其他提供商没有内置预设，需要显式配置模型。
预设不会向远端查询能力。

<a id="model-profiles"></a>

### 连接、模型配置与路由

| 设置 | 默认值／要求 |
|---|---|
| `llm.preset` | 可选；不使用预设时，须登记模型并指定所有阶段的路由。 |
| `llm.providers.<id>.kind` | 必填，已注册的提供商类型。 |
| `llm.providers.<id>.base_url` | 适配器默认值，或显式 HTTP(S) 绝对 URL；不能含凭据、query 或 fragment。 |
| `llm.providers.<id>.api_key_env` | 适配器默认环境变量名；保存名字而非密钥值。 |
| `llm.providers.<id>.timeout` | `600` 秒，正的有限数值。 |
| `llm.providers.<id>.max_retries` | 额外传输尝试 `4` 次，整数 ≥ 0。 |
| `llm.providers.<id>.max_concurrency` | 不设置则不限制；设置时为正整数。 |
| `llm.providers.<id>.quota_group` | 默认不设置，否则引用已有配额组。 |
| `llm.models.<连接名/模型名>` | `{}` 表示登记该模型并使用提供商默认参数。 |
| `llm.models.<连接名/模型名>.max_output_tokens` | 默认不设置；设置时为正整数。 |
| `llm.models.<连接名/模型名>.options` | `{}`，下文的适配器专属字段。 |
| `llm.routes.<operation>.model` | 本操作使用的 `连接名/模型名`。 |
| `llm.routes.<operation>.thinking` | 模型支持的思考强度，或用 `null` 沿用已登记模型自身的设置。 |
| `llm.routes.<operation>.fallbacks` | `[]`；按顺序填写 `连接名/模型名`，受下文故障切换限制。 |
| `llm.quotas` | `{}`，可选命名配额组。 |
| `llm.budget` | 未设置则不限制。 |

连接和配额 ID 以字母开头，仅包含字母、数字、下划线或连字符。
路由模型中的未知操作、字段和引用会在校验时失败。

覆盖预设时按键**整体替换连接、模型配置或路由**。项目 YAML 则**逐字段覆盖**
`llm.routes` 和 `llm.budget`：即使项目为某个操作更换了主模型，未填写的字段仍沿用全局值。
列表是整体替换，不会追加；用 `fallbacks: []` 清空继承的备用模型。
用 `thinking: null` 清除继承的操作级思考强度，改用当前所选模型自身的设置。
在项目表单更换主模型时，会显式清除不兼容的思考强度，并将新主模型从备用列表中移除。
保存项目 YAML 时会存下解析后的路由和用量预算；未填写的字段在校验或保存时继承。

思考强度只覆盖本阶段的主模型。同一个模型可在不同阶段使用不同强度，例如 `translation.body: {model: deepseek/deepseek-flash, thinking: high}` 与 `language.detect: {model: deepseek/deepseek-flash, thinking: "off"}`。在提供商支持阶段覆盖时，Wenyi 提供 `off`、`minimal`、`low`、`medium`、`high`、`xhigh`、`max`；各提供商再映射为自己的请求值，具体远端模型接受哪些值以提供商为准。DeepSeek 会归一化强度；Ollama 映射到 `think`；vLLM 映射到 `reasoning_effort`。Gemini 2.5 没有阶段等级覆盖，需在模型选项中设置 `thinking_budget`。Gemini 3 及以后的阶段强度会在本次操作中取代模型的思考预算，并使用该模型支持的等级。若高级请求字段已指定思考参数，则沿用这些参数，不再设置阶段覆盖。备用模型使用各自登记的设置。

例如保留预设中的翻译路由，另选润色与取证模型：

```yaml
llm:
  preset: deepseek
  providers:
    editorial:
      kind: gemini
      api_key_env: GEMINI_API_KEY
      timeout: 120
      max_retries: 2
      max_concurrency: 2
  models:
    editorial/YOUR_EDITOR_MODEL:
      max_output_tokens: 8192
      options:
        thinking_level: high
  routes:
    polish.body: {model: editorial/YOUR_EDITOR_MODEL}
    review.verify: {model: editorial/YOUR_EDITOR_MODEL}
```

把模型占位符替换成端点支持的模型。
用 `wenyi models list`、`models explain --operation ID` 和
`models check --for prepare|translate|review` 本地检查。
只有 `models ping` 发起真实探测，详见 [CLI 命令](cli.md#model-commands)。

<a id="provider-options"></a>

### 提供商选项

| 类型 | 默认端点 | 默认凭据 |
|---|---|---|
| `deepseek` | `https://api.deepseek.com` | `DEEPSEEK_API_KEY` |
| `openai` | `https://api.openai.com/v1` | `OPENAI_API_KEY` |
| `openrouter` | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` |
| `opencode-go` | `https://opencode.ai/zen/go/v1` | `OPENCODE_API_KEY` |
| `gemini` | 原生 API，`https://generativelanguage.googleapis.com` | 未指定自定义变量时，先 `GEMINI_API_KEY`，再 `GOOGLE_API_KEY` |
| `anthropic` | `https://api.anthropic.com`（Messages API） | `ANTHROPIC_API_KEY` |
| `openai-compatible` | 必须显式设置 `base_url` | 可选 `api_key_env` |
| `anthropic-compatible` | 必须显式设置 `base_url` | 可选 `api_key_env` |
| `orcarouter` | `https://api.orcarouter.ai/v1` | `ORCAROUTER_API_KEY` |
| `ollama` | 原生 API，`http://localhost:11434` | 可选 `api_key_env` |
| `vllm` | `http://localhost:8000/v1` | 可选 `api_key_env` |
| `fake` | 无网络 | 无 |

| 模型选项 | 适用类型 | 默认值／约束 |
|---|---|---|
| `thinking` | DeepSeek、OpenAI、OpenRouter、OrcaRouter | `true` |
| `thinking` | OpenCode Go、`openai-compatible` | `false` |
| `thinking` | vLLM | 默认不设置（交给服务端）；`true` 启用，`false` 发送 `none` |
| `thinking` | Anthropic | `adaptive`；可用 `enabled` 配合 `budget_tokens`、`adaptive` 或 `off` |
| `reasoning_effort` | DeepSeek、OpenAI、OpenRouter、OrcaRouter、OpenCode Go、`openai-compatible`、vLLM | `high`；Wenyi 统一等级为 `off`、`minimal`、`low`、`medium`、`high`、`xhigh`、`max`，各提供商再映射到自己的请求值。 |
| `reasoning_max_tokens` | OpenRouter | 默认不设置；与 `reasoning_effort` 互斥。 |
| `reasoning_context`、`reasoning_mode`、`reasoning_exclude` | OpenRouter | 默认不设置；透传到 `reasoning` 对象。 |
| `thinking_level` | Gemini 3 及以后 | 默认不设置；可选值依模型而定；Gemini 2.5 不使用该字段。 |
| `thinking_budget` | Gemini 2.5 | 默认不设置；Gemini 3 及以后不使用该字段，Gemini 4 会拒绝。 |
| `temperature` | Gemini、Anthropic | 默认不设置。 |
| `think` | Ollama | 默认不设置；`true`、`false` 或 `/api/show` 返回的模型专属等级。 |
| `parameters` | Ollama | `{}`；原生请求选项，如 `temperature`、`num_predict`。 |
| `chat_template_kwargs` | vLLM | `{}`；请求级模板参数可覆盖 `reasoning_effort` 的判断。 |
| `budget_tokens` | Anthropic | 默认不设置；`thinking: enabled` 时必填，至少 1024，且小于 `max_output_tokens`。 |
| `effort` | Anthropic | `high`；配合 `thinking: adaptive`，通过 `output_config.effort` 发送。 |
| `thinking_display` | Anthropic | 默认不设置；`summarized` 或 `omitted`。 |
| `top_p`、`top_k` | Anthropic | 默认不设置；手动扩展思考时省略。 |
| `extra_body` | DeepSeek、OpenAI、OpenRouter、OpenCode Go、OrcaRouter、vLLM、Gemini | `{}`，端点专属请求扩展。 |
| `json_response_fallback` | `openai-compatible` | `none`；网关在该字段返回有效 JSON 时可显式选 `reasoning_content`。 |
| `request_overrides` | `openai-compatible`、`anthropic-compatible`、Ollama、Anthropic | `{}`，端点专属请求扩展；不能替换受保护字段。 |

`openai-compatible` 还支持**连接级**
`llm.providers.<id>.reasoning_style`：`none`（默认）、`deepseek`、`openai`
或 `openrouter`。`anthropic-compatible` 支持 `base_url`、可选
`api_key_env` 和可选 `anthropic_version`。Ollama 与 vLLM 使用各自的原生选项，
不再接受 `reasoning_style`。`fake` 不接受模型选项。
OpenCode Go 自动发送 Wenyi 身份／会话请求头。

#### 推理控制

Wenyi 保持一套稳定等级：`off`、`minimal`、`low`、`medium`、`high`、
`xhigh`、`max`。各提供商按自己的字段转换：

- DeepSeek 发送 `thinking.type` 和 `reasoning_effort`：`minimal`、`low`
  映射为 `low`，`medium`、`high` 映射为 `high`，`xhigh`、`max` 映射为
  `max`；`off` 关闭思考并省略强度。
- OpenAI 在 Chat Completions 发送 `reasoning_effort`（`off` 对应 `none`），
  输出上限使用 `max_completion_tokens`。较新模型可能拒绝部分等级。
- OpenRouter 发送 `reasoning` 对象；`effort` 与 `max_tokens` 互斥，
  `context`、`mode`、`exclude` 可选。`off` 发送 `enabled: false`。
- OrcaRouter 发送 `reasoning_effort`，提供 `minimal`、`low`、`medium`、
  `high`、`max`；`off` 与 `xhigh` 并非通用值，因此不提供。
- OpenCode Go 保守地只提供 `low`、`medium`、`high`。
- Ollama 原生 `/api/chat` 使用 `think`（布尔值或模型专属等级）。
- vLLM 发送 `reasoning_effort`：`low`、`medium`、`high` 启用思考，
  `none` 关闭思考；`chat_template_kwargs` 可覆盖模板判断。
- Gemini 2.5 使用 `thinking_budget`；Gemini 3 及以后使用 `thinking_level`，
  Gemini 4 拒绝 `thinking_budget`。可选等级依模型而定。

未显式设置输出上限时，DeepSeek 文档所列服务默认值为非思考 8K、
思考 64K、`max` 强度 128K；当前服务限制以
[请求参数](https://api-docs.deepseek.com/api/create-chat-completion/)为准。

流程操作不会暗中添加输出 token 上限，包括摘要与注释定位。
省略 `max_output_tokens` 时不传上限，使用服务默认值，不代表无限输出。
Anthropic 是例外：Messages API 要求 `max_tokens`，因此未配置上限时
Wenyi 使用 8192。Anthropic 手动扩展思考还要求 `budget_tokens` 小于
`max_output_tokens`。不再有通用的 4096 token 下限。连通性探测使用独立的小预算。

### Anthropic 与 Messages 兼容连接

`anthropic` 调用 `POST /v1/messages`，使用 `x-api-key`、`anthropic-version`
（默认 `2023-06-01`）和 `content-type`。system 消息移到顶层 `system` 字段，
其余消息保留 user/assistant 角色。请求构造支持：

- 手动思考：`thinking: {type: enabled, budget_tokens: N}`。预算至少 1024，
  且小于 `max_tokens`；思考 token 计入 `max_tokens`，必要时提高上限。
- 自适应思考：`thinking: {type: adaptive}`，通过
  `output_config.effort` 控制深度。Wenyi 把 `minimal` 映射为 `low`，
  `low` 到 `max` 原样发送。部分新模型默认或只接受自适应思考，并拒绝
  `thinking: {type: disabled}` 或手动预算。
- 关闭思考：`thinking: {type: disabled}`。模型是否接受该值仍由端点决定。

当 Anthropic 返回 `usage.output_tokens_details.thinking_tokens` 时，用量账本
以 `thinking_tokens` 记录。`anthropic-compatible` 复用同一套 Messages 请求
构造，连接显式 `base_url`，可选 `api_key_env` 与 `anthropic_version`；
`base_url` 应填写 API 根地址（例如 `https://gateway.example`），因为 Wenyi
会追加 `/v1/messages`。它不会把请求转换成 Chat Completions。原始
`request_overrides` 可补充网关字段，但不能替换模型、消息／system 内容、凭据、
流式开关或输出上限。

原始扩展字典不能覆盖模型身份、消息、流式开关、JSON 模式、凭据、超时／重试或输出上限。
离线校验不能证明远端模型支持某个形式上有效的参数。

兼容适配器在任务请求中遇到端点明确拒绝初始 JSON 格式时会协商其他 JSON 格式。
没有需要保存的 JSON 模式偏好，也不会回退为无约束文本。
连通性测试使用纯文本，不证明结构化任务输出可用。

传输重试由 Wenyi 负责，SDK 内置重试关闭。
连接／超时、HTTP 408/409/429、5xx 和空响应可重试，普通 4xx 不重试。
重试等待会释放连接名额并响应取消；输出结构重试由流程设置独立控制。

MinerU PDF 解析独立于模型连接，CLI/Web 使用 `MINERU_API_KEY`。
Desktop 优先检查该环境变量，再使用手动凭据，见 [Desktop 凭据](../guide/desktop.md)。
只有未缓存的 MinerU 转换需要密钥，密钥不应进入项目配置或解析缓存。
BabelDOC 是独立 HTTP 服务。

<a id="registered-operations"></a>

### 已注册操作

以下是完整的当前路由 ID。即使阶段关闭，也可以配置其路由；
可达性检查按所选流程开关进行。

| 操作 | 用途 |
|---|---|
| `language.detect` | 源语言识别 |
| `analysis.style` | 风格分析 |
| `synopsis.chapter` | 章节摘要 |
| `synopsis.book` | 全书概要 |
| `translation.body` | 正文翻译，包括三译合润的初稿 |
| `translation.title` | 章节与目录标题 |
| `polish.body` | 润色，包括三译合润的综合 |
| `glossary.extract` | 术语抽取 |
| `glossary.align_history` | 历史译法对齐 |
| `glossary.note` | 维护已译批次的术语备注 |
| `annotation.align` | 注释定位 |
| `review.scan` | 初审与盲审复查 |
| `review.verify` | 取证核查 |
| `review.arbitrate` | 矛盾建议仲裁 |
| `review.fix` | 本次运行内的影子修订 |
| `autofix.verify` | 发布取证核查 |
| `autofix.fix` | 发布修订 |

<a id="limits-and-failover"></a>

### 配额、预算与故障切换

| 设置 | 默认值 | 约束 |
|---|---|---|
| `llm.quotas.<id>.requests_per_minute` | 不设置 | 正整数 |
| `llm.quotas.<id>.tokens_per_minute` | 不设置 | 正整数 |
| `llm.budget.max_requests` | 不设置 | 正整数 |
| `llm.budget.max_tokens` | 不设置 | 正整数 |
| `llm.budget.deadline_seconds` | 不设置 | 正的有限秒数 |
| `llm.budget.token_estimate_divisor` | `2.0` | 提示词字节数估算使用的正有限除数 |

```yaml
llm:
  preset: fake
  providers:
    fake:
      kind: fake
      max_concurrency: 2
      quota_group: account
  models:
    fake/fake:
      max_output_tokens: 2048
  quotas:
    account:
      requests_per_minute: 20
      tokens_per_minute: 60000
  budget:
    max_requests: 100
    max_tokens: 200000
    deadline_seconds: 900
```

此离线示例展示限额，不是生产翻译模型。
同一 `quota_group` 的连接在本次调用中共享预留；
连接并发上限覆盖使用该连接的全部操作。
这些控制不协调其他进程，也不能代替提供商账号限制。

Token 限额按提示词的 UTF-8 字节数除以 `token_estimate_divisor` 后向下取整，
再加上固定的 256 token 余量及配置的输出上限进行预留。收到实际用量时以其替换估算。
如需保留之前更保守的字节数估算，将除数设为 `1.0`。启用 token 限制时，
每个可达主模型和备用模型都必须有有限输出上限。
预留量不是计费量或金额上限。截止时间与 Ctrl+C 为协作式取消，
在途请求可能完成或超时；重新启动会获得新的一次调用预算。

允许故障切换的无状态操作可在显式路由中填写 `fallbacks: [backup/backup-model]`。
这些模型必须存在，不能与主模型或彼此重复。
只有可重试传输错误耗尽重试才切换，不因认证、配置或输出结构错误切换。
可续跑的 `review.verify`、`review.arbitrate` 和 `autofix.verify`
对话不允许故障切换。

<a id="routing-and-resume"></a>

### 路由变更与续跑

更换翻译、分析或概要模型保留已完成工作，待完成请求使用新路由。
审校身份匹配时可以复用或续跑；相关模型、端点、推理选项或协议变化会开启新审校。
无关路由、凭据轮换、连接重命名与并发调整本身不会使它失效。
未完成的自动修复模型规划需要原路由；已经写入索引的发布可从保存的候选继续。

用量保持累计，并提供独立的操作、提供商和模型视图。推理身份按模型／端点／选项区分。
解析失败与重试仍可能消耗 token，缺失的提供商计数不会被虚构。
用户操作见 [CLI 查看与迁移](cli.md)，
账本内部机制见[流程开发文档](../development/pipeline.md)。

<a id="pipeline"></a>

## 流程设置

下表列出全部当前 Core `pipeline` 设置。
CLI 只覆盖其参数明确支持的设置；Web/Desktop 项目限制见[作用范围](#scope)。

<a id="translation"></a>

### 准备与翻译

| 设置 | 默认值 | 含义 |
|---|---|---|
| `pipeline.translation_mode` | `standard` | `standard` 或 `three_draft_synthesis`，后者要求 `polish: true`。 |
| `pipeline.polish` | `true` | 润色已译批次，增加较多模型工作。 |
| `pipeline.align_retry_limit` | `2` | 额外结构输出尝试次数；`0` 关闭。 |
| `pipeline.rolling_context_tokens` | `512` | 前文译文预算，整数 ≥ 0，按 `cl100k_base` 计数。 |
| `pipeline.book_understanding` | `true` | 生成覆盖完整原文的章节摘要和全书概要。 |
| `pipeline.prescan_concurrency` | `4` | 章节摘要并发；`1` 为顺序执行。 |
| `pipeline.synopsis_source_tokens` | `8000` | 每个章节摘要原文块的 token 预算，正整数。 |
| `pipeline.synopsis_reduce_tokens` | `12000` | 每组摘要归并内容及生成摘要的 token 预算，正整数。 |
| `pipeline.glossary_note_workers` | `0` | CLI：`0` 关闭；`1`–`16` 指定并行词条数。[Web/Desktop 项目开关](../guide/workspace.md#创建项目)开启时使用 4 个 worker。 |
| `pipeline.annotation_alignment` | `true` | 定位译文链接／注释。EPUB 使用段末回退标记；PDF 忽略失败项，见 [PDF 格式说明](formats.md#babeldoc)。 |
| `pipeline.annotation_alignment_concurrency` | `4` | 单个逻辑段内逐注释请求的并发数。 |

`three_draft_synthesis` 是**三份独立初稿加一次对照原文的综合润色**，不是选一份胜出稿。
它使用 `translation.body` 和 `polish.body`；
正常批次四次调用，标准翻译加润色为两次。三稿并发是内置行为，不是用户设置。
保留相同模式／配置才能复用检查点。结构重试耗尽时三译合润会暂停，不自动拆段；
标准翻译可以回退到逐段请求。重试也产生用量。

滚动上下文选取预算内最近的连续译文，包含段间换行；
最近一段单独超限时，截取不破坏 Unicode 的尾部。
零只取消前文译文上下文，不取消内置的后文原文参考。
上下文从已保存译文重建。

`book_understanding` 增加首次预扫工作，长章节尤甚。
有原文的章节需要可用摘要才能翻译；全书概要失败不阻止翻译。
失败的摘要可在下次 prepare/translate 中补齐。
准备阶段不抽取或预填术语。

概要预算使用 `cl100k_base`，不按字符数或 provider 专属分词器计算。
超长原文及单条摘要在完整 Unicode 字符边界内尽量均分；
8,001 个原文 token 在 8,000 上限下约分为 4,000 和 4,001。
增大预算可减少请求次数，但会增加单次输入，可能超出所选模型的上下文窗口，并影响摘要质量。
这些是内容预算，不是整个请求的上限，需为提示词指令、格式、文风／术语上下文及输出预留空间。
`synopsis_reduce_tokens` 会拒绝超出预算的生成摘要，不覆盖模型的输出 token 上限。
修改预算只影响待完成工作，本身不会重新生成已验证的完整章节摘要或已缓存的全书概要。

旧配置中的 `terminology_context: false` 仍可读取。`true` 和 `terminology.*` 模型路由已移除；升级时删除这些设置，不会自动改为付费的 note 维护。

正文翻译和新的审校模型请求总是使用全量术语，没有范围选择器。
注释定位可能增加模型请求，定位失败的处理取决于[格式](formats.md)。
完整流程、成本和续跑语义见[流程指南](../guide/pipeline.md)，
标记／排版限制见[格式参考](formats.md)。

<a id="review"></a>

### 审校与发布

| 设置 | 默认值 | 含义／范围 |
|---|---|---|
| `pipeline.review` | `true` | 完整翻译后执行全书审校。 |
| `pipeline.review_concurrency` | `4` | 审校块及同轮 Fixer 并发；`1` 为顺序执行。 |
| `pipeline.review_output_retries` | `2` | 单段审校输出无效或被截断时的额外尝试次数。多段审校块会先拆分。范围为 `0`–`5`。 |
| `pipeline.review_agent_loop` | `true` | 通过选择性取证核查初始候选。 |
| `pipeline.review_agent_max_evidence_rounds` | `2` | 每个循环取证轮数；`0`–`2`。 |
| `pipeline.review_conflict_arbitration` | `true` | 取证审校后仲裁矛盾的一致性建议。 |
| `pipeline.review_fix_loop` | `true` | 修订本次运行的影子译文，再盲审复查。 |
| `pipeline.review_fix_max_rounds` | `2` | 临时 Fix 轮数；`0`–`4`，不是审校总次数。 |
| `pipeline.review_clean_confirmations` | `2` | 连续无问题的全书确认次数；`1`–`2`。 |
| `pipeline.review_autofix` | `true` | 发布审校修订到正式章节译文。 |

`review_fix_loop` 只控制临时修订。关闭它**不会**阻止自动修复修改已保存的译文，
需要关闭的是 `review_autofix`。

命令行选项可以覆盖 `polish` 和 `review`；单独运行 `review` 时，还可以覆盖 `review_autofix`。
`translate` 没有 `--no-autofix` 选项。如何只获取建议、中断后如何处理，以及何时复用结果，
见[审校与自动修复](../guide/pipeline.md#review-and-autofix)。

<a id="pdf"></a>

### PDF 后端

| 设置 | 默认值 | 含义 |
|---|---|---|
| `pipeline.pdf_backend` | `mineru` | `mineru` 或 `babeldoc`。 |
| `pipeline.babeldoc_bridge_url` | `http://127.0.0.1:8765` | 外部 BabelDOC HTTP bridge。 |
| `pipeline.babeldoc_timeout` | `600` | 抽取／回填 HTTP 超时秒数。 |
| `pipeline.babeldoc_pages` | 不设置（`null`） | 可选的 1-based 页码，如 `"15"`、`"6-8"`；不设置即全书。 |

MinerU 将 PDF 转成原文 EPUB，未缓存的导入需要单独凭据。
BabelDOC 是可选的独立 AGPL 服务，用于尽量保留 PDF 版式。
导出资格与默认格式由保存的解析身份决定；修改当前设置不会转换已有项目的后端。
选择后端时请查阅 [PDF 要求与限制](formats.md#pdf)，而不是模型路由表。

<a id="output"></a>

## 输出

| 设置 | 默认值 | 含义 |
|---|---|---|
| `output.mono` | `true` | 生成单语版。 |
| `output.bilingual` | `false` | 另生成原文／译文对照版。 |
| `output.bilingual_order` | `target_first` | `target_first` 或 `source_first`；选择按段配对格式中在前的版本，以及 PDF 并列页中位于左侧的版本。 |
| `output.bilingual_preserve_source_style` | `false` | 保留已记录的原文样式，替代该格式的默认原文显示方式。 |
| `output.about_page` | `true` | 为 EPUB 添加“关于此翻译”项目说明页。 |

`bilingual_preserve_source_style` 与顺序独立。
EPUB/HTML 中，`true` 用正常书籍样式替代淡化原文。
DOCX 中，`false` 使用正常正文样式；`true` 恢复已记录的字符样式，
包括段落／表格中的混合样式，无法恢复从未记录的样式。

EPUB 说明页在简体中文目标下为中文，其余目标目前使用英语。

CLI 的 `translate` 和 `assemble` 可用 `--mono/--no-mono`、
`--bilingual/--no-bilingual` 覆盖输出默认值。
默认 YAML 下，`--bilingual` 生成两版，`--no-mono --bilingual` 只请求双语版。
格式与输出路径属于命令选项，不是 `output.format` 或 `output.path` 设置。
命名与可用性见[格式参考](formats.md)。

<a id="segmentation"></a>

## 切分

| 设置 | 默认值 | 含义／范围 |
|---|---|---|
| `segment.max_tokens_per_batch` | `1800` | 每个翻译批次的原文 token 预算；整数 ≥ 1。 |
| `segment.max_tokens_per_segment` | `1200` | 超长原文段落切分阈值；整数 ≥ 0，`0` 关闭切分。 |

两者使用 tiktoken `cl100k_base` 通用估算，不是线上提供商的实际分词器。
这是源文打包预算，不是模型输出 token 上限。

<a id="honorifics"></a>

## 敬称

敬称处理自动跟随源语言／目标语言策略，不提供独立配置项。
语言对专属规则优先于共享规则，以目标语言自然的表达保留人物关系与语气。
例如日译中规则包含 `先輩 → 前辈` 等处理。配置中不再有 `honorific` 节。

<a id="paths"></a>

## 路径与保存状态

`paths.state_dir` 默认 `state`，相对路径按 CLI 当前工作目录解释。
各目标使用 `<state_dir>/<slug>/targets/<目标语言>/`，
各自拥有译文、术语、用量、计时和审校数据。

续跑时保持相同目录、源内容和目标配置。
独立对照或重新翻译应选新目录，不要覆盖已有工作。
旧版书名根目录状态不会自动查找或迁移。
状态需要有效的源／目标语言和原文内容哈希，见 [CLI 续跑](../guide/cli.md#resume)。

<a id="saved-settings-reconstruction"></a>

## 已保存设置重建

CLI 加载已保存的 YAML，或 Web/Desktop 启动并读取全局、项目设置时，
会按当前 schema 重建不兼容配置：

1. 替换前先保存原设置备份。
2. 保留有效字段和值；丢弃已移除字段、无效值及无法继续校验的依赖选择。
   缺失字段使用当前默认值，项目模型选择按全局模型库校验。
3. 不将旧名称转换为兼容别名。不支持的值回到当前默认值；
   在创建项目或配置 CLI 运行时显式选择支持的选项。

Web/Desktop 也会先备份再重置不支持的默认流程模板和无效的已存项目流程选择。
有效的项目显式设置继续保留；重置不会复现已废弃流程的行为。

旧项目路由只填写了部分字段时，Web/Desktop 启动重建会保留显式指定且有效的主模型。
若继承的思考强度不兼容，则保存 `thinking: null`；若继承的备用列表包含主模型，
则按原顺序保存剩余备用模型（没有剩余项则保存 `[]`）。这些修复会成为项目的显式覆盖；
其余未填写且兼容的字段仍然继承。新提交的 YAML 若有冲突，会报错而不是自动修复。

CLI 在所选文件旁保存原始字节备份，名称为 `<文件名>.backup-<sha256>.yaml`；
注释保留在备份里，重建后的 YAML 只保存支持的设置。
Web 备份保存在 PostgreSQL，Desktop 备份保存在所选数据根目录的目录库，
与各自设置一起保存。Web 遇到不兼容的初始 YAML 时也在 PostgreSQL 备份，
不改写挂载文件。从初始 YAML 读取默认值时沿用相同重建规则，不修改文件或已保存设置。
有效设置不重写，重复启动不重复生成备份。

备份或替换保存失败时，原设置保持不变，加载／启动报错。
语法损坏的 YAML 需要修正，不猜测其含义。
重建不修改原书、章节译文、用量或冻结任务快照。
排队任务忽略已移除的导出标点开关，其余设置保持不变。
若旧快照仍不兼容，需要按重建后的设置重新启动任务。
Web/Desktop 新设置提交与 Core 直接校验仍然严格。

可从备份取回当前 schema 仍支持的自定义选择，不再提供单独的配置转换命令。

用量账本属于运行数据，不属于设置；其转换和缓存计量规则见
[CLI 用量账本](cli.md#usage-ledgers)。
