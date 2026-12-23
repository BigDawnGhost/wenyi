# 架构与模块边界

本文说明当前模块的职责与依赖边界。用户可见的翻译行为见[流程指南](../guide/pipeline.md)，
状态、检查点和恢复规则见[流程开发契约](pipeline.md)。

## 依赖方向

```text
CLI / Web / Desktop
  → pipeline/            内置流程，像其他程序一样导入 wenyi_core
    → import wenyi_core
      → steps/           公开的模型步骤 → steps/agents/ → llm/
      → formats/         Reader 与 Writer
      → text/            单元、富文本、位置与 token 计数
    → glossary/ review/ storage/ llm/ i18n/    已保存书籍的记录与服务
      → models/ files/   不依赖其他包的数据类型和文件工具
```

Core 不导入 CLI 或 HTTP 框架。Orchestrator 装配服务、路由步骤并管理锁作用域，
不直接调用领域函数，也不拥有线程池。Pipeline 服务通过[公开的引擎步骤](#engine)调用模型，
不直接使用 `steps/agents/`。Agent 不依赖 pipeline 编排或具体状态存储。
`formats/` 不依赖步骤、LLM client 或 pipeline。
BabelDOC 保持外部 HTTP 服务，不成为 Core 的 AGPL 依赖。

<a id="content-editing"></a>

## 内容编辑与格式边界

CLI 负责运行和监管内置翻译流程。开发者和 Agent 通过 Python SDK 组合定制操作。
新增 SDK 方法不意味着要增加同名 CLI 命令。编辑 Skill 说明何时使用哪种入口、
何时请求批准；Skill 和脚本本身都不是授权边界。

| 归属 | 职责 |
|---|---|
| `Unit` 与 `RichText` | 表示一个逻辑内容单元及其原文和可选译文，保留区间和占位符身份。模型批次、落盘的续段切片和 XML 节点都不是编辑单元。 |
| 通用内容编辑器 | 检索、查看相邻单元、对照原译文、选择命中位置、预览并生成不可变的新内容。直接接受调用方构造的单元，不依赖文件、项目、模型或存储。不解读 `Unit.meta` 及格式持有的区间和占位符数据。 |
| 格式适配器 | 提取单元并保留到物理位置的映射，负责结构修改、保真校验和写出。EPUB 目录树、锚点及 XML 尾文本属于这一层，不进入通用编辑器。 |
| 已保存项目 | 将修改绑定到原书和版本，保护原文，管理术语变更、审校证据、历史、恢复和须单独批准的发布。纯内存编辑不应创建项目。 |

**翻译和编辑可以对同一份内容提供不同视图。** 翻译时，相同的标题可以复用一次翻译结果。
编辑时，改一处正文标题不能连带改掉同名的页面标题、目录标签或另一处标题。
即使文字相同，适配器也要保留各自的位置身份。不能为了编辑而改变翻译提取规则或缓存身份。

每处修改都要能确定它在固定输入中的位置、原文或译文侧、原始字符半开区间、预期文字和替换值。
整批修改以同一份输入为准。在写入前拒绝过期、重叠、触碰受保护对象或无法明确回填的修改。
待译的 `None` 与已保存的空译文不同。原词与译词在同一单元中出现只说明共现，不证明逐词对应。

**验收标准：** 同一段内容编辑代码能处理 EPUB、DOCX、纯文本及调用方自定义格式产生的单元，
无须按格式分支。各适配器的回填能力单独验证。能编辑提取出的单元，不代表所有格式都能无损改写原文件。

<a id="engine"></a>

## 翻译引擎

`import wenyi_core` 是公开 API，供他人编写自己的翻译流程。用法见[Python SDK 文档](../sdk/index.md)，
本节只说明内部规则，由 `packages/core/tests/test_architecture_boundaries.py` 检查。

| 部分 | `wenyi_core/` 下的模块 |
|---|---|
| 公开名称 | `__init__.py`，列出每个名称及定义它的模块 |
| 文本与单元 | `text/units.py`、`text/richtext.py`；`text/markers.py` 让占位符随请求往返，`text/alignment/` 定义不可变文本中的位置 |
| 入口 | `engine.py`：一个对象掌管模型、语言和提示词，每项工作对应一个方法。它只是组合下列部分，不增加它们自己做不到的事。 |
| 模型步骤 | `steps/`，每个公开类或同类的几个步骤一个模块；`steps/base.py` 负责创建，`steps/customization.py` 存放提示词相关的选择 |
| 提示词与回答协议 | `steps/agents/`，只供步骤使用 |
| 可续跑状态 | `project.py` |
| 模型连接与并发 | `llm/connection.py` 把名称和 `Model` 设置转换成各端应用使用的路由配置；`llm/providers/function.py` 让调用方的函数享有与内置 provider 相同的重试、限额和记账。`concurrency.py` 并行执行请求。 |
| 内置格式 | `formats/documents.py`，建立在 `formats/ingest/`、`formats/assemble/`、`formats/markup/` 和 `formats/pdf_bridge/` 之上；`formats/book_export.py` 用同一套写出器写出已保存的书籍状态 |
| 内置流程 | `pipeline/`；`pipeline/workflow.py` 为库的使用者包装它，可更改的选择在 `pipeline/customization.py` |

- **导入路径是 API，目录不是。** 外部程序只从 `wenyi_core` 导入名称。模块可以搬动，
  只要 `__init__.py` 跟着改。目录或模块不能与公开名称同名，否则导入它会顶掉那个名称。
- **格式负责两头。** 格式提取有序的 `Unit`，再把它们写回文件。引擎从不解读 `Unit.meta`
  以及区间、占位符的数据。`steps/`、`text/` 和 `project.py` 不导入 `formats/`、pipeline 或书籍存储，
  存储协议是唯一的例外。`engine.py` 连接两边：需要时读取文档，并把写出文档的函数交给项目。
- **`formats/documents.py` 与其他格式地位相同。** 它与引擎之间只交换单元。
  新的翻译流程不应需要知道自己在翻译哪种格式。
- **Pipeline 没有特权。** 它像外部程序一样用绝对路径导入 `wenyi_core`，相对导入只用于自己内部。
  模型步骤一律来自包的根。除此之外，它可以导入任何带状态的流程都需要的包：配置、错误、事件、文件、
  术语、语言资源、LLM client、数据模型、Review 记录、存储、文本和计时。
  有一项测试会把这个目录复制成另一个名字，并要求得到同样的请求和同样的成品。
- **衔接已保存书籍状态与 Reader/Writer 的其余导入**逐名列在 `PIPELINE_FORMAT_IMPORTS` 中。
  这份清单只能缩短：pipeline 需要新能力时，应当让外部流程也具备同样的能力。
- **只有 `pipeline/workflow.py` 和各端应用了解 Orchestrator。** 自定义措辞会成为已冻结语言策略的
  一部分（`i18n/policy/overrides.py`），缓存和已保存的策略因此能够识别它。
- **导入这个包要保持轻量。** 导入任何子模块都会先执行 `wenyi_core/__init__.py`，
  所以公开名称在首次使用时才解析。不使用 `read`、`write` 和 `BookExport` 时，引擎不加载文档解析器。

所有模型步骤都继承 `steps/base.py` 的 `ModelStep`。子类声明要创建的 Agent，以及哪些提示词模板接收
`instructions`。只有同时声明了固定输出契约的步骤才接受用 `system` 替换提示词；
契约保存在 `i18n/data/shared/*_contract.txt`，会追加到替换后的提示词末尾。
公开构造函数根据两种语言建立私有 `Config`；pipeline 使用 `from_config` 共享本次运行的配置和
已冻结的语言策略，并调用同一个类的文本级方法，因此两条路径共用提示词、回答校验和恢复逻辑。

改进某项模型任务时，改步骤或它的 Agent，让两类流程都受益；检查点、事件和书籍特有的决策放在 pipeline。
`engine.TASKS` 把每个方法名对应到步骤、提示词和操作，所以 `models=` 与 `prompts=` 不需要内部名称；
引擎增加方法时在这里登记。引擎的客户端会把未注册的操作名路由到翻译模型，方便调用方给自己的请求命名；
由配置构建的流程仍然拒绝未注册的操作。`Model` 可以直接接收 API 密钥，因为密钥归调用方所有；
它只留在内存里，不进入配置、项目文件、事件或日志。引擎的项目文件不是书籍状态，各端应用都不读取或迁移它。

## 职责地图

Core 路径相对于 `packages/core/wenyi_core/`；应用与包路径相对于仓库根目录。

| 领域 | 职责归属 |
|---|---|
| 入口 | `packages/cli/wenyi_cli/cli.py` 装配 CLI；`commands/` 通过调用上下文注册命令。Web 入口位于 `apps/api/wenyi_api/`，本地 Desktop 入口位于 `apps/desktop/backend/wenyi_desktop/`。 |
| HTTP 应用 | `packages/backend/wenyi_backend/` 提供共享路由、schema、应用服务与平台端口。每个 app 和 worker 接收自身 backend context；平台适配器提供持久化、任务调度、凭据与进度遥测。 |
| Backend 执行 | `packages/backend/wenyi_backend/execution/` 分离类型化请求、工作流生命周期、领域操作与导出协调；`bindings.py` 显式注入项目/任务端口及现有平台服务，`wenyi_backend/workers/tasks.py` 保留稳定调度入口。 |
| 用户界面 | `packages/ui/` 提供共享页面、组件与界面翻译；`apps/web/` 和 `apps/desktop/frontend/` 提供独立入口与平台服务。只有 Desktop 包含原生导入/保存和凭据适配。 |
| Pipeline 目录结构 | `pipeline/` 按子阶段分组：`run/`（运行时、用量检查点、语言策略）、`prepare/`（原文解析、预扫、全书理解）、`translate/`（批次、术语、标题、上下文、精修）、`annotate/`（EPUB 注释、DOCX 样式）、`review/`、`autofix/` 与 `finalize/`。 |
| 流程路由 | `pipeline/orchestrator.py` 位于包顶层，装配服务、路由步骤并管理锁作用域，领域工作留在具体服务中。 |
| 原文准备 | `pipeline/prepare/input_preparation.py` 负责无模型解析、源文/配置身份与原文快照，由 CLI `parse`、Backend 预览和 `PreparationService` 共用。`packages/backend/wenyi_backend/source_view.py` 提供未初始化章节的只读原文投影；`pipeline/prepare/preparation.py` 协调初始化，并最后提交 manifest。 |
| 全书理解 | `pipeline/prepare/book_understanding.py` 拥有章节 digest、全书 synopsis、稳定顺序并发与可续跑缓存，显式接收 `Analyst` 步骤、配置和用量，不接收整个 Runtime。 |
| 运行时与记账 | `pipeline/run/runtime.py` 装配 client 与共享的模型步骤（`Analyst`、`Translator`、`Polisher`、`Reviewer`、`TermExtractor`、`Aligner`），并绑定语言与计时；`pipeline/run/runtime_usage.py` 拥有唯一用量检查点，通过消费者所需的账本协议执行可恢复书籍/Review 发布。 |
| 翻译 | `pipeline/translate/translation.py` 协调翻译：`translate_chapter` 遍历批次，再由几个小方法分别负责续跑、准备、翻译和收尾。`translation_batch.py` 返回显式批次结果；`title_translation.py` 处理标题。 |
| 全书审校 | `pipeline/review/review_workflow.py` 协调会话；`review_checkpoint.py`、`review_rounds.py`、`review_chunks.py` 和 `review_results.py` 分别处理恢复、决策、执行和结果。 |
| 自动修复 | `pipeline/autofix/review_autofix.py` 协调独立发布服务；`autofix_candidates.py`、`autofix_plan.py` 和 `autofix_publish.py` 分离候选、可恢复索引与正式译文写回。 |
| Agent | `steps/agents/` 实现[公开步骤](#engine)背后的提示词与回答协议，只有公开步骤会创建 Agent。`review/` 提供共享证据、类型和运行产物，不依赖 pipeline 编排。 |
| EPUB / HTML | `formats/markup/` 定义注释与段落状态约定，其中 `placements.py` 记录注释和 DOCX 样式落在译文中的位置；`models/contexts.py` 把已保存的注释投影成供模型参考的资料，`text/ruby.py` 负责注音记法；`packages/core/rust/` 负责 EPUB 解析、模板回填、源文件编辑和 EPUB 3 打包。Python 的 HTML 处理及其他格式适配仍在 `formats/ingest/` 与 `formats/assemble/`。 |
| DOCX | `formats/markup/docx_styles.py` 负责纯样式策略；DOCX Reader 和 Writer 负责解析与文档生成。 |
| 持久化 | 领域服务使用 `storage/protocol.py`；CLI 使用 `storage/file.py`，Desktop 为目录库中已登记项目库位置解析出的各项目目录注入 `storage/sqlite.py`，Web 注入 `apps/api/wenyi_api/storage_pg.py` 保存 PostgreSQL 状态。 |
| 设置重建 | `config_rebuild.py` 按当前 Core schema 校验已保存字段；`packages/backend/wenyi_backend/config_rebuild.py` 应用全局／项目作用域，各平台拥有备份与替换。 |
| CLI 文件迁移 | `storage/file_migrations.py` 拥有显式本地账本枚举、校验、原始字节备份、运行锁与原子发布；CLI 处理参数和展示，不发现 Web/Desktop 状态。 |

## 平台端口

Web 与 Desktop 共享行为，不共享项目状态或基础设施。Web 使用 PostgreSQL 与
Redis/Arq；Desktop 使用独立 SQLite 目录库、各项目 SQLite 状态及本地运行器，
不读取或迁移 CLI/Web 状态。共享 backend 不导入平台包，共享 UI 通过注入接收
原生能力而不是反向导入 app。Web Docker 镜像只安装 Web 与共享运行依赖；
Desktop sidecar 在独立环境构建，不包含 PostgreSQL、Redis 或 Arq 库。

每个 app、worker 和线程回调保留各自的 backend context。HTTP 路由及调度/装配绑定
解析作用域上下文；`routers/dependencies.py` 将请求绑定到显式服务输入。
执行、项目、任务准入和原文视图服务不通过隐式上下文或动态 DAL 转发寻找依赖。
准入与补偿是完整端口操作，事务由对应平台负责。

UI 宿主使用 `@wenyi/ui` 的显式导出，在挂载前配置平台服务。共享 schema 离线生成，
不启动生产服务。导入、路由、加载和跨宿主测试规则见[前端规范](frontend.md)，
schema 生成与传输契约见 [Web 开发](web.md)。

应用级诊断归 Desktop 所有，共享组件只提供可选观察钩子，不提供全局日志后端。
采集、隐私过滤和原生发布见 [Desktop 开发](desktop.md)，用户操作见
[Desktop 使用指南](../guide/desktop.md#诊断与反馈)。

## 存储边界

领域服务通过 `Storage` 与 `ArtifactStorage` 持久化，不直接打开本地 SQLite，
也不直接写文件状态。Artifact key 相对于运行目录，在所有平台使用 `/`，
按前缀查询时限制扫描范围。`storage/run_store.py` 拥有文件账本，不导入 pipeline 服务。
文件适配器显式暴露成员，不向账本透传任意属性。

`Storage` 的 `run_dir`、`source_dir` 和 `reviews_dir` 三个路径属性仍是兼容性缺口，
不代表允许增加领域层文件写入。新增功能优先使用基于身份的存储操作；
修改既有路径消费者时，需要一起更新适配器与契约测试。
不要假定所有适配器都支持协议之外的文件专用辅助方法。

每次操作的 Storage 由创建方在成功和失败路径中关闭。读取路由使用显式关闭作用域；
runner 每取得一个资源就登记清理，包括启动遥测时失败的情况。

翻译启动时只遍历一次章节，同时构建进度、证据和原文语料。可选的 `ChapterSnapshotReader`
从同一快照按目录顺序提供 manifest 条目和章体，其他存储使用 `pending_chapters()`
和普通章节读取接口。执行顺序沿用待处理章节的顺序；即使只选一章，证据和语料也按章号
递增顺序覆盖全书。写事件或调用模型前释放快照，正式发布仍读取当前状态。

<a id="locks-backend"></a>

### 跨进程文件锁

本地存储使用跨进程建议锁（`packages/core/wenyi_core/storage/locks.py`）串行化
工作流关键段。两个可互换的后端满足同一契约
（`packages/core/tests/test_locks_contract.py`）：经 ctypes 加载的可选
`wenyi-locks` 原生库，以及纯 Python 回退。后端在每个进程内只探测一次：

- `WENYI_LOCKS_BACKEND` 取 `auto`（默认）、`rust` 或 `python`。`auto` 与 `rust`
  优先使用原生库，`python` 始终使用回退；未知取值抛出 `ValueError`。
- `WENYI_LOCKS_LIB` 指定共享库的显式路径（`wenyi_locks.dll`、
  `libwenyi_locks.dylib` 或 `libwenyi_locks.so`），并最先尝试；若加载失败，
  记录错误日志后忽略该覆盖并继续搜索。未设置时按顺序探测 PyInstaller 打包目录、
  `$CARGO_TARGET_DIR/{release,debug}` 与仓库根目录 `target/{release,debug}`——
  原生 crate 共用仓库根 Cargo 工作区，检出版本构建后无需设置该变量即可被找到。
- `WENYI_LOCKS_MODE` 决定原生库加载失败时的行为：`warn`（默认）记录一次包含
  尝试路径与原因的警告并保留 Python 回退；`error` 以相同原因使取锁直接失败；
  `silent` 保留回退且不告警。未知取值抛出 `ValueError`。

原生库使用 `cargo build -p wenyi-locks`（或 `--release`）构建；发布打包如何
捆绑该库见[桌面发布](releasing.md)。

### 已保存设置重建

重建与书籍状态、账本迁移分离，在 CLI 加载配置，以及 Web repository、
Desktop 目录库启动时运行。纯函数保留有效输入字段、丢弃无效项并校验合并后的
有效配置，不把旧名称转换成别名。不支持的默认模板和无效已存流程选择重置为当前默认值，
不在读取时继续解释。新设置写入仍使用严格校验。

CLI 获取按文件隔离的升级锁，重新核对原始字节，先原子发布按内容哈希命名的
完整备份，再原子替换 YAML。Web/Desktop 在同一个事务内向
`configuration_backups` 写入原文档和丢弃路径，再替换设置。
`project_id` 为空表示含 revision、默认模板元数据的全局设置，
非空则标识包含对应项目 `config` 和 `strategy` 的备份。有效文档不产生写入。
备份或替换失败会保留原文档；各项目事务独立，后续失败不回滚之前完成的重建。

Web 使用设置 advisory lock 与项目行锁；Desktop 使用短目录库写事务，
事务内不访问凭据、不请求模型、不执行文件系统操作。
两者均不修改项目状态、用量与冻结任务。
备份位置及用户可见的回退规则见[配置参考](../reference/configuration.md#saved-settings-reconstruction)。

## 执行与发布

监管方先认领持久化任务，再启动写入进程；重复投递不能停止或替换已有写入者。
运行锁覆盖恢复和领域操作。写入方在释放锁前将执行结果记入仍在运行的任务。
进程退出后，监管方在同一个目录库事务中提交任务与项目终态，只有最新工作流能更新项目，
不依赖项目目录可用。恢复也通过同一个事务发布，优先采用已记录的结果。
强制停止时如何保留检查点见[共享取消契约](web.md#workflow-cancellation)。

导出协调器在同一个导出锁内完成任务领取、渲染与发布；渲染自身不发布文件。
目录库在同一事务提交产物和任务的成功状态，并隐藏已淘汰的历史记录；
提交后回收旧文件不会改变发布状态。渲染失败和孤儿恢复也要核对项目与任务归属，
在同一事务提交两条记录的失败状态。未取得导出锁的投递不写失败状态。
若旧目录库中任务已失败而对应导出仍未结束，恢复程序持锁补记原错误，不重新渲染。

暂停准入在一个目录库事务中检查最新非导出运行及活动状态。原文替换先提交预览缓存
失效，再发布新原文引用；缓存失效失败会回滚，目录库提交结果不确定时保留完整候选
文件，避免删除可能已发布的原文。这些边界不提供跨存储事务或自动孤立文件清理。

初始化最后提交 manifest；发布先写可恢复索引，再更新正式译文。稳定段落身份、
一致导出快照与用量只合并一次等约束适用于所有存储后端。
检查点、语言策略和提示词资源的详细规则见[流程开发文档](pipeline.md)。

### EPUB 原生引擎

crate 位于 `packages/core/rust/`：`src/lib.rs` 只负责 PyO3 接口，`src/epub/`
存放引擎。`ingest.rs`、`extract.rs` 负责解析；`export.rs`、`generate.rs`、`html.rs`
负责导出；容器、DOM、分词、链接和线程调度各有独立模块。`edit/` 供
[EPUB 版本化编辑](versioned-workspaces.md#epub-source)使用：检查书籍、按范围替换原文、
比较两个版本。

Core 内置的 PyO3 扩展读取 ZIP、OPF 和 NAV/NCX，构建 XHTML 树，提取段落与注释，
再划分逻辑章节。XHTML 分词和容错 HTML 分词都在 Rust 中运行。返回的章节、锚点与
注释状态沿用现有约定，供翻译和续跑使用。

模板导出用原始资源校验已保存的锚点和原文，并在同一棵树上回填译文、注释和样式。
从冻结快照回填原书时，写入器按章使用独立副本，导出视图不再缓存第二份。
整章都没有译文时只跳过译文处理，仍校验原文；显式保存的空译文不视为未译。
双语导出先分配全书的原文 ID，再改写跨文件链接，不需要序列化和重解析标注模板。
写入时直接复制未修改成员的压缩数据，可选的关于页也在同一次写入中插入。
EPUB 转 HTML 时，Rust 提取回填后的正文，仅从 ZIP 内查找并内嵌被引用的媒体；
Python 负责通用 HTML 外壳。其他格式导出 EPUB 时，Python 将已渲染的章节和
已解析的素材交给同一扩展打包。

原生操作释放 Python GIL。每个进程只准入一个持有整本书解析树的操作；
资源达到 12 个时，最多由 6 个线程处理，并按源顺序合并。状态快照、语言策略和
原子替换仍由 Python 管理，原生 worker 不访问应用状态。

同一扩展还包含 `text.rs`（纯文本和 Markdown 的章节、段落与导出格式）和
`fb2.rs`（FictionBook XML 与资源引用）。Python 适配器保留严格的旧编码判定。

`docx/` 负责导入和重建 WordprocessingML，包括文件包部件、段落和文本样式、
表格合并与列表编号。Python 应用导出语言策略，按章读取快照；Rust 计算样式范围、
合并续段并排列双语段落。`python-docx` 仅用于独立测试样例，不是运行时依赖。

独立 HTML 如有显式的规范文档外壳，且正文只有纯文本段落和标题，`html/ingest.rs`
一次解析就能生成章节、锚点和模板。其余输入保留容错解析，并使用相同的存档标识。
`html.rs` 划分正文区域，规范化注释偏移，处理正文和属性的回填、
规范文档外壳及本地媒体引用。规范 HTML 支持两种双语顺序和位置已验证的简单注释。
复杂链接改写、嵌套或过期注释位置、非规范输入仍由 Python 兼容处理。
MinerU 大 PDF 由 `pdf/` 在私有目录内切页，遇不支持的页面特性时改由 pypdf 复制页面。
每次上传都重新打开文件并流式发送，结果 ZIP 流式写入私有目录，不将整个归档缓存在内存中。
该目录需要容纳所有切出的 PDF 分块和下载的 ZIP，并在转换退出时清理。
Python 按分块顺序读取 Content List V2 的 JSON 和引用图片，关闭当前 ZIP 后才打开下一个。
生成 `converted.epub` 时，合并后的正文标记和图片资源仍会累积在内存中；
并不保证整本书的渲染只使用固定大小的内存。

新项目使用常规 EPUB 读写流程；manifest 绑定原 PDF 和派生 EPUB 的哈希。
项目和预览的 `fmt` 始终为 `pdf`。需要模板的操作读取派生 EPUB，导出不会重新请求 MinerU。

Core 用本地定义的类别和受控字段报告 MinerU 故障，例如请求阶段、HTTP 状态码、
重试次数或缺失的字段名。任务历史和实时进度会复用异常消息，因此异常和日志不得包含
服务端错误消息、响应片段、批次 ID 或签名 URL。HTTP 客户端的跟踪日志仅在 MinerU
请求期间停用。释放临时磁盘空间或为纯图片 PDF 添加 OCR 文本层等本地操作指引仍会显示，
但不会暴露本地路径。

已有 MinerU 结果包可用同一转换器离线检查：

```bash
uv run --no-sync wenyi mineru-epub path/to/mineru-result.zip path/to/source.epub
```

转换器只读取 Content List V2 和引用的本地素材，不读取 Markdown 或 HTML 导出文件。
它沿用块顺序，保留页面脚注、图表及说明、参考文献，省略页眉、页脚和页码。
公式输出为 MathML 并显示编号，独立公式无法渲染时使用可用裁图。
混排段落会补齐行内公式与相邻拉丁字母或数字之间缺失的空格，并按行首对齐，避免公式换行时拉宽词距。
这两项调整不改变 LaTeX。代码保留原始空白；算法正文和题注可翻译，内联公式受保护。
派生 EPUB 将每个显式目录标题（含子节）标记为逻辑章节边界；导航文档不占正文阅读顺序。
目录仍沿用 MinerU 的标题层级，不影响普通 EPUB 的既有分章规则。只保留 JSON 中已有的链接。

PDF 版面抽取与回填仍由独立的 BabelDOC bridge 执行。Core 原生检测扫描件并读取书签，
遇到无法判定的文字、命名目的地或不常见的书签结构时复用一个 pypdf reader。
Core 从同一批存档段落生成译文、
行范围和注释位置，将 HTTP 响应流式写入临时文件，在 `pdf/` 拼版并重映射链接后再原子发布。
加密 PDF、含非链接
注释等原生引擎未覆盖的输入回退到 Python 拼版。支持的页面内容直接写入双语页的内容流，
普通页面文字可以用 pypdf 的 layout 模式提取。

## 边界验证

- 依赖变更运行 `packages/core/tests/test_architecture_boundaries.py`；
  pipeline 装配变更同时运行 `test_orchestrator_contract.py`。
- 存储变更还需运行 `test_storage_injection.py` 和对应适配器测试。
- 共享 UI 变更验证两个宿主，在两端构建后运行 `pnpm test:frontend-boundaries`；
  schema 变更运行 `pnpm check:schema`。

完整安全约束见[仓库指南](../../../AGENTS.md)，测试命令见
[贡献指南](../CONTRIBUTING.md#python-回归测试)。
