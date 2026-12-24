# 前端开发

Web 与 Desktop 挂载同一套共享界面 `@wenyi/ui`，各自提供平台服务。本页是这套界面的契约：
包边界、外壳与路由、数据加载、错误、弹窗、样式、本地化、无障碍，以及两端都要通过的检查。
宿主启动见 [Web 开发](web.md)和 [Desktop 开发](desktop.md)；令牌取值见[设计令牌](design-tokens.md)。

## 共享包与宿主

应用本身位于 `packages/ui/src`。`apps/web/src` 与 `apps/desktop/frontend/src` 是宿主：
各自配置平台服务、创建 `QueryClient`、导入 `@wenyi/ui/styles.css`、调用 `initTheme()`，
再渲染 `DocumentLanguage` 和 `App`。宿主只导入
[`packages/ui/package.json`](../../../packages/ui/package.json) 中 `exports` 列出的子路径，
例如 `./app`、`./platform`、`./primitives`、`./settings`、`./connections`、`./theme` 和 `./i18n`。

该包只依赖 React、React Query 和 `@wenyi/shared-schema`，不使用工具类 CSS 框架、组件库、
路由库或图标库；图标由 `UiIcon` 绘制。包内结构：

| 目录 | 内容 |
| --- | --- |
| `App.tsx` | 只做注册：外壳布局、路由切换、弹窗和进度订阅 |
| `components/<Name>/` | 每个控件一个目录：`<Name>.tsx` 及其导入的样式表 |
| `pages/<View>/` | 六个项目视图和全局设置页 |
| `hooks/` | 跨控件复用的逻辑：数据、路由、进度、主题、悬停意图 |
| `model/` | 由共享 schema 派生的页面类型，以及纯派生函数和格式化 |
| `api/`、`lib/` | HTTP 客户端、请求超时与错误解码 |
| `i18n/`、`styles/`、`platform/` | 消息目录、全局样式表和宿主契约 |

一个控件只做一件事；出现第二项职责时拆成新控件或 hook。进度、耗时、diff、布局几何等计算
写成可导出的纯函数，并在旁边配 Vitest 用例；行为状态由 React 状态驱动，通过 `data-*`
或 ARIA 属性暴露给 CSS。

### 平台契约

宿主在渲染前调用一次 `configurePlatform()`；未调用时 `platform()` 直接抛错，不存在隐式的
浏览器回退。[契约](../../../packages/ui/src/platform/contracts.ts)包括：

- **传输**：`request`、`download`（原生宿主返回保存路径，取消选择器时返回 null）、
  `apiBase` 和 `setAuthToken`。
- **进度**：`connectProgress`、`authenticateProgress` 和 `progressInterval`，后者根据
  socket 是否连接决定轮询间隔。
- **前后台**：窗口是否在前台。Desktop 会报告窗口隐藏，后台刷新随之停止，回到前台时再对账。
- **偏好**：`wenyi.locale`、`wenyi.lastProject`、`wenyi.theme` 和 `wenyi.pref.<name>`，
  只保存展示选项，绝不保存凭据或项目数据。
- **源文件拖放**：`bindSourceDrop` 把文件拖放接到创建项目区域。
- **可选能力**：原生功能。Web 宿主不提供任何可选能力。

| 能力 | Desktop 提供 | 共享 UI 显示 |
| --- | --- | --- |
| `window` | Windows 与 Linux 上的无边框窗口按键 | 标题栏与窗口按键 |
| `library` | 文件夹选择器、位置检查、项目导入 | 创建弹窗中的文件夹选择和**导入已有项目** |
| `generalSettings` | 界面缩放与通知设置行 | “通用”设置分区中的附加行 |
| `credentials` | 凭据库字段与连接卡片 | 用 Desktop 连接卡片代替环境变量名称 |
| `externalCredentials` | MinerU 密钥行 | PDF 分区中的一行 |
| `plugins` | BabelDOC 插件面板与许可证 | PDF 分区中的第二张卡片 |
| `diagnostics`、`updates` | 诊断与“关于”面板、渲染失败钩子 | 各自的设置分区；失败界面上的导出按键 |
| `saveExport` | 导出入队前的保存选择器 | 浏览器下载改为**生成并保存…** |

共享代码不得导入任一应用或 `@tauri-apps/*`，不得探查原生全局变量，也不得直接调用 `fetch`、
`new WebSocket`、`localStorage` 或 `sessionStorage`。能力缺失时不渲染对应控件，而不是显示
失效或禁用的控件。Web 构建产物不得包含原生启动、IPC 或凭据代码。接口变更时，后端 schema、
`@wenyi/shared-schema`（`pnpm gen:schema`、`pnpm check:schema`）、`model/types.ts` 与
`api/client.ts` 同步修改。

## 外壳与路由

外壳由 [`App.tsx`](../../../packages/ui/src/App.tsx) 绘制：

- **标题栏**：`AppTitlebar`（徽标、字标与拖动区）和 `WindowControls`。只有存在
  `capabilities.window` 时才渲染，因此 Web 与 macOS 没有这条标题栏。
- **侧栏**：项目行带状态色图标和 `⋯` 菜单（**导出**、**配置**、**删除**），列表末尾是
  **创建项目**，底部是**设置**。有项目运行时列表每 5 秒轮询一次；文件夹不可用的项目行
  变暗且不能打开。
- **项目纸**：`ProjectBar`（项目身份、带阶段详情和任务操作的状态键、底边的三阶段进度条、
  `ViewSwitch` 标签）下方显示一个视图。没有任何项目时显示 `NoProjectView`。

同一时间只挂载当前视图，并以项目 ID 作为 key，切换项目时各视图重新开始。URL 不含项目 ID：
当前选择保存在 `wenyi.lastProject` 偏好中，并与项目列表对账。

| Hash | 视图 |
| --- | --- |
| `#/overview` | 用量、运行耗时与模型调用；也是未知 hash 的回退 |
| `#/workbench/:ci` | 第 `ci` 章的连续阅读器（章节索引可省略） |
| `#/library/:tab` | `terms`（默认）、`style` 或 `summary` |
| `#/export` | 导出表单与历史 |
| `#/events` | 事件日志 |
| `#/config` | 项目配置 |
| `#/settings/:section` | 一个全局设置分区；`#/settings` 打开“通用” |

[`useRoute.ts`](../../../packages/ui/src/hooks/useRoute.ts) 负责解析和生成这些 hash，并兼容旧
地址（`#/glossary`、`#/style`、`#/review`、`#/proofreading/:ci`、`#/contents`、
`#/library/synopsis`）。新增视图时，同时扩展 `ViewName`、解析器、`ViewSwitch` 标签（项目视图）、
`App.tsx` 中的切换和 `useDocumentTitle` 中的窗口标题。

总览随外壳一起打包；其他视图（包括设置）都是 `lazy()` 导入。在项目纸的错误边界内，
`Suspense` 只包住视图，不包住项目条。其占位是带 `aria-busy="true"` 的空 `.view`，代码块加载
期间标题栏、侧栏、项目条和获得焦点的标签保持不动。不要在外壳之上添加 `Suspense`。

### 全局设置

点击侧栏底部的**设置**后，项目侧栏换成 `SettingsSidebar`，其**返回**键回到上次的项目路由。
分区列表、顺序和图标定义在 [`sections.ts`](../../../packages/ui/src/components/SettingsSidebar/sections.ts)：

| 分区 | 内容 |
| --- | --- |
| `general` | 界面语言、主题、宿主设置行和导出默认值 |
| `providers` | 模型与接口 |
| `defaults` | 各阶段模型 |
| `workflow` | 翻译流程开关与审校修订轮数 |
| `pdf` | PDF 解析后端；宿主提供时还有 MinerU 密钥和 BabelDOC 插件 |
| `advanced` | 全局 YAML 编辑器 |
| `diagnostics`、`updates` | 宿主分区，只在存在对应能力时列出 |

`#/settings/mineru` 与 `#/settings/plugins` 打开 `pdf`；未知分区或宿主不提供的分区打开
`general`。`SettingsView` 把每个分区渲染为一个 `settings-group`，隐藏而不卸载非当前分区，
因此切换分区时表单状态不会丢失。页面 `h1` 是分区名，因此首张卡片的整个头部隐藏，后续卡片的
标题作为小标题。

所有分区（包括宿主面板）都用
[`SettingsSection.tsx`](../../../packages/ui/src/pages/Settings/SettingsSection.tsx) 搭建：一组设置
一张卡片，一项设置一行，左侧是名称、实时值或限制，右侧是控件，按钮使用小尺寸。刷新、版本号和
操作放在所属的行内，不放进首张卡片的头部。进度、确认和失败信息以整行宽度显示在该行下方。

页面上的 API 密钥统一使用 Desktop 的
[`KeyEntry`](../../../apps/desktop/frontend/src/KeyEntry.tsx)。只有按回车或点击提交键才写入，输入
过程中和离开输入框时都不写入。密钥未能保存时留在输入框中并显示原因，可以直接重新提交；已输入但
未保存的密钥会阻止安装更新。已保存的密钥只显示“已配置”；保存、移除或取消后，焦点回到该密钥所在的行。

表单控件与“高级”中的 YAML 编辑器是两份独立草稿，各自[自动保存](#自动保存)；
其中一份未保存时另一份被锁定，表单中会显示指向“高级”的提示。连接在其弹窗中保存。

## 数据加载

用 [`useAsync.ts`](../../../packages/ui/src/hooks/useAsync.ts) 中的
`useAsync(key, loader, { enabled, refetchInterval })` 读取服务端数据。loader 会收到中止信号。
`loading` 只在该 key 首次返回前为真；刷新时数据保留在屏幕上，同时 `fetching` 为真。
宿主设置 5 秒 stale time、重试一次、聚焦时不重新请求。

查询 key 依次写主题、项目和细节：`["projects"]`、`["project", pid]`、`["workflow", pid]`、
`["stats", pid]`、`["chapters", pid]`、`["chapter-window", pid, ci, …]`、
`["segment-history", pid, ci, si]`、`["terms", pid, …]`、`["conflicts", pid]`、
`["analysis", pid]`、`["exports", pid]`、`["events", pid, …]`、`["review-runs", pid]`、
`["chapter-issues", pid, ci]` 和 `["config", pid]`；全局读取使用 `["global-config"]`、
`["capabilities"]` 和 `["templates"]`。写入后用 `useInvalidate()`（按前缀匹配）精确刷新受影响
的 key。不得把一个项目的数据、进度或可编辑状态显示在另一个项目下；删除项目时清除它的缓存。

### 实时进度

`App` 为当前项目挂载一个 `ProgressSubscription`。只有它把 socket 帧转换为刷新，也只有它负责
运行期间的轮询：

- 运行期间，以 `platform().progressInterval(connected, fallback)` 轮询项目、工作流和章节。
- 批次帧每 500 ms 合并为一次刷新；state、final、error 帧、重新连接和运行结束会立即刷新全部主题。
- 忽略其他项目的帧；属于客户端尚未读到的运行的帧，先重新读取项目和工作流。
- 首次连接时，socket 快照只与已完成的 HTTP 读取比较，从不替换它们。
- 静默 60 秒即关闭并重连 socket。窗口在后台时保留订阅但跳过刷新，等宿主报告回到前台。

实时帧缓存在 `["progress", pid]`，通过 `useLiveProgress` 读取。不要为运行状态另开 socket 或
轮询循环；帧中不会重复的值使用 `useProgressInterval`。

`useWorkflow(pid)` 把已保存的工作流与实时帧合成为三个阶段、当前步骤、运行错误和 `busy`。
它只读，任何组件都可以调用。`busy` 时，后端会以 `project_busy` 拒绝的写入都要禁用或说明
原因：段落与标题编辑、术语修改、风格与概要编辑、项目配置、审校运行和删除。阅读、复制和导出
仍然可用。`useTaskControl(pid)` 是状态键与总览任务键共用的唯一开始、暂停、恢复控制。

### 自动保存

编辑没有保存按钮。每个可编辑的值都经过
[`useAutosave.ts`](../../../packages/ui/src/hooks/useAutosave.ts) 中的 `useAutosave`，由
`AutosaveNote` 显示状态、失败和冲突。只有弹窗保留确认键。

| `pause` | 用于 | 保存时机 |
| --- | --- | --- |
| `0` | 开关、下拉等表单控件 | 立即 |
| `PROSE_PAUSE_MS`（5 秒） | 译文、风格与概要 | 停止输入后、离开输入框时、按 Ctrl/⌘+Enter 时 |
| `null` | YAML 与章节标题 | 离开输入框时；标题也可按 Enter 保存 |

文字的停顿时间不宜缩短：后端会为每次保存的段落新增一个修订和一条事件。

- 离开输入框、关闭编辑器或切换视图都会保存。编辑器关闭后，进行中的写入仍会完成，并继续保存
  期间输入的内容；同一个值的写入从不重叠。
- 保存失败或冲突时草稿处于 `held` 状态：保留到下次打开，直到用户重试、选择或放弃；编辑器已
  关闭时用 toast 告知。用 `useHeldDraft` 标出这类草稿的位置。`project_busy` 拒绝会自动重试。
- 草稿只在本次会话的内存中，不写入浏览器存储。`useUnsavedGuard` 在窗口关闭前询问，删除项目时
  调用 `forgetDrafts`。
- `saved` 只是占位值时传入 `loaded: false`，避免把保留的草稿与它比较。

### 并发编辑

| 写入 | 保护 | 冲突时 |
| --- | --- | --- |
| 段落译文 | `expected_target`；`null`（未翻译）与 `""` 不同 | 保留草稿，让用户选择最新译文或保留草稿 |
| 章节标题 | `expected_title_translated` | 保留草稿，让用户选择最新标题或保留草稿 |
| 全局设置 | `revision`（`settings_conflict`） | 重新加载，叠加改动的字段后再次保存；双方改了同一字段或 YAML 时询问用户 |
| 项目配置 | 服务端无保护；与上次读取的值比较 | 与全局设置相同 |
| 风格与概要 | 保存前重新读取，只改动编辑过的字段；同一项目的写入排队进行 | 保留草稿，让用户选择最新内容或保留草稿 |

不得静默覆盖其他写入者的修改。

## 错误与提示

- 所有失败都用 [`error-codes.ts`](../../../packages/ui/src/lib/error-codes.ts) 中的
  `errorMessage(error, t)` 转成文字：已知 API 错误码使用界面自己的措辞，未知错误码保留服务端
  消息。不得渲染原始对象或 traceback。
- 读取失败用 `ErrorNotice`（`role="alert"`，可带重试）显示在失败的区域内，与仍持有的数据并列。
- 由 `Button` 发起的写入期间设置其 `busy`。写入失败时保留用户输入以便重试；成功后刷新受影响的
  查询。
- `toast.success`、`toast.info`、`toast.warning`、`toast.error` 送入窗口底部唯一的
  `ToastHost`，分别显示 1、5、10、10 秒。toast 只是内联错误的补充，不能代替表单需要的内联错误。
- `SheetErrorBoundary` 把渲染失败（包括代码块加载失败）限制在项目纸内，标题栏和侧栏照常可用。
  它在切换视图或项目时重置，并提供**重新加载**，因为 React 会缓存失败的懒加载。它调用
  `diagnostics.reportRenderFailure()`，不传错误文字；宿主提供诊断导出时一并显示。设置页中的
  宿主分区有各自的边界。普通重试不调用 `location.reload()`。

## 连续章节阅读

校阅工作台通过 [`useChapterWindows.ts`](../../../packages/ui/src/hooks/useChapterWindows.ts)
按 32 段一块读取章节。只读取并挂载视口附近的块；连续未挂载的块合并为一个按实测或估算高度
撑开的占位，因此滚动条始终覆盖整章；上方块加载时，以视口顶部第一段为锚点保持正文不动。
离开视口 30 秒的块会从缓存中移除。

原文每块只读一次。运行期间，译文通过按修订号条件更新的接口（每次最多 256 段）每 3 秒刷新，
运行结束和窗口回到前台时再刷新一次。只有缓存段落仍是补丁中的上一修订号时才应用补丁。
准备完成前，阅读器显示解析后的原文块，与已保存的块分开缓存。

审校定位会读取该段所在的块，滚动到该段并聚焦；hash 只标明章节。段落以项目的源语言和目标
语言标注 `lang`，而不是界面语言，并通过 `data-reader-text` 允许选择。浏览器查找和全选无法覆盖
未挂载的段落。打开的草稿与缓存分开保存，展开的段落和跳转目标所在的块保持挂载。

## 弹窗、浮层与焦点

[`Dialog`](../../../packages/ui/src/components/Dialog/Dialog.tsx) 封装用 `showModal()` 打开的
原生 `<dialog>`：

- 必须提供标题，可选描述、页脚和宽度。
- `initialFocus` 指定首个聚焦的控件。关闭时焦点回到打开弹窗的控件；该控件已不存在时
  （例如已删除项目的行）改用 `returnFocus()`。
- 写入期间用 `closeDisabled` 保持弹窗打开：关闭键、Esc 和点击遮罩都不起作用。
- 正文在最大高度内滚动，页脚始终可达。遮罩使用 2px 模糊。

`Select` 自绘 listbox，并 portal 到最近的 `<dialog>`（弹窗外则为 body），以便显示在模态的
top layer 之上。悬浮面板、菜单和悬停浮层按 Esc 关闭并归还焦点。`useHoverIntent` 为悬停浮层
提供 160 ms 宽限，指针穿过按键与浮层之间的间隙时不会闪烁。

## 样式

样式是纯 CSS，按以下顺序分四层加载：

1. [`tokens.css`](../../../packages/ui/src/styles/tokens.css) 定义所有取值，见[设计令牌](design-tokens.md)。
2. `base.css`：重置、外壳几何、焦点策略、自绘复选框与单选框、滚动条和选择规则。
3. `ui.css`：共享配方，包括 `.button` 及其变体、`.icon-button`、`.link`、`.input`、`.textarea`、
   `.card`、`.ov-usage` 卡片族、`.badge`、`.tabs`、`.table`、`.progress`、`.disclosure`、
   `.dialog`、`.notice`、`.empty-state`、`.toast`、`.view` 框架和 `.bevel`。
4. 组件样式表与组件放在一起，只由该组件导入。Desktop 专属面板使用
   `apps/desktop/frontend/src/desktop.css`，同样读取令牌。

规则：

- 使用易读的块、元素、修饰符命名（`.project-status__tip`、`.button--sm`），沿用组件已有前缀。
  不添加工具类，也不建立集中式 `App.css`。
- 状态用由 React 状态设置的 `aria-*` 和 `data-*` 属性表达，不依赖拖动时会冻结的 `:hover`
  这类纯 CSS 状态。
- 颜色、圆角、阴影、尺寸和时长都读取令牌。内联 `style` 只用于运行时数值：进度宽度、
  计算出的位置和弹窗宽度。
- 每个视图根节点都是 `.view`：铺满项目条下方区域，自身不滚动，并作为悬浮层的定位容器。
  内容在 `.view-scroll`（文档流滚动）或 `.view-fill`（卡片内部滚动）中滚动。带悬浮工具键的
  视图加 `.view--tools`，两侧保留 `--tool-gutter`。
- 凸起按键加 `.bevel` 获得 1px 顶部高光，用 `--bevel-alpha` 和 `--bevel-color` 调节；会切换
  状态的按键常驻该类、静息时 alpha 为 0，避免高光突然出现。
- 品牌墨色与亮黄只用于焦点环、文本选区、当前激活指示和强调徽章，其余界面保持中性色。
- 指针聚焦保持安静；键盘聚焦在控件自身阴影上叠加 1px `--focus-ring`。
- 文本选择需显式开启。输入框、文本域、`[data-reader-text]`、`[data-selectable]` 和告警可选；
  用户需要复制的其他值加 `data-selectable`。
- 有动画的样式表都要在 `prefers-reduced-motion: reduce` 下停止动画和过渡。

### 主题

[`useTheme.ts`](../../../packages/ui/src/hooks/useTheme.ts) 把 `light`（默认）、`dark` 或
`system` 保存在 `wenyi.theme`，并切换 `<html>` 上的 `.dark` 与 `color-scheme`；`system` 跟随
`prefers-color-scheme`。每个宿主的 `index.html` 在首帧前用内联脚本重复这一判断，并把画布涂成
`#f8f8f8` 或 `#161616`。这两个颜色、`useTheme` 中的窗口底色与 `--background` 必须保持一致。
存在 `capabilities.window` 时，主题还会设置原生窗口底色，改变窗口大小时不会露出其他颜色。
半透明的 Desktop 窗口以透明画布（`.booting`）启动，外壳首帧之后由 `revealThemeShell()` 移除。
原生一侧见 [Desktop 窗口](desktop.md#窗口外观)。

## 本地化

消息位于 `packages/ui/src/i18n/locales/en/<area>.ts`，`zh-CN/` 下有同名模块。区域包括 `shell`、
`overview`、`eventLog`、`workbench`、`library`、`exportView`、`projectConfig` 和
`globalSettings`，每个 key 都以区域名开头。`legacy.ts` 保存仍在使用的旧 key（错误码、后端阶段
标签、状态、操作名）；含义相同时复用，新 key 一律加到对应区域。

- 每个渲染文字的组件都调用 `useI18n()`，并在渲染时翻译；React 之外的代码使用 `translate()`。
  不要在导入时翻译模块级常量。
- `aria-label` 和 title 同样要翻译。两种语言的插值名称保持一致。
- 次要小字只写标题和控件没有表达的内容：限制、后果、原因或实时数值。不要复述标签，也不要注明
  取值的作用范围。
- 界面语言与书籍语言无关。用户内容、后端标识符和服务端消息按原样显示。
- Desktop 专属面板使用宿主目录 `apps/desktop/frontend/src/i18n.ts`。

`catalog.test.ts` 检查前缀、重复 key、缺失翻译和插值名称。新增语言见
[本地化说明](../../../packages/ui/src/i18n/README.md)。

## 无障碍

- 使用语义结构：标题栏 `header`、带标签的侧栏导航、唯一的 `main` 项目纸，以及有意义的标题层级。
- `ViewSwitch` 及其他标签组使用 `role="tablist"`/`"tab"`、`aria-selected` 和 roving tab stop，
  方向键在标签间移动。
- 悬浮工具键放在带标签的 `role="toolbar"` 中。只有图标的按键同时提供 `aria-label` 和一致的 `title`。
- 进度与加载区域使用 `role="status"`（加载中加 `aria-busy`）；失败使用 `role="alert"`。
- 测试按角色与可访问名称定位控件，按 `aria-*` 或 `data-*` 属性判断状态，不依赖类名或 DOM 嵌套。

## 两端验证

使用 Node 26 LTS 和仓库根目录 [`package.json`](../../../package.json) 中 `packageManager` 固定的
pnpm 9。Node 26 不再附带 Corepack，运行 `pnpm install --frozen-lockfile` 前需另行安装 pnpm。
缺少 Playwright Chromium 时运行 `pnpm -C apps/web exec playwright install chromium`。两个应用使用
TypeScript 7 做类型检查；仓库根目录和 `packages/ui` 保持 TypeScript 5，因为 `openapi-typescript`
与源码检查依赖它的编译器 API。

在仓库根目录执行：

```bash
pnpm -C packages/ui typecheck
pnpm -C packages/ui test
pnpm -C apps/web typecheck
pnpm -C apps/desktop/frontend typecheck
pnpm -C apps/web build
pnpm -C apps/desktop/frontend build
pnpm test:frontend-boundaries
pnpm -C apps/web test:e2e
pnpm -C apps/desktop/frontend test:e2e
pnpm check:tokens
git diff --check
```

`pnpm -C packages/ui test` 在 jsdom 下运行 Vitest 单元测试。两端构建必须先于
`pnpm test:frontend-boundaries`：[边界检查](../../../packages/ui/tests)同时检查源码和构建产物，
其中包括每个生产 JavaScript chunk 不超过 500 kB 的规则；超出时拆分 chunk，不要调高上限。
范围明确的改动运行受影响的 E2E 用例；外壳或路由改动运行两端的完整套件。Playwright 配置在
4173（Web）和 4174（Desktop）端口启动 Vite。Desktop 套件模拟原生 IPC，不启动 Tauri。
`PLAYWRIGHT_CHROMIUM_EXECUTABLE` 指定已安装的浏览器，`PLAYWRIGHT_WORKERS` 设置并发，
`PLAYWRIGHT_PERF=1` 加入性能项目。

对每个受影响的视图检查：

- 写入失败后表单仍在、可以重试；关闭弹窗后焦点回到打开它的控件。
- 运行期间被拒绝的写入已禁用或说明原因，阅读与导出仍然可用。
- 切换项目时不会显示上一个项目的数据，后台刷新不会清空内容。
- 中英文、浅色与深色主题、键盘操作和减少动态效果都正常。
- Desktop 只在存在 `capabilities.window` 时显示标题栏和窗口按键；Web 两者都不显示。

浏览器检查不能证明原生 WebView 行为、系统对话框或打包后的平台验收，见
[Desktop 开发](desktop.md#跨平台样式走查)。
