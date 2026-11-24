---
name: ComfyUI2API
description: "冷静的深海青灰创作工作台，为自然语言媒体生成提供清晰、沉浸的操作空间。"
colors:
  paper: "oklch(1 0 0)"
  ink: "oklch(0.129 0.042 264.695)"
  deep-sea: "oklch(0.208 0.042 265.755)"
  surface-soft: "oklch(0.968 0.007 247.896)"
  muted-ink: "oklch(0.554 0.046 257.417)"
  line: "oklch(0.929 0.013 255.508)"
  focus: "oklch(0.704 0.04 256.788)"
  action-teal: "#76aca6"
  action-teal-bright: "#99f6e4"
  danger: "oklch(0.577 0.245 27.325)"
  composer-surface: "#1e292e"
  composer-line: "#354248"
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
    letterSpacing: "-0.04em"
rounded:
  sm: "0.375rem"
  md: "0.5rem"
  lg: "0.625rem"
  xl: "0.875rem"
  2xl: "1rem"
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

**Creative North Star: "沉浸创作工作台"**

ComfyUI2API 的界面把复杂的生成能力组织成一张安静、连续的创作工作台。生成对话是最直接的入口，管理台负责承载模型、工作流、实例和日志等操作。视觉系统用冷色深海青灰建立工作环境，用清晰的中性色层级保持长时间使用时的可读性。

沉浸感来自工作流的连续性和媒体结果的存在感，而不是装饰堆叠。深色生成编辑器、柔和的表面分层、适度的圆角和明确的青绿色动作状态共同形成当前界面的识别度。浅色主题与深色主题共享同一套语义角色，避免切换主题后操作含义变化。

**Key Characteristics:**

- 深海青灰的中性工作环境
- 以对话和媒体结果为中心的空间组织
- 低噪音的卡片和表单层级
- 青绿色只承担生成、焦点和拖拽等动作信号
- 紧凑但可扫描的管理台信息密度

**The Workbench Rule.** 每个视觉层级都应帮助用户继续描述、配置、生成或检查结果。无法支持这些动作的装饰应被移除。

## Colors

### Primary

- **Deep Sea Ink** 使用 `oklch(0.208 0.042 265.755)` 作为浅色主题的主要操作色和深色主题的弹出层基色。
- **Paper** 使用 `oklch(1 0 0)` 作为浅色主题的页面与卡片表面。

### Secondary

- **Action Teal** 使用 `#76aca6` 作为生成编辑器的聚焦边框和动作强调色。
- **Action Teal Bright** 使用 `#99f6e4` 作为拖拽状态和深色编辑器中的高亮焦点。

### Neutral

- **Deep Background** 使用 `oklch(0.129 0.042 264.695)` 作为深色主题背景，同时也是浅色主题中的深色文字。
- **Soft Surface** 使用 `oklch(0.968 0.007 247.896)` 作为浅色主题的次级表面和浅灰状态背景。
- **Muted Ink** 使用 `oklch(0.554 0.046 257.417)` 承担辅助说明、次级标签和非主导状态文字。
- **Line** 使用 `oklch(0.929 0.013 255.508)` 作为浅色主题边框。深色主题使用低透明度白色边框。
- **Composer Surface** 使用 `#1e292e` 作为生成编辑器的深色表面，配合 `#354248` 作为边框。
- **Danger** 使用 `oklch(0.577 0.245 27.325)` 表示删除、错误和危险操作。

**The Action Color Rule.** 青绿色只用于用户正在执行或即将执行的动作。普通导航、卡片装饰和静态说明保持在深海青灰与中性色范围内。

## Typography

界面使用系统无衬线字体栈，以中文可读性和跨平台稳定性为优先。主题中暴露了 Inter 和 Manrope 字体变量，但现有组件主要依赖系统无衬线层级和 Tailwind 的尺寸工具。

### Hierarchy

- **Display** 使用 48px、600 字重和紧凑字距，用于生成对话的主要创作提问。
- **Title** 使用 24px、600 字重，用于设置页标题和主要区块标题。
- **Body** 以 14px 为管理台默认正文尺寸，16px 用于需要更舒适输入的内容。
- **Label** 使用 12px、500 字重，用于表单标签、辅助说明和状态元数据。
- 数字统计使用较大的半紧凑标题，并配合 `tracking-tight` 保持仪表盘的扫描节奏。

**The Quiet Hierarchy Rule.** 标题通过尺寸和字重建立层级，辅助说明通过颜色和尺寸退后。不要同时用大字号、粗字重、全大写和高饱和颜色争夺注意力。

## Layout

- 生成对话使用全视口高度布局，顶部保留固定高度的产品栏，主要内容在中间工作区连续展开。
- 对话内容使用最大约 1440px 的容器，管理台使用最大约 1600px 的容器，宽屏保留呼吸空间。
- 管理台采用 256px 左侧导航和右侧内容区。桌面端导航固定在视口边缘，窄屏切换为抽屉式导航。
- 管理页面使用卡片、双列表单和可折叠高级配置组织复杂设置。输入绑定、JSON 和日志等长内容必须限制在容器内滚动。
- 主要间距节奏由 4px、8px、12px、16px、24px 和 32px 组成。卡片内部通常使用 20px 或 24px 内边距。
- 生成编辑器的工具栏使用容器查询，在 640px 和 400px 附近逐步隐藏文字、缩小控制尺寸并保留可操作图标。
- 移动端保持 16px 的输入字号，避免浏览器自动放大表单控件。

**The Continuous Canvas Rule.** 生成对话应保持一个连续的创作空间。控制项可以折叠或压缩，但不能让用户在生成输入、参考素材和结果之间失去上下文。

## Elevation & Depth

当前系统采用分层而克制的深度语言。普通卡片使用轻微阴影和边框区分表面，深色主题更多依靠背景色差和低透明度边框。弹出层和移动导航可以使用更明显的阴影，以表达它们脱离当前工作流的关系。

生成编辑器使用 `0 12px 36px -18px rgb(12 29 32 / .35)` 的柔和阴影，强调它是一个聚焦的创作控制面。顶部栏使用半透明背景和背景模糊，保持内容连续又能区分导航层。

**The Layered Surface Rule.** 每一层深度都必须回答它与当前任务的关系。卡片用于分组，弹出层用于临时决策，阴影用于脱离页面的元素。不要用阴影替代信息层级。

## Shapes

- 基础圆角为 10px，常规按钮、输入和选择器使用 6px 或 8px 圆角。
- 卡片和主要面板使用 14px 圆角，突出内容容器而不是单个控件。
- 状态块、图标底板和空状态使用 10px 到 16px 圆角。
- 生成编辑器工具按钮使用约 10px 圆角，保证高频操作的触感统一。
- 边框保持 1px，优先使用语义化边框颜色和焦点环，不使用多重描边。

**The Soft Edge Rule.** 圆角用于表达同一工作区中的容器关系。避免把每一项文字和每一个状态都包成胶囊形标签。

## Components

### Buttons

主要按钮使用深海青灰背景和高对比文字。轮廓按钮使用透明或页面背景、细边框和轻微表面变化。幽灵按钮只用于导航辅助动作和低风险工具操作。所有按钮保留清晰的键盘焦点环，禁用状态降低不透明度并关闭指针交互。

### Cards / Containers

卡片使用页面表面、14px 圆角、1px 边框和轻微阴影。标题、说明和内容通过固定内边距与 6px 左右的垂直间距组织。统计卡片可以使用淡色图标底板，但不承担主要操作色。

### Inputs / Fields

输入框、选择器和文本域保持统一的高度、边框、圆角和焦点反馈。表单标签放在字段上方，辅助说明紧跟字段出现。密码字段允许显隐切换，长 JSON 输入使用等宽字体与内部滚动。

### Navigation

桌面导航使用 256px 深色侧栏，导航项以图标、文字和整行热区组成。当前项使用侧栏强调表面和更高文字对比度。移动导航使用抽屉，关闭按钮和返回对话入口保持明确的可触达热区。

### Signature Component

生成编辑器是产品的签名组件。它使用深色表面、青绿色焦点、可横向压缩的工具栏和媒体附件入口，把自然语言输入、参考素材、模型控制与提交动作组合在同一工作区中。编辑器的视觉重量应高于普通设置表单，但不应遮盖用户正在编辑的内容。

## Do's and Don'ts

### Do:

- 用深海青灰和中性色维持长时间操作的安静背景。
- 用青绿色强调生成、拖拽、聚焦和当前动作。
- 让输入、生成、结果和任务状态保持连续的空间关系。
- 用卡片和分层表面组织管理台信息。
- 为加载、失败、取消、空状态和禁用状态提供清晰反馈。
- 在用户生成界面使用易懂的自然语言，在管理界面保留必要的技术术语。

### Don't:

- 不要加入无功能目的的渐变、发光、装饰性插画或背景图案。
- 不要让每个控件都使用高饱和青绿色。
- 不要用厚重阴影、过多边框或多层卡片制造复杂感。
- 不要把生成对话做成普通后台表单，让输入和结果失去创作连续性。
- 不要把 ComfyUI 节点 ID、原生 prompts 结构和工作流内部字段暴露给普通生成用户。
- 不要通过纯颜色区分成功、运行中和错误状态，必须同时提供文字、图标或结构信号。
