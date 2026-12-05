---
name: ComfyUI2API
description: "冷静统一的冷靛蓝灰创作工作台，浅色通透、深色静谧，为自然语言媒体生成提供无干扰的连续操作空间。"
colors:
  paper: "oklch(1 0 0)"
  ink: "oklch(0.165 0.032 262)"
  deep-sea: "oklch(0.22 0.042 262)"
  surface-soft: "oklch(0.958 0.007 254)"
  sidebar-light: "oklch(0.974 0.006 254)"
  sidebar-dark: "oklch(0.150 0.038 263)"
  muted-ink: "oklch(0.475 0.032 258)"
  line: "oklch(0.915 0.011 256)"
  focus: "oklch(0.56 0.065 256)"
  success: "oklch(0.47 0.125 162)"
  warning: "oklch(0.49 0.135 66)"
  danger: "oklch(0.52 0.195 25)"
typography:
  body:
    fontFamily: "ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.875rem"
    lineHeight: 1.5
  label:
    fontFamily: "ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 500
    lineHeight: 1.25
  title:
    fontFamily: "ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.5rem"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "-0.025em"
  display:
    fontFamily: "ui-sans-serif, system-ui, sans-serif"
    fontSize: "3rem"
    fontWeight: 600
    lineHeight: 1.1
    letterSpacing: "-0.03em"
rounded:
  sm: "0.375rem"
  md: "0.5rem"
  lg: "0.625rem"
  xl: "0.875rem"
  2xl: "1rem"
  composer: "1.75rem"
spacing:
  xs: "0.25rem"
  sm: "0.5rem"
  md: "0.75rem"
  lg: "1rem"
  xl: "1.5rem"
  2xl: "2rem"
components:
  button-primary:
    backgroundColor: "{colors.deep-sea}"
    textColor: "{colors.paper}"
    rounded: "{rounded.md}"
    padding: "0.5rem 1rem"
    height: "2.25rem"
  button-outline:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "0.5rem 1rem"
    height: "2.25rem"
  card:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.xl}"
    padding: "1.5rem"
  input:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "0.5rem 0.75rem"
    height: "2.25rem"
---

# Design System: ComfyUI2API

## Overview

**Creative North Star: "冷静通透的创作工作台"**

ComfyUI2API 的界面把复杂的生成能力组织成一张安静、连续的创作工作台。生成对话是最直接的入口，管理台负责承载模型、工作流、实例和日志等操作。全站视觉严格统一在**冷靛蓝灰中性家族（OKLCH hue `254°–265°`）**内，遵循“浅色用浅、深色用深”的主题极性原则，不引入破坏画布宁静感的强色块或跨色相暗块。

生成编辑器采用极具识别度的 `28px` 大圆角柔影浮动容器，浅色下纯白轻盈、深色下与静谧夜蓝背景融为一体，通过聚焦时底部柔和投影的加深表达专注状态，而非用生硬边框打断视线；发送按钮采用胶囊形主色按钮。

**Key Characteristics:**

- 全站统一的冷靛蓝灰中性工作环境（`hue 254°–265°`）
- `28px` 大圆角柔影浮动生成编辑器 + 胶囊形主发送按钮
- 浅色柔和冷灰 / 深色微抬夜蓝的独立侧栏分层
- 克制柔和的状态色徽章（淡红底 + 深红字 + 细边框）
- 紧凑、可扫描、全员达标 WCAG AA 的无障碍与可读性

**The Workbench Rule.** 每个视觉层级都应帮助用户继续描述、配置、生成或检查结果。界面退居幕后，让用户输入的提示词与生成的图片、视频作品成为唯一视觉主角。

## Colors

### Primary & Focus

- **Deep Sea Ink** 使用 `oklch(0.22 0.042 262)`（深色主题反转为 `oklch(0.929 0.013 255.508)`）作为主要操作色，用于生成提交与保存配置。
- **Focus Ring** 使用 `oklch(0.56 0.065 256)`（深色主题 `oklch(0.66 0.075 256)`）用于常规控件键盘焦点环；生成编辑器本身通过柔和投影加深与拖拽态主色细环反馈交互，不使用整圈硬描边。

### Neutral Surface Ladder

- **Light Mode**：主画布与卡片/编辑器 `--background` / `--card` `oklch(1 0 0)`，左侧栏 `--sidebar` `oklch(0.974 0.006 254)`，次级表面 `--muted` `oklch(0.958 0.007 254)`。
- **Dark Mode**：主画布与编辑器 `--background` `oklch(0.129 0.042 264.695)`，左侧栏 `--sidebar` `oklch(0.150 0.038 263)`，管理台卡片 `--card` `oklch(0.155 0.036 262)`，弹出层 `--popover` `oklch(0.208 0.042 265.755)`。
- **Ink & Muted Ink**：主文字 `oklch(0.165 0.032 262)` / `oklch(0.984 0.003 247.858)`；次级辅助文字 `oklch(0.475 0.032 258)` / `oklch(0.735 0.032 256.788)`，在主表面、侧栏与浅灰表面均稳定满足 WCAG AA `≥ 4.5:1`。
- **Line**：浅色主题 `oklch(0.915 0.011 256)`，深色主题 `oklch(1 0 0 / 11%)`。

### Semantic Status

- **Success**：`--success`（`oklch(0.47 0.125 162)` / 深色 `oklch(0.78 0.125 162)`），配合 `--success-surface` 与 `--success-border` 用于在线状态与健康检查通过。
- **Warning**：`--warning`（`oklch(0.49 0.135 66)` / 深色 `oklch(0.82 0.125 75)`），用于同步告警与非阻塞提示。
- **Danger**：主删除按钮使用实心 `--destructive`（`oklch(0.52 0.195 25)` / 深色 `oklch(0.65 0.18 24)`）；状态徽章与轻提示使用低饱和柔和底色 `--destructive-surface` + `--destructive-border` + 高对比文字 `--destructive-soft`，保持列表冷静耐看。

**The Unified Polarity Rule.** 浅色用浅、深色用深，全站共享同一冷靛蓝灰中性家族，禁止在浅色主题内放置反色暗块或在深色主题内混入跨色相杂色。

## Typography

界面使用系统无衬线字体栈，以中文可读性和跨平台稳定性为优先；数字统计、耗时、延迟与进度百分比统一使用 `tabular-nums` 保持扫描对齐。

### Hierarchy

- **Display** 使用 48px（移动端 30px）、600 字重与 `-0.03em` 字距，用于生成对话的主提问标题；标题上方不堆叠装饰性大写眉标。
- **Title** 使用 24px、600 字重，用于设置页标题与主要区块标题。
- **Body** 以 14px 为管理台默认正文尺寸，15–16px 用于对话输入区域。
- **Label** 使用 12px、500 字重，用于表单标签、辅助说明与状态元数据。

**The Quiet Hierarchy Rule.** 标题通过尺寸和字重建立层级，辅助说明通过校准后的中性色阶退后。

## Layout

- 生成对话使用全视口高度布局，顶部保留 64px 半透明模糊产品栏（`bg-background/85 backdrop-blur-md`），主要内容在中间工作区连续展开。
- 对话内容与管理台统一使用最大 `1440px` 的 `workspace-frame` 容器。
- 桌面端（`≥ 1024px`）保留侧栏导航（管理台 `256px`、对话列表 `240px`）；`< 1024px` 统一切换为抽屉式导航。
- 生成编辑器工具栏桌面端保留 `32px` 紧凑基准尺寸以展示完整参数文案，窄屏（`≤ 400px`）自动切换为 `36×36px` 触控热区、至少 `2px` 间距与 `touch-action: pan-x` 横向滑动。
- 移动端基础表单输入使用响应式 `text-base md:text-sm` 避免浏览器自动放大，不使用全局 `!important` 覆盖。

**The Continuous Canvas Rule.** 生成对话应保持一个连续的创作空间。控制项可以折叠或压缩，但不能让用户在生成输入、参考素材和结果之间失去上下文。

## Elevation & Depth

普通管理台卡片依赖细边框与极轻投影区分表面；深色管理台依靠微增明度的同色相背景与低透明度边框分层。生成编辑器使用 `0 24px 70px -38px rgb(15 23 42 / 0.35)` 的大半径柔影（聚焦时加深至 `0 26px 80px -38px rgb(15 23 42 / 0.48)`），以柔和浮起感承托输入焦点，不产生生硬外框线。

**The Layered Surface Rule.** 每一层深度都必须回答它与当前任务的关系：侧栏靠微差冷灰分区，卡片靠细线分组，生成编辑器靠柔影聚焦。

## Shapes

- 基础圆角为 10px，常规按钮、输入与选择器使用 6px 或 8px 圆角；复选框固定使用 `4px` 圆角（`rounded-[4px]`），避免小尺寸下形似单选圆。
- 管理台卡片使用 14px 圆角；生成编辑器容器使用 `28px` 大圆角（`rounded-[28px]`），内部素材芯片与添加按钮使用 `16px` 圆角，发送按钮与快捷提示词使用全胶囊圆角（`rounded-full`）。
- 边框保持 1px，优先使用低对比语义边框颜色。

**The Soft Edge Rule.** 圆角与表面角色对应：管理表单保持克制工整（6–14px），对话创作编辑器采用柔和的大圆角（28px）与胶囊动作按钮。

## Components

### Buttons

主要按钮使用 `--primary` 与 `--primary-foreground` 高对比配色；危险操作按钮使用实心 `--destructive`；次级与工具动作使用轮廓或幽灵按钮。所有按钮具备清晰的键盘焦点环与 ≥ `36px` 触控可点击区。

### Cards / Containers

卡片使用 `--card` 表面、14px 圆角、1px `--border` 与轻微阴影。

### Inputs / Fields

表单标签必须与控件通过 `htmlFor`/`id` 或语义包装绑定，禁止同级孤立 `<Label>`。输入框、选择器与文本域统一使用 `text-base md:text-sm` 与 `focus-visible:ring-ring`。

### Navigation

桌面端（`≥ 1024px`）使用独立的 `--sidebar` 分层表面，当前项以 `--sidebar-accent` 高亮。`< 1024px` 统一切换为抽屉，关闭按钮为 `36×36px` 且无障碍文案统一中文（`"关闭"`）。悬停显隐操作仅在 `@media (hover: hover)` 下隐藏，触屏平板保持常显。

### Signature Component

生成编辑器是产品的签名组件，沿用 `28px` 大圆角、`bg-background` 表面、`border-border/80` 细边框与聚焦加深的柔和浮动投影，搭配胶囊形主发送按钮、可自适应压缩的参数工具条与拖拽上传参考素材区，浅色下纯净轻盈、深色下静谧沉稳。

## Do's and Don'ts

### Do:

- 保持全站冷靛蓝灰单色相一致，浅色用浅、深色用深。
- 保留生成编辑器 `28px` 大圆角、柔影聚焦与胶囊发送按钮的柔和质感。
- 所有正文、辅助说明与状态标签满足 WCAG AA `≥ 4.5:1`。
- 为图标按钮、复选框和关闭按钮保留至少 `24×24px`（触控端 `36–40px`）独立热区。
- 为危险操作与离开未保存页提供统一的模态确认弹窗。

### Don't:

- 不要在浅色模式中放置反色深色编辑器，或给大圆角编辑器加上生硬的高对比聚焦边框。
- 不要在列表状态徽章中滥用高饱和荧光红块，优先使用低饱和柔和底色 + 高对比文字。
- 不要在 `div[role="button"]` 中嵌套复选框或按钮。
- 不要把 ComfyUI 节点 ID、原生 prompts 结构和工作流内部字段暴露给普通生成用户。
