<!-- 本页由 scripts/style/tokens.mjs 从 packages/ui/src/styles/tokens.css 生成。
重新生成请运行 pnpm gen:tokens，请勿手改。 -->

# 设计令牌

共享 UI 中的每个颜色、长度、阴影和时长都是 `packages/ui/src/styles/tokens.css` 里的 CSS 自定义属性。
`base.css`、`ui.css` 配方和各组件样式表只读取这些变量，不写字面值。
亮色取值位于 `:root`；`<html>` 上的 `.dark` 类覆盖其中一部分，组件通过所读取的令牌随主题切换。
本页由该文件生成，两者不一致时 `pnpm check:tokens` 会失败。样式的分层与命名见
[前端开发](frontend.md#样式)。

## 主题通道

基础色板以裸 OKLCH 通道（明度、彩度、色相，可带 `/ alpha`）保存，样式表可写成
`oklch(var(--card))` 或自行附加透明度。状态色按底色、前景、描边三件一组；图表用
`chart-1` 至 `chart-6` 填充，轨道为 `chart-track`。暗色色板在较低明度下提高彩度，
使各色相的感知亮度一致。引用其他令牌的值按解析结果列出。

| 变量 | 亮色 | 暗色 |
| --- | --- | --- |
| `--background` | `oklch(0.9795 0 0)` | `oklch(0.1999 0 0)` |
| `--foreground` | `oklch(0.1405 0.0044 285.82)` | `oklch(0.7982 0 0)` |
| `--card` | `oklch(1 0 0)` | `oklch(0.2354 0 0)` |
| `--card-foreground` | `oklch(0.1405 0.0044 285.82)` | `oklch(0.7982 0 0)` |
| `--card-hover` | `oklch(0.972 0 0)` | `oklch(0.296 0 0)` |
| `--card-pressed` | `oklch(1 0 0)` | `oklch(0.2354 0 0)` |
| `--popover` | `oklch(1 0 0)` | `oklch(0.277 0 0)` |
| `--popover-foreground` | `oklch(0.1405 0.0044 285.82)` | `oklch(0.7982 0 0)` |
| `--primary` | `oklch(0.2103 0.0059 285.88)` | `oklch(0.861 0 0)` |
| `--primary-foreground` | `oklch(0.9848 0 0)` | `oklch(0.2156 0 0)` |
| `--primary-hover` | `oklch(0.305 0.0059 285.88)` | `oklch(0.78 0 0)` |
| `--primary-pressed` | `oklch(0.2103 0.0059 285.88)` | `oklch(0.72 0 0)` |
| `--secondary` | `oklch(0.9676 0.0013 286.38)` | `oklch(0.277 0 0)` |
| `--secondary-foreground` | `oklch(0.2103 0.0059 285.88)` | `oklch(0.7982 0 0)` |
| `--secondary-hover` | `oklch(0.953 0.0013 286.38)` | `oklch(0.33 0 0)` |
| `--secondary-pressed` | `oklch(0.9676 0.0013 286.38)` | `oklch(0.277 0 0)` |
| `--muted` | `oklch(0.9676 0.0013 286.38)` | `oklch(0.277 0 0)` |
| `--muted-foreground` | `oklch(0.5441 0.0137 285.94)` | `oklch(0.6409 0 0)` |
| `--ink` | `oklch(0.16 0 0)` | `oklch(1 0 0)` |
| `--hover` | `oklch(0.16 0 0 / 0.05)` | `oklch(1 0 0 / 0.08)` |
| `--selected` | `oklch(0.16 0 0 / 0.08)` | `oklch(1 0 0 / 0.12)` |
| `--surface` | `oklch(0.16 0 0 / 0.03)` | `oklch(1 0 0 / 0.03)` |
| `--accent` | `oklch(0.972 0 0)` | `oklch(0.296 0 0)` |
| `--accent-foreground` | `oklch(0.2103 0.0059 285.88)` | `oklch(0.7982 0 0)` |
| `--text-placeholder` | `oklch(0.16 0 0 / 0.65)` | `oklch(1 0 0 / 0.3)` |
| `--destructive` | `oklch(0.5347 0.2078 25.33)` | `oklch(0.59 0.19 16.9)` |
| `--destructive-foreground` | `oklch(0.9848 0 0)` | 同亮色 |
| `--warning` | `oklch(0.5542 0.1447 49.16)` | `oklch(0.582 0.147 46.71)` |
| `--warning-foreground` | `oklch(0.9848 0 0)` | 同亮色 |
| `--warning-text` | `oklch(0.5542 0.1447 49.16)` | `oklch(0.7984 0.1424 77.38)` |
| `--info` | `oklch(0.5061 0.1156 240.36)` | `oklch(0.438 0.0988 240.83)` |
| `--info-foreground` | `oklch(0.9848 0 0)` | 同亮色 |
| `--status-success` | `oklch(0.9836 0.0162 155.55)` | `oklch(0.293 0.055 167)` |
| `--status-success-foreground` | `oklch(0.5248 0.1373 149.83)` | `oklch(0.695 0.133 166)` |
| `--status-success-border` | `oklch(0.9246 0.0811 155.98)` | `oklch(0.414 0.078 166.6)` |
| `--status-warning` | `oklch(0.9866 0.0218 95.28)` | `oklch(0.302 0.055 78)` |
| `--status-warning-foreground` | `oklch(0.5407 0.1186 65.54)` | `oklch(0.714 0.136 81)` |
| `--status-warning-border` | `oklch(0.9089 0.1116 91.59)` | `oklch(0.424 0.081 77.8)` |
| `--status-danger` | `oklch(0.9678 0.0142 17.4)` | `oklch(0.306 0.06 15)` |
| `--status-danger-foreground` | `oklch(0.5314 0.1989 27.39)` | `oklch(0.73 0.155 15)` |
| `--status-danger-border` | `oklch(0.8513 0.0746 18.73)` | `oklch(0.44 0.12 15)` |
| `--status-info` | `oklch(0.9716 0.0136 255.03)` | `oklch(0.299 0.06 248.5)` |
| `--status-info-foreground` | `oklch(0.484 0.178 260.15)` | `oklch(0.71 0.147 248)` |
| `--status-info-border` | `oklch(0.8605 0.0668 255.25)` | `oklch(0.421 0.105 248.6)` |
| `--chart-track` | `oklch(0.88 0 0)` | `oklch(0.3211 0 0)` |
| `--chart-1` | `oklch(0.6398 0.1014 230.38)` | `oklch(0.64 0.118 230)` |
| `--chart-2` | `oklch(0.6532 0.1646 70.11)` | `oklch(0.65 0.124 81)` |
| `--chart-3` | `oklch(0.5875 0.1388 241.95)` | `oklch(0.649 0.178 252)` |
| `--chart-4` | `oklch(0.6453 0.0198 252.85)` | `oklch(0.6371 0.0273 258.37)` |
| `--chart-5` | `oklch(0.6265 0.123 182.48)` | `oklch(0.631 0.107 178)` |
| `--chart-6` | `oklch(0.5547 0.0407 257.44)` | `oklch(0.649 0.103 267)` |
| `--border` | `oklch(0.9197 0.004 286.32)` | `oklch(0.3171 0 0)` |
| `--border-subtle` | `oklch(0.16 0 0 / 0.055)` | `oklch(1 0 0 / 0.065)` |
| `--input` | `oklch(0.6459 0.004 286.32)` | `oklch(0.2967 0 0)` |
| `--ring` | `oklch(0.2103 0.0059 285.88)` | `oklch(0.683 0 0)` |

## 主题点缀色

墨色与亮黄两种品牌色只作少量点缀：键盘焦点环、文本选区、当前激活指示（侧栏当前行、
激活的 tab、定位条上的当前章节）和强调徽章。暗色主题把墨色换成亮黄，保证这些标记可读。

| 变量 | 亮色 | 暗色 |
| --- | --- | --- |
| `--theme-ink` | `#011e3a` | `#fcf0b1` |
| `--theme-glow` | `#fcf0b1` | 同亮色 |
| `--theme-glow-wash` | `color-mix(in oklab, var(--theme-glow) 40%, white)` | 同亮色 |
| `--theme-glow-edge` | `color-mix(in oklab, var(--theme-ink) 16%, var(--theme-glow))` | 同亮色 |
| `--theme-ink-soft` | `color-mix(in oklab, var(--theme-ink) 68%, white)` | 同亮色 |
| `--theme-ink-edge` | `color-mix(in oklab, var(--theme-ink) 24%, white)` | 同亮色 |
| `--selection-background` | `var(--theme-glow)` | 同亮色 |
| `--selection-foreground` | `var(--theme-ink)` | `#011e3a` |

## 语义色

组件 CSS 使用这些名称而不是通道：表面、文字、线条、状态底色/文字/描边和图表序列。
它们大多映射到通道，因此会随主题自动切换。

| 变量 | 亮色 | 暗色 |
| --- | --- | --- |
| `--surface-canvas` | `oklch(var(--background))` | 同亮色 |
| `--surface-card` | `oklch(var(--card))` | 同亮色 |
| `--surface-popover` | `oklch(var(--popover))` | 同亮色 |
| `--surface-well` | `oklch(var(--muted))` | 同亮色 |
| `--surface-quiet` | `oklch(var(--surface))` | 同亮色 |
| `--surface-hover` | `oklch(var(--hover))` | 同亮色 |
| `--surface-selected` | `oklch(var(--selected))` | 同亮色 |
| `--surface-key` | `oklch(var(--card))` | 同亮色 |
| `--surface-key-hover` | `oklch(var(--card-hover))` | 同亮色 |
| `--surface-key-pressed` | `oklch(var(--card-pressed))` | 同亮色 |
| `--surface-key-secondary` | `oklch(var(--secondary))` | 同亮色 |
| `--surface-key-secondary-hover` | `oklch(var(--secondary-hover))` | 同亮色 |
| `--surface-overlay` | `oklch(0 0 0 / 0.5)` | 同亮色 |
| `--text-primary` | `oklch(var(--foreground))` | 同亮色 |
| `--text-secondary` | `oklch(var(--muted-foreground))` | 同亮色 |
| `--text-faint` | `oklch(var(--text-placeholder))` | 同亮色 |
| `--text-inverse` | `oklch(var(--primary-foreground))` | 同亮色 |
| `--text-link` | `var(--theme-ink)` | 同亮色 |
| `--line` | `oklch(var(--border))` | 同亮色 |
| `--line-subtle` | `oklch(var(--border-subtle))` | 同亮色 |
| `--line-strong` | `oklch(var(--input))` | 同亮色 |
| `--focus-ring` | `0 0 0 1px var(--theme-ink)` | 同亮色 |
| `--status-success-surface` | `oklch(var(--status-success))` | 同亮色 |
| `--status-success-text` | `oklch(var(--status-success-foreground))` | 同亮色 |
| `--status-success-line` | `oklch(var(--status-success-border))` | 同亮色 |
| `--status-warning-surface` | `oklch(var(--status-warning))` | 同亮色 |
| `--status-warning-text` | `oklch(var(--status-warning-foreground))` | 同亮色 |
| `--status-warning-line` | `oklch(var(--status-warning-border))` | 同亮色 |
| `--status-danger-surface` | `oklch(var(--status-danger))` | 同亮色 |
| `--status-danger-text` | `oklch(var(--status-danger-foreground))` | 同亮色 |
| `--status-danger-line` | `oklch(var(--status-danger-border))` | 同亮色 |
| `--status-info-surface` | `oklch(var(--status-info))` | 同亮色 |
| `--status-info-text` | `oklch(var(--status-info-foreground))` | 同亮色 |
| `--status-info-line` | `oklch(var(--status-info-border))` | 同亮色 |
| `--status-danger-solid` | `oklch(var(--destructive))` | 同亮色 |
| `--status-danger-solid-text` | `oklch(var(--destructive-foreground))` | 同亮色 |
| `--chart-series-1` | `oklch(var(--chart-1))` | 同亮色 |
| `--chart-series-2` | `oklch(var(--chart-2))` | 同亮色 |
| `--chart-series-3` | `oklch(var(--chart-3))` | 同亮色 |
| `--chart-series-4` | `oklch(var(--chart-4))` | 同亮色 |
| `--chart-series-5` | `oklch(var(--chart-5))` | 同亮色 |
| `--chart-series-6` | `oklch(var(--chart-6))` | 同亮色 |

## 字体排印

界面文字使用 UI 字体栈；阅读正文的原文和译文列使用衬线字体栈。字号、行高和字距均为固定 px 级差。

| 变量 | 值 |
| --- | --- |
| `--font-size-xs` | `12px` |
| `--font-size-sm` | `14px` |
| `--font-size-base` | `16px` |
| `--font-size-lg` | `18px` |
| `--font-size-xl` | `20px` |
| `--font-size-2xl` | `24px` |
| `--leading-3` | `12px` |
| `--leading-4` | `16px` |
| `--leading-5` | `20px` |
| `--leading-6` | `24px` |
| `--leading-7` | `28px` |
| `--leading-8` | `32px` |
| `--tracking-tighter` | `-0.8px` |
| `--tracking-tight` | `-0.4px` |
| `--tracking-normal` | `0px` |
| `--tracking-wide` | `0.4px` |
| `--tracking-wider` | `0.8px` |
| `--tracking-widest` | `1.6px` |
| `--font-ui` | `"Inter", "Segoe UI", "Microsoft YaHei UI", "Noto Sans SC", sans-serif` |
| `--font-mono` | `"Cascadia Code", "Consolas", "SFMono-Regular", monospace` |
| `--font-reading-en` | `Georgia, Cambria, "Times New Roman", "Noto Serif SC", serif` |
| `--font-reading-zh` | `"Noto Serif SC", "Source Han Serif SC", "Songti SC", SimSun, serif` |
| `--weight-normal` | `400` |
| `--weight-medium` | `500` |
| `--weight-semibold` | `600` |

## 间距

统一的 4px 刻度（含半阶）用于内边距、间隙和偏移。

| 变量 | 值 |
| --- | --- |
| `--space-0` | `0px` |
| `--space-px` | `1px` |
| `--space-0-5` | `2px` |
| `--space-1` | `4px` |
| `--space-1-5` | `6px` |
| `--space-2` | `8px` |
| `--space-2-5` | `10px` |
| `--space-3` | `12px` |
| `--space-3-5` | `14px` |
| `--space-4` | `16px` |
| `--space-4-5` | `18px` |
| `--space-5` | `20px` |
| `--space-6` | `24px` |
| `--space-7` | `28px` |
| `--space-8` | `32px` |
| `--space-9` | `36px` |
| `--space-10` | `40px` |
| `--space-11` | `44px` |
| `--space-12` | `48px` |
| `--space-14` | `56px` |

## 圆角

`--radius` 为 8px；表面越大，圆角越大。胶囊形使用 `--radius-pill`。

| 变量 | 值 | 解析值 |
| --- | --- | --- |
| `--radius` | `8px` | `8px` |
| `--radius-default` | `4px` | `4px` |
| `--radius-sm` | `4px` | `4px` |
| `--radius-md` | `6px` | `6px` |
| `--radius-lg` | `var(--radius)` | `8px` |
| `--radius-xl` | `12px` | `12px` |
| `--radius-2xl` | `16px` | `16px` |
| `--radius-3xl` | `24px` | `24px` |
| `--radius-pill` | `9999px` | `9999px` |

## 海拔与高光

阴影取代装饰性描边承担结构：凹井（e0）、静置面（e1、e2）、hover 抬升（e3）与浮层（e4），
以及实体按键的凸起/按下两态。阴影只负责深度；1px 顶部高光是独立的 `.bevel` 层，
由 `--bevel-*` 变量调节。

| 变量 | 亮色 | 暗色 | 用途 |
| --- | --- | --- | --- |
| `--shadow-e0` | `inset 0 1px 2px rgba(24, 26, 32, 0.07), 0 0 0 1px rgba(24, 26, 32, 0.05)` | `inset 0 1px 2px rgba(0, 0, 0, 0.45), 0 0 0 1px rgba(255, 255, 255, 0.06)` | 凹井：输入框、进度轨道 |
| `--shadow-e1` | `0 1px 2px rgba(24, 26, 32, 0.04), 0 0 0 1px rgba(24, 26, 32, 0.06)` | `0 1px 2px rgba(0, 0, 0, 0.35), 0 0 0 1px rgba(255, 255, 255, 0.07)` | 静置面：卡片、项目纸、激活的 tab |
| `--shadow-e2` | `0 1px 3px rgba(24, 26, 32, 0.06), 0 0 0 1px rgba(24, 26, 32, 0.07)` | `0 2px 6px rgba(0, 0, 0, 0.35), 0 0 0 1px rgba(255, 255, 255, 0.08)` | 抬起的表面与悬停的磁贴 |
| `--shadow-e3` | `0 4px 8px -2px rgba(24, 26, 32, 0.08), 0 12px 28px -12px rgba(24, 26, 32, 0.14), 0 0 0 1px rgba(24, 26, 32, 0.06)` | `0 6px 16px rgba(0, 0, 0, 0.45), 0 0 0 1px rgba(255, 255, 255, 0.09)` | hover 抬升与吸附栏 |
| `--shadow-e4` | `0 8px 16px -4px rgba(24, 26, 32, 0.08), 0 28px 56px -20px rgba(24, 26, 32, 0.22), 0 0 0 1px rgba(24, 26, 32, 0.06)` | `0 12px 32px rgba(0, 0, 0, 0.55), 0 0 0 1px rgba(255, 255, 255, 0.09)` | 浮层：对话框、菜单、弹出层、toast |
| `--shadow-focus-ring` | `0 0 0 1px oklch(var(--ring))` | 同亮色 | 使用中性环色的焦点光环 |
| `--shadow-raised` | `0 -1px 3px -1px rgba(24, 26, 32, 0.16), 0 1px 2px rgba(24, 26, 32, 0.07), 0 3px 6px -3px rgba(24, 26, 32, 0.14)` | `0 1px 2px rgba(0, 0, 0, 0.35), 0 2px 6px rgba(0, 0, 0, 0.4)` | 实体按键静置态 |
| `--shadow-raised-hover` | `0 -1px 4px -1px rgba(24, 26, 32, 0.2), 0 2px 4px rgba(24, 26, 32, 0.09), 0 5px 10px -4px rgba(24, 26, 32, 0.18)` | `0 2px 6px rgba(0, 0, 0, 0.42), 0 6px 16px rgba(0, 0, 0, 0.45)` | 实体按键悬停态 |
| `--shadow-pressed` | `inset 0 2px 4px rgba(24, 26, 32, 0.14), inset 0 -1px 0 rgba(255, 255, 255, 0.55), 0 1px 1px rgba(24, 26, 32, 0.05)` | `inset 0 3px 7px rgba(0, 0, 0, 0.62), inset 0 -1px 0 rgba(255, 255, 255, 0.06)` | 实体按键按下态 |
| `--bevel-rgb` | `255 255 255` | 同亮色 | 中性顶部高光的颜色 |
| `--bevel-alpha` | `1` | `0.06` | 中性顶部高光的强度 |
| `--bevel-alpha-soft` | `0.16` | 同亮色 | 深色实心键上的高光强度 |
| `--bevel-size` | `1px` | 同亮色 | 高光厚度 |
| `--shadow-input-hover` | `inset 0 1px 2px rgba(24, 26, 32, 0.09), 0 0 0 1px rgba(24, 26, 32, 0.16)` | `inset 0 1px 2px rgba(0, 0, 0, 0.55), 0 0 0 1px rgba(255, 255, 255, 0.16)` | 输入框悬停与键盘聚焦 |
| `--shadow-sidebar` | `0 0 0 1px rgba(24, 26, 32, 0.05), 12px 0 32px -20px rgba(24, 26, 32, 0.18)` | `0 0 0 1px rgba(255, 255, 255, 0.06), 12px 0 32px -20px rgba(0, 0, 0, 0.5)` | 侧栏边缘：发丝线加柔影 |
| `--bevel-color-danger` | `oklch(0.95 0.024 18)` | `oklch(0.47 0.14 15)` | 危险键的同色相高光 |
| `--danger-ring` | `oklch(0.87 0.055 18)` | `oklch(0.24 0.055 15)` | 危险键外侧 1px 同色相描边 |

## 动效

hover 与按压反馈使用 fast 时长和 standard 曲线；进入动画使用 normal 或 slow 时长和 decelerate
曲线。`prefers-reduced-motion` 会关闭过渡和进入动画。

| 变量 | 值 | 用途 |
| --- | --- | --- |
| `--duration-motion-press` | `75ms` | 按钮按下，让按键迅速落下 |
| `--duration-motion-fast` | `120ms` | hover、颜色与焦点变化，以及按下后的回弹 |
| `--duration-motion-normal` | `200ms` | 标准过渡、遮罩与视图进入 |
| `--duration-motion-slow` | `320ms` | 对话框等大面积表面 |
| `--duration-sidebar` | `280ms` | 侧栏过渡 |
| `--ease-standard` | `cubic-bezier(0.2, 0, 0, 1)` | 通用反馈 |
| `--ease-decelerate` | `cubic-bezier(0.05, 0.7, 0.1, 1)` | 进入：快出缓收 |
| `--ease-accelerate` | `cubic-bezier(0.3, 0, 0.8, 0.15)` | 退出：缓出快收 |
| `--ease-sidebar` | `cubic-bezier(0.22, 1, 0.36, 1)` | 侧栏过渡 |

## 控件与布局

控件高度、图标尺寸和外壳几何：自绘标题栏、侧栏宽度、外壳卡片间距、视图内边距、
为悬浮工具键预留的避让槽，以及阅读列宽度。

| 变量 | 值 |
| --- | --- |
| `--width-select` | `140px` |
| `--max-height-dialog` | `90dvh` |
| `--titlebar-height` | `36px` |
| `--titlebar-control-width` | `40px` |
| `--titlebar-control-gap` | `2px` |
| `--control-height` | `36px` |
| `--control-height-sm` | `32px` |
| `--control-height-xs` | `28px` |
| `--control-padding-x` | `var(--space-3-5)` |
| `--icon-size` | `16px` |
| `--icon-size-sm` | `14px` |
| `--icon-size-xs` | `12px` |
| `--icon-size-xl` | `22px` |
| `--sidebar-width` | `232px` |
| `--shell-gap` | `var(--space-2)` |
| `--shell-radius` | `var(--radius-2xl)` |
| `--view-max-width` | `1180px` |
| `--view-padding-x` | `var(--space-5)` |
| `--view-padding-y` | `var(--space-5)` |
| `--tool-gutter` | `calc(var(--control-height) + var(--space-5) + var(--space-3))` |
| `--reading-column` | `min(56vw, 800px)` |

## 阅读器与章节定位条

校阅界面有一组更安静的令牌：阅读底色与段落卡片、正文墨色与行高，以及悬浮章节定位条的几何和动效。

| 变量 | 亮色 | 暗色 |
| --- | --- | --- |
| `--reader-backdrop` | `oklch(99% 0 0)` | `oklch(var(--background))` |
| `--reader-card` | `oklch(var(--card))` | 同亮色 |
| `--reader-divider` | `oklch(92% 0 0)` | `oklch(var(--border))` |
| `--reader-ink-en` | `oklch(30% 0 0)` | `oklch(84% 0 0)` |
| `--reader-ink-zh` | `oklch(31% 0 0)` | `oklch(85% 0 0)` |
| `--reader-scrollbar` | `oklch(88% 0 0)` | `oklch(var(--border))` |
| `--reader-scrollbar-hover` | `oklch(82% 0 0)` | `oklch(0.45 0 0)` |
| `--reader-radius` | `14px` | 同亮色 |
| `--reader-card-gap` | `var(--space-3-5)` | 同亮色 |
| `--reader-card-padding` | `18px 22px` | 同亮色 |
| `--reader-font-size` | `16px` | 同亮色 |
| `--reader-leading-en` | `1.72` | 同亮色 |
| `--reader-leading-zh` | `1.9` | 同亮色 |
| `--reader-card-transition` | `var(--duration-motion-fast) var(--ease-standard)` | 同亮色 |
| `--shadow-reader-card` | `0 0 0 1px oklch(96% 0 0 / 0.55), 0 1px 2px oklch(20% 0 0 / 0.04), 0 10px 24px -14px oklch(20% 0 0 / 0.16)` | `0 0 0 1px oklch(100% 0 0 / 0.06), 0 1px 2px oklch(0% 0 0 / 0.35), 0 10px 24px -14px oklch(0% 0 0 / 0.6)` |
| `--shadow-reader-card-hover` | `0 2px 4px oklch(20% 0 0 / 0.05), 0 16px 32px -14px oklch(20% 0 0 / 0.2)` | `0 2px 4px oklch(0% 0 0 / 0.4), 0 16px 32px -14px oklch(0% 0 0 / 0.65)` |
| `--rail-radius` | `var(--reader-radius)` | 同亮色 |
| `--rail-pill` | `oklch(var(--card))` | 同亮色 |
| `--rail-bar-idle` | `oklch(76% 0 0)` | `oklch(62% 0 0)` |
| `--rail-bar-hover` | `oklch(46% 0 0)` | `oklch(82% 0 0)` |
| `--rail-bar-active` | `var(--theme-ink)` | 同亮色 |
| `--rail-offset-x` | `var(--space-4)` | 同亮色 |
| `--rail-bar-width` | `9px` | 同亮色 |
| `--rail-bar-height` | `2px` | 同亮色 |
| `--rail-bar-hover-scale` | `1.5` | 同亮色 |
| `--rail-bar-active-scale` | `2` | 同亮色 |
| `--rail-bar-max-width` | `calc(var(--rail-bar-width) * var(--rail-bar-active-scale))` | 同亮色 |
| `--rail-bar-length-transition` | `120ms linear` | 同亮色 |
| `--rail-row-height` | `26px` | 同亮色 |
| `--rail-row-gap` | `var(--space-2-5)` | 同亮色 |
| `--rail-visible-rows` | `9` | 同亮色 |
| `--rail-padding-x` | `var(--space-4)` | 同亮色 |
| `--rail-padding-y` | `var(--space-3)` | 同亮色 |
| `--rail-label-gap` | `var(--space-2-5)` | 同亮色 |
| `--rail-label-font-size` | `13px` | 同亮色 |
| `--rail-label-letter-spacing` | `0.26px` | 同亮色 |
| `--rail-label-max-width` | `104px` | 同亮色 |
| `--rail-width` | `calc( var(--rail-padding-x) * 2 + var(--rail-bar-max-width) + var(--rail-label-gap) + var(--rail-label-max-width) )` | 同亮色 |
| `--rail-fade-transition` | `160ms` | 同亮色 |
| `--rail-fade-out-transition` | `260ms` | 同亮色 |
| `--rail-color-transition` | `160ms ease` | 同亮色 |
| `--rail-overlay-right` | `1px` | 同亮色 |
| `--rail-overlay-width` | `10px` | 同亮色 |
| `--rail-overlay-inset` | `10px` | 同亮色 |
| `--rail-overlay-thumb-border` | `3px` | 同亮色 |
| `--rail-overlay-thumb` | `var(--reader-scrollbar)` | 同亮色 |
| `--rail-overlay-thumb-hover` | `var(--reader-scrollbar-hover)` | 同亮色 |
| `--shadow-rail` | `0 0 0 1px oklch(96% 0 0 / 0.6), 0 2px 4px oklch(20% 0 0 / 0.05), 0 12px 24px -12px oklch(20% 0 0 / 0.24)` | `0 0 0 1px oklch(100% 0 0 / 0.08), 0 2px 4px oklch(0% 0 0 / 0.35), 0 12px 24px -12px oklch(0% 0 0 / 0.6)` |

## 用法约定

- 颜色、圆角、阴影、尺寸和时长一律读取令牌，组件 CSS 与内联样式不写字面值。
  内联 `style` 只用于运行时数值。
- 优先使用语义色。没有合适的语义色时，把通道写成 `oklch(var(--token))`，需要透明度时在括号内加 `/ alpha`。
- 固定长度使用 px；相对尺寸仍可使用视口单位和百分比。
- 只过渡 `transform`、`opacity`、`box-shadow`、`background-color`、`border-color` 或 `color`，
  不使用 `all`；hover、聚焦和按下状态不得改变布局属性。
- 暗色模式基于 `.dark` 类；仅暗色需要的调整在 `.dark` 下覆盖令牌，不在组件中另写一套颜色。
- 修改令牌时编辑 `packages/ui/src/styles/tokens.css`，运行 `pnpm gen:tokens` 并提交再生成的两个页面；
  CI 运行 `pnpm check:tokens`。
