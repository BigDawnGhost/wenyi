# Desktop 开发

本文说明本地引擎、原生宿主及其安全契约。安装与日常操作见
[Desktop 使用指南](../guide/desktop.md)，打包和升级见[发行](releasing.md)，
共享 UI 规则见[前端开发](frontend.md)。

## 从源码运行

准备 Python 3.10+、`uv`、[前端工具链](frontend.md#两端验证)、Rust stable 和
[Tauri 平台前置依赖](https://v2.tauri.app/start/prerequisites/)。
Debian/Ubuntu 还需安装 `libdbus-1-dev`，用于原生托盘可用性检查。
这些是开发环境要求；发行包自带 Python 引擎。

在仓库根目录执行：

```bash
uv sync --locked --package wenyi-desktop --group dev
pnpm install --frozen-lockfile
pnpm desktop
```

选择独立的应用数据根目录：

```bash
pnpm desktop --data-dir /path/to/desktop-test-data
```

**`--data-dir` 选择整个数据根目录**，包括目录库、设置、日志、锁和插件运行时。
它不会搬迁或发现已有项目，也没有隐藏的共享目录库。自动化测试应显式注入临时根目录、
临时外部项目库和 fake 凭据存储：系统凭据库不在数据根目录内。
不要把真实项目库当作可丢弃的开发数据。

[启动脚本](../../../scripts/dev/desktop.mjs#L89)解析 Git 版本、构建 UI，再启动原生
debug 应用。默认使用仓库 `.venv`，也可通过 `WENYI_DESKTOP_PYTHON` 指定开发解释器。
不提供远程 `--url` 模式，也不会静默回退到 Web 服务。仅启动 UI 的 Vite 服务不会提供
原生引擎或 IPC 实现。

对于默认的 `.venv`，`pnpm desktop` 只在 Desktop 包的版本元数据与当前 checkout 不匹配时刷新，
不会删除其他开发依赖。启动器不修改 `WENYI_DESKTOP_PYTHON` 指定的环境；请在启动前为该环境
安装匹配的 Desktop 组件。

直接调用 Cargo 前先构建前端，因为 Tauri 在编译时嵌入其产物。例如：

```bash
pnpm -C apps/desktop/frontend build
cargo test --locked --manifest-path apps/desktop/Cargo.toml
```

## 平台端口与连接身份

| 层 | 职责 |
| --- | --- |
| 原生宿主 | 窗口/托盘生命周期、工作区激活、子进程所有权、原生文件能力、诊断持久化及应用更新 |
| Desktop Python 适配 | SQLite 目录库、项目存储、凭据、本地任务监管及 Desktop 专属 HTTP 接口 |
| 共享 backend | HTTP 契约和应用服务，通过显式的 repository、storage、telemetry、credential、execution 端口接入平台 |
| 共享 Core | 经 `Storage`/`ArtifactStorage` 执行翻译及文档服务，不导入 Desktop 或 HTTP 代码 |
| 共享 UI | 经平台服务注入复用页面及组件，不导入两端 app |

[Desktop 装配](../../../apps/desktop/backend/wenyi_desktop/main.py#L113)为每个应用创建
`BackendContext`，注入本地实现。HTTP 请求、worker 入口和线程回调必须保持正确的
上下文身份。共享 backend 不得通过进程全局标志选择平台，也不得导入
PostgreSQL/Redis/Arq/keyring 适配。仓库整体依赖方向见[架构](architecture.md)。

引擎只监听随机 loopback 端口，每次启动使用新的、仅内存保存的 bearer token。
宿主同时传递原生 SemVer 和预期的 PEP 440 包版本；引擎在打开目录库前检查已安装的完整版本，
包括预发行和本地版本标识。独立或旧启动器缺少版本信息、源码引擎缺少包版本元数据时，
只告警而不拒绝启动。[原生进程协议](../../../apps/desktop/src/process.rs#L93)在公布连接前校验
`WENYI_READY` 的协议版本、端口及准确的自有子进程 PID。UI 必须等待就绪；
启动失败不意味着可以尝试其他端点。端口和 token 不写入项目。

原生准入完成后，引擎启动与 WebView 创建重叠执行。即使窗口尚未加载，也必须保留就绪和
失败状态；setup 失败时，即使事件循环尚未运行，也要关闭派生准入并回收自有子进程。
loopback 监听器显式指定 TCP 协议并启用 `TCP_NODELAY`；验证实际接收的连接，
不能只使用进程内 ASGI 客户端。

Windows 上的 debug Python 覆盖值必须是已存在的可执行文件路径，不能是 PATH
命令或包装器。对于 CPython venv，宿主通过 `__PYVENV_LAUNCHER__` 启动基础解释器，
使导入保留 venv 身份，同时引擎仍是直接持有的子进程。发行 sidecar 直接启动。
不得根据就绪消息中的任意 PID 授权终止其他进程。

凭据由 Desktop 凭据适配管理：可用时使用系统凭据库，否则仅存入会话内存并明确提示
降级。禁止将密钥写入 SQLite、YAML/JSON、浏览器存储或诊断。
[连接列表](../../../apps/desktop/frontend/src/ProviderConnections.tsx)是注入共享页面的
Desktop 面板：先用免费的模型列表验证密钥，再登记连接，最后保存密钥；只有提供商明确拒绝的
密钥才不保存。因此适配器的 `list_models` 必须使用需要密钥的接口，并将被拒绝的密钥报告为
认证失败。

WebView 不能跳转或打开外部页面。密钥页面通过原生命令打开：命令只接收提供商名称，再查找
[固定地址](../../../apps/desktop/src/system_open.rs)，不得向它传入 URL。可选 BabelDOC 插件
保持独立进程并通过 HTTP 通信，不把其 AGPL 运行时加入主应用或 Core 依赖图。

## 窗口外观

原生宿主在 [`main.rs`](../../../apps/desktop/src/main.rs) 的 `framed()` 中设置主窗口外框，
并在任何页面脚本运行前以 `window.__WENYI_DESKTOP_FRAME__` 发布结果：

| 平台 | 外框 | 窗口 |
| --- | --- | --- |
| Windows | `translucent` | 无原生装饰；透明，带 Acrylic 背景 |
| Linux | `frameless` | 无原生装饰；不透明 |
| macOS | `native` | 原生标题栏和窗口按钮 |

外框为 `translucent` 或 `frameless` 时，[窗口适配器](../../../apps/desktop/frontend/src/window.ts)
提供 `capabilities.window`，由共享 UI 绘制标题栏：徽标和字标位于 `data-tauri-drag-region` 上
（拖动移动窗口，双击最大化），右上角是最小化、最大化/还原和关闭键。关闭键发送普通的关闭请求，
托盘、隐藏和退出的行为与原生关闭按钮相同。macOS 没有 `capabilities.window`，页面不绘制窗口按键。

[`tauri.conf.json`](../../../apps/desktop/tauri.conf.json) 中的 `window-chrome` 能力只作用于
Windows 与 Linux 上的主窗口，允许拖动、拖动区的最大化切换、最小化、切换最大化、关闭、查询
最大化状态和设置背景色，以及监听窗口尺寸变化事件。其他原生操作仍然是受信任的 Wenyi 命令；
不要为了页面方便而扩大这项能力。

半透明窗口以透明画布启动：`index.html` 只在 `translucent` 外框下添加 `.booting`，引擎启动期间
透出 Acrylic 背景。外壳首帧之后（或出现启动失败界面时），`revealThemeShell()` 移除该类，并把
原生背景设为主题画布色，改变窗口大小时不会露出背景材质。外壳挂载前，启动占位界面就是拖动区。
Linux 没有 Acrylic 或 Mica，保持不透明外框，不依赖合成器的模糊效果。

## 数据根目录所有权

选定的单一根目录拥有应用本地数据。各平台默认路径与手动备份步骤见
[Desktop 指南](../guide/desktop-data.md#数据位置与备份)。

| 位置 | 所有权与内容 |
| --- | --- |
| `<data-root>/catalog.sqlite3` | 项目/任务目录、设置与不透明凭据引用 |
| `<data-root>/projects/` | 默认项目库，保存项目 SQLite 状态、原文、解析缓存及导出 |
| `<data-root>/logs/`、`locks/` | 诊断、进程准入及激活记录 |
| `<data-root>/runtime/` | 插件运行时/会话及 Windows/Linux WebView 数据 |
| `<data-root>/backups/` | 应用内更新生成的已校验快照 |
| 外部项目库 | 显式选择的本地位置，按项目记录在目录库中 |

路径名称集中在
[Python 路径模块](../../../apps/desktop/backend/wenyi_desktop/paths.py#L38)与
[原生路径模块](../../../apps/desktop/src/paths.rs#L21)，跨语言契约必须同步。
现有 API 中的 `workspace` 就是选定的数据根目录，不是第二个存储位置。
系统凭据库与 macOS 管理的 WKWebView 数据仍在根目录之外。

原生宿主在显示窗口前从 `<data-root>/runtime/interface-zoom.json` 恢复界面缩放。
只接受支持的整数百分比；缺失或无效时回退到 100%。缩放不依赖项目配置或网络。
设置页读取 WebView 的实际比例；宿主在 WebView 的 UI 线程上确认比例后才保存，
失败时不覆盖原有偏好。宿主不会为缩放调整窗口大小；放大后共享页面在项目纸内重排，
行自动换行、列宽收窄，宽度仍不够时在项目纸内滚动。

原生宿主还会把最近一次正常窗口尺寸、位置、最大化和全屏状态保存到
`<data-root>/runtime/window-state.json`，并在显示窗口前恢复。恢复时会限制在
当前显示器工作区内；原显示器不可用时使用最近的显示器。没有有效的已保存状态
时，首个窗口在主显示器上居中，宽、高分别取工作区的 80% 和 85%，并限制在
1024 × 600 到 1440 × 960 逻辑像素之间；工作区放不下 1024 × 600 的最小尺寸
时，本次启动会把原生最小尺寸降到能放下为止。启动时拿不到可用显示器的话，仍会
恢复已保存的尺寸、最大化和全屏状态，位置交给平台决定，不会用默认值覆盖已保存
的状态。尺寸按逻辑像素保存，平台提供位置时按物理像素保存；最小化状态不保存。
Wayland 合成器不提供也不接受全局窗口位置，因此仍会恢复尺寸、最大化和全屏状态，
窗口位置由合成器决定。
调整窗口后的写入会等到操作停止后再执行，并跳过没有变化的几何状态。

项目必须经
[目录库的项目路径解析器](../../../apps/desktop/backend/wenyi_desktop/local_backend.py#L187)
定位，不能直接拼接当前根目录和项目 ID。修改默认项目库不会搬迁已登记项目；
目录名中的可读后缀不能覆盖项目标记提供的身份。

一次项目列表读取对每个所需项目库只扫描一次，仅在该次读取内共享清单。重复身份、
冲突标记和链接仍使受影响项目被拒绝；写入准入及后续请求不得复用清单，
必须重新发现路径变更和新出现的重复目录。

数据根目录和项目库均应位于本地磁盘。网络共享和云同步目录不受支持：
SQLite 锁、占位文件及分时复制的 WAL 可能破坏一致性。应用目前不会检测所有这类位置。
[原生布局准入](../../../apps/desktop/src/paths.rs#L174)检查实际可执行文件目录与数据根目录，
源码/解包启动及 `--data-dir` 同样受约束。即使目标还不存在，也先解析已有祖先路径；
目录链接和 Windows 短路径别名不能掩盖重叠。

原生单实例准入发生在创建 WebView 和 Python 引擎之前。所有权按规范化后的数据根目录
判定，路径别名也属于同一根目录，不按可执行文件或版本判定。再次启动只激活现有窗口，
不替换 WebView。原生 `locks/.desktop-instance.lock` 与引擎 `locks/.desktop.lock`
是两个独立的 OS 所有权检查。发现文件存在不代表进程仍在运行；禁止删锁绕过活跃所有者。

[目录库事务辅助方法](../../../apps/desktop/backend/wenyi_desktop/local_backend.py#L159)
使用短 SQLite 事务、WAL 和有界 busy timeout。只读状态查询读取已提交快照，不预占写锁。
模型请求、凭据库访问、压缩和文件清理期间不能持有目录库写事务。领域状态仍由各项目
注入的 `SqliteStorage` 管理；目录库描述调度和已登记项目，不是翻译检查点的权威来源。

每个请求都会打开短期使用的存储，因此 `LocalBackend` 让它们共用一个 `CheckedDatabases`。
每个进程首次打开某个项目数据库时用 `PRAGMA quick_check` 读取整个文件，书越长耗时越长；
之后打开只读取文件头和表结构。同一路径换成另一个文件后会重新完整检查。读写过程中 SQLite
报告损坏时，存储抛出 `database_corrupt`，下次打开再次完整检查。项目存储必须通过
`LocalBackend.storage_for` 创建，否则每个请求又会重复完整检查。

## 目录库准入与项目导入

[目录库初始化](../../../apps/desktop/backend/wenyi_desktop/catalog.py#L12)在应用存储建表前
检查 SQLite `application_id` 与 `user_version`。只有空数据库可以初始化；无法识别或
不支持的目录库直接拒绝，不接管其中的记录。当前目录库格式版本为 2。

启动时不扫描旧位置、不迁移目录库、不合并旧设置，也不从项目文件夹重建空目录库。
选择新的根目录会显示空列表，旧目录保持不动。恢复依赖一致备份，不依赖自动重新发现。

[显式项目导入](../../../apps/desktop/backend/wenyi_desktop/project_import.py#L138)
仅接受用户主动选择的当前格式项目：

- 要求有效的 `project.json` 且 `schema_version: 2`、可读的已存状态，以及唯一匹配
  已存 SHA-256 的原文。缺少标记或旧格式标记不会迁移。
- 拒绝链接文件、删除标记、重复项目身份和已占用目标，不猜测所有权。
- 先复制到 `<data-root>/projects/` 下的暂存目录并校验文件哈希，再发布目录及目录库记录；
  两者都成功后才删除选定的原目录。导入不等于旧格式迁移或旧目录库恢复。

项目数据库另外通过 `PRAGMA user_version` 记录版本。
[模式校验](../../../packages/core/wenyi_core/storage/sqlite.py#L384)对未知新版同时拒绝读写；
目录记录保留并标记不可用，其他项目不受影响。普通 HTTP 读取允许升级已准入且存在的
数据库，不创建缺失的项目；恢复检查不执行升级。版本 2 修正紧凑段落统计，包含标题段、
排除空白原文，空字符串译文视为已翻译。manifest、统计和 Review 状态在同一 WAL
快照中读取。升级模式 0/1 时原子重建紧凑统计；升级前的恢复读取仍从正文计算，不改写
数据。版本 3 在同一数据库中增加派生段落索引，章节首次阅读时建立；后续按
位置定位窗口、按段落 ID 获取译文，不扫描整章 JSON。产物写入在同一事务中维护已建立
的索引，回滚和删除同样保持一致；章节产物仍是事实源，建索引不改变章节内容。
索引以额外磁盘空间和一次冷构建换取后续有界读取。可选事件索引在首次允许升级的打开时
建立，不变更数据库模式版本，也不改写事件账本。段落历史按章节和段落查找旧编辑，翻译按
章节查找术语检查点。恢复读取可以执行同样的过滤查询，但索引尚未建立时可能需要扫描事件账本。
模式升级不能绕过目录库或项目标记的准入检查。

删除与恢复必须共享目录所有权规则。保留
[删除标记](../../../apps/desktop/backend/wenyi_desktop/local_backend.py#L859)顺序：
先记录删除意图，再清理拥有的文件，最后删除目录库记录。中断删除应可重试；
启动和显式导入均不能复活已有删除标记的目录。

## 并行工作流与退出排空

[LocalRuntime](../../../apps/desktop/backend/wenyi_desktop/local_runtime.py#L197)
监管跨项目独立执行的解析、准备、翻译和 Review。派发前先持久化 job/run
身份和配置快照，准入失败需补偿。同一项目的冲突写入仍然互斥。

每次调用独占一个异步监管任务和
[写入进程](../../../apps/desktop/backend/wenyi_desktop/workflow_child.py#L59)。
写入进程打开已准入的目录库和项目存储，通过私有管道向引擎转发进度和诊断。会话凭据
只经由私有启动管道传递，不写入持久存储，也不出现在命令行。
Desktop 没有工作流数量门禁，但不承诺无限内存、进程、吞吐或供应商容量。
单客户端限流和重试策略继续生效，共用凭据不等于具备账号级全局限流。
导出保留独立有界队列及两个消费者，遥测也保持有界。

运行时所有权覆盖**已接纳/待执行、运行中及取消/排空中**的工作，包括尚未进入任务
适配器的监管任务。目录库已是终态，不等于运行时已经空闲。

1. 调度前登记所有权；重复派发已持有或已终态的 run 不得再次执行。
2. 每个 run 独立创建客户端和存储。某个 run 暂停或失败，包括进程启动失败，
   不得取消其他项目。
3. 暂停、超时或退出时，终止所属写入进程，只等它退出，不等最后一次保存。
   API 提交暂停后唤醒对应运行的监管任务；监管任务也会检查一次目录库，避免漏掉
   注册前已提交的暂停。原生退出命令会在 HTTP 连接收尾前关闭工作流准入并通知
   写入进程停止。见[共享取消契约](web.md#workflow-cancellation)。
4. 先停止准入，再排空。尚未进入执行的已接纳工作持久化为中断/可继续状态，不开始模型
   工作；worker 执行第一条指令前被取消的情况也要处理。
5. 即使退出调用方被取消，也要等待活跃写入者、监管任务、导出和进度持久化全部结束后
   才释放工作区锁。即使目录库已是终态，更新准入仍须检查待执行和排空中的所有权。
6. 崩溃后将孤儿任务恢复为适当的可继续/错误状态，不自动重启全部中断工作。

原生宿主仍可在宽限期后终止无响应的引擎。监管管道关闭会通知写入进程退出。
保留 WAL 并按中断运行恢复，不能把进程退出当成刷新最后一次检查点的证明。

隐藏/最小化窗口不是退出。后台活动状态减少周期性 UI 工作，引擎和进度订阅仍保持运行。
恢复窗口时重新核对已保存状态，不丢弃编辑草稿；普通失焦不是最小化。

## 原生通知契约

通知中心负责校验、本地化、运行去重、限流及启动/退出抑制。平台工厂是唯一的支持判断：
返回可选的 `Sink`；没有适配器就不启动派发线程，也不产生原生副作用。适配器不导入任务
执行逻辑、不读取前端路由。Windows 使用 WinRT，Linux 通过会话总线调用 freedesktop
通知服务，macOS 使用绑定已安装包身份的 UserNotifications；不调用 shell，不处理点击或深链。
原生宿主的 macOS 最低版本在基础 Tauri 打包配置中明确为 10.14，链接 UserNotifications
时不得继续声明支持 10.13。Linux 的 desktop-entry 与图标提示分别遵循 Tauri 的产品名和
主程序命名，不直接使用 macOS/Windows 应用 ID。

全部 `Sink` 方法（包括资源清理）在同一专用派发线程串行执行。可用性检查和投递均不得
申请权限。D-Bus 方法调用限时一秒，macOS 设置/投递回调限时两秒。`show` 成功只表示
**系统接受请求**，不表示用户看到了通知；不要为专注模式抑制再补发提醒。原生失败转换为
明确的 `Failure` 类型，诊断只保留固定原因码，不记录框架错误文本。降级仅请求窗口提醒，
不显示或聚焦窗口；Linux/macOS 的 UI 操作排入主线程，不等待主线程完成。
每次投递尝试（包括服务不可用或权限不足后的降级提醒）均消耗统一限流预算。

原生宿主管理唯一的开启偏好，保存在 `<data-root>/runtime/notifications.json`，
不写入翻译 YAML 或浏览器存储。偏好不存在时默认开启；无法读取或格式无效时关闭通知，
并在设置中展示可重试的通用错误。宿主在启动引擎前读取偏好。仅 Desktop 的通用设置行
通过可信 IPC 立即保存，先将同目录临时文件原子发布，再更新共享标志。该标志不经过
派发命令队列，因此队列满时也不会丢失关闭请求。排队中的投递及主线程提醒回调均复查
此标志；操作系统已经接受的通知不会被撤回。

前端只在通知开启且引擎就绪后查询权限。macOS 只有显式点击**允许通知**才申请授权；该 IPC 在独立
阻塞工作线程等待回调，限时 90 秒，不占用主线程或通知派发线程。关闭提示不作为权限持久化，
拒绝后的权限由系统设置管理。未打包的 macOS 开发程序报告不可用，不以无效包身份调用
UserNotifications。

Linux 传输测试必须使用隔离总线，不得向开发者的桌面通知服务投递：

```bash
dbus-run-session -- env WENYI_PRIVATE_NOTIFICATION_BUS=1 cargo test --locked --manifest-path apps/desktop/Cargo.toml private_bus_delivery -- --ignored
```

## 诊断契约

诊断是 Desktop 自有、尽力保存的观察，**不是项目历史、用量账本或项目备份**。
清理日志不得影响检查点、Review 产物或记账，不自动上传任何报告。

### 安全入口与关联身份

[Python 投影器](../../../apps/desktop/backend/wenyi_desktop/diagnostics.py#L135)与
[原生校验器](../../../apps/desktop/src/diagnostics.rs#L216)只接收已注册事件、安全枚举、
有界数值和不透明身份。在入队之前处理，导出时再次校验；字段名在白名单中并不意味着
任意文本都安全。

不得收集原文/译文、提示词、模型响应、术语/Review 内容、凭据、请求正文、原始配置、
原始异常消息、traceback 或文件系统路径。安全故障观察可包含分类后的异常/cause 类型、
已知 OS/SQLite 错误码及白名单应用模块/行号，不包含异常字符串或调用栈转储。
不要把任意 stdout/stderr 或第三方日志器接入持久化 sink。

原生进程是**唯一文件写入者**。Python 通过保存的 stdout 管道发送有界 `WENYI_DIAGNOSTIC`
消息；`WENYI_READY` 和 `WENYI_FAILED` 在该管道上使用独立控制帧。启动失败只传已注册的
错误码，由原生宿主提供面向用户的指引。任意 stderr 仍被丢弃。前端 IPC 只接受可信窗口
提交的已注册事件名，不接受任意载荷或文件读取请求。复用任务/run/模型调用身份，
显式向线程传播上下文，并在操作结束后复位。Desktop 自行生成 request/error ID，
不持久化调用方提交的 request ID。导出对 session/project/run/call 引用使用包内别名。

`task_finished` 表示适配器返回，也可能是暂停；持久任务才是权威。非正常退出标记不证明
发生崩溃，强制清理和观察到的引擎退出也不能误标为原始故障。

### 有界保存与导出

普通采集为 INFO 及以上。临时详细采集最多 30 分钟，可提前结束，重启后复位；它不放宽
隐私约束，也不改变翻译配置/缓存身份。

原生持久化使用 `<data-root>/logs/`；磁盘保存失败时仅保留有界内存缓冲，不回退到另一个
平台目录。文件在 10 MiB 或 24 小时轮转，总上限
200 MiB，清理最后写入超过七天的自有文件，同时保护活跃/刚写入文件。外来文件计入空间
占用，但不读入报告，也不由保留策略或清理操作删除。日志失败不能阻塞翻译或掩盖原始
异常；丢弃与降级证据必须可见。

[原生诊断保存](../../../apps/desktop/src/native_export.rs#L351)必须：

1. **先**选择并准入目标位置，包括覆盖确认，**再**收集或创建归档。覆盖确认由系统
   保存对话框负责，Wenyi 不再重复询问；补全扩展名后才指向的已有文件直接拒绝，
   不覆盖。取消选择不创建归档或书籍导出任务。
2. 只读取自有诊断文件的完整行水位，拒绝链接和不安全目标；压缩时不持有项目锁或
   目录库写事务。
3. 再次校验安全字段，应用包内别名，明确缺失来源、丢弃/损坏记录、保留覆盖范围及
   大小限制导致的省略。
4. 校验 ZIP，在目标同目录写临时文件并原子发布。取消/失败保留已有目标，取消不算错误。

当前报告仅支持**本次启动、最近 24 小时、最近七天，范围为整个工作区**，没有项目/run
筛选或自定义时间范围。报告包含 `manifest.json`、`report.md`、`system.json` 及可用的
分来源 JSONL 日志，不含项目事件/配置/用量摘要或数据库副本。记录选择预算为 20 MiB，
最终 ZIP 上限为 25 MiB。`complete` 只表示对可用来源未发现采集损失，不承诺完整历史
覆盖，也不证明找到了根因。

[原生诊断控制](../../../apps/desktop/src/diagnostics_ui.rs#L152)必须在 Python 引擎或
React 树不可用时仍可使用。导出与清理互斥，日志写入可继续。完全无法启动的原生程序
不能依靠自身导出。

## 验证

使用临时数据根目录及外部项目库、fake 凭据存储/client 和同步屏障，不读取真实书籍或
调用付费模型/解析服务。覆盖根目录隔离、不支持的目录库拒绝、当前格式导入且启动不做
发现、并行项目、同项目互斥、上下文身份、重复投递、线程分配失败、pending/draining
退出、无重复计费的暂停/续跑、新模式拒绝及诊断隐私/故障路径。

安装完整 Python 开发工作区后：

```bash
uv run --no-sync pytest -q -n auto --dist loadgroup apps/desktop/backend/tests
uv run --no-sync pytest -q -n auto packages/core/tests/test_architecture_boundaries.py packages/core/tests/test_orchestrator_contract.py packages/core/tests/test_storage_injection.py
uv run --no-sync ruff check apps/desktop/backend
uv run --no-sync ruff format --check apps/desktop/backend
git diff --check
```

状态、锁和恢复变更还需完整 Python 回归集及受影响的共享 backend 测试。
原生变更运行 Rust 测试；共享 UI 变更按[前端开发](frontend.md)验证两端。
诊断隐私测试共用 [Desktop 夹具](../../../apps/desktop/diagnostic-fixtures.json#L1)。
浏览器 IPC mock 不能验证发行包的系统对话框、托盘、进程所有权或 OS 安装行为；
各支持目标必须分别验收，缺少的集成服务应单独说明。

## 跨平台样式走查

各发行包使用不同的 WebView 引擎：Windows 为 WebView2（Evergreen，跟随当前
Chromium），macOS 为 WKWebView（随系统分发，按 Safari 15.4 能力档评估），Linux 为
WebKitGTK 4.1（随发行版提供，Ubuntu 22.04 与 Debian 12 为 2.36）。CI 已通过可选的
`web-webkit` Playwright 项目覆盖 WebKit 引擎族（见 [Web 开发](web.md)）；真实
WebView 行为仍需在打包后或大幅样式改动后，于各支持系统人工走查，窗口约
1280×800 与 1920×1080 两档：

- [ ] 主布局铺满窗口、不露出底色，resize／最大化后仍正确。
- [ ] Windows 与 Linux 上拖动标题栏可移动窗口、双击可最大化，最小化、最大化／还原和
  关闭键正常；macOS 显示原生标题栏，不绘制窗口按键。
- [ ] Dialog 遮罩保留 2px 模糊，内容垂直居中，超高内容在最大高度内滚动。
- [ ] 原生 `<dialog>` 表单（如创建项目、添加术语）可正常打开，Esc／取消不丢失状态，
  关闭后焦点返还。
- [ ] checkbox／radio 自绘外观（选中、禁用）在明暗两套主题下正常。
- [ ] 焦点环仅在键盘聚焦时出现（`:focus-visible`）。
- [ ] 原生控件配色跟随明暗主题（`color-scheme`）。
- [ ] 开启 `prefers-reduced-motion` 后，占位动画停止。
- [ ] Select 弹层不超出窗口边缘。

平台附加项：

- Windows／WebView2：控制台无 CSP 违规，125%／150% 系统缩放下布局不错位。窗口先在
  Acrylic 背景上启动，再切换到不透明的主题画布，期间没有白屏闪烁。
- macOS／WKWebView：disclosure 折叠箭头正常旋转。
- Linux／WebKitGTK：首批请求成功（超时／中止路径必须在该引擎族上可用）；dialog
  遮罩仍有模糊——退化为纯色说明构建产物丢失了 `-webkit-backdrop-filter` 前缀；
  WebKit 专属的 disclosure 标记保持隐藏。

## 打包冒烟检查

每次发行对各 OS 安装包（NSIS `.exe`、`.dmg`、AppImage，经 `pnpm desktop:build`
构建）执行一次；构建本身见[发行](releasing.md)。

1. 安装包可启动，首屏显示 runtime 占位，而非白屏。
2. 引擎就绪后，在打包环境快速过一遍通用样式走查：字体、视口布局、窗口按键、dialog、主题切换。
3. 首批网络请求成功（登录、项目列表）；断网时 UI 提示请求超时，而不是挂死。
4. 原生能力样式正常：诊断页复制按钮给出成功／失败提示，拖放文件显示高亮环，
   导出打开原生保存对话框。
5. 未配置发行签名时，更新面板显示手动模式，而不是报错。
6. 控制台与诊断无 CSP 违规、无 `frontend_render_failed` 事件。
