# ComfyUI2API 图片与视频验收

日期：2026-11-11。源码维护在 `D:\Projects\ComfyUI2API`；部署在 `D:\Services\infrastructure\ComfyUI2API`。

## 结果与边界

- 视频：3 个既有 H3 配置 × 5 种模式，15/15 完成；修正音频理解行为后，在线和本地全能参考各复测 1 次完成。
- 图片：4 个模型实际支持的 6 个模型/模式组合，开启 IR 与关闭 IR 各 6/6 完成。H3 参考图首次 IR 失败，修复 DeepSeek 参数后通过聊天界面复测完成。
- 所有矩阵结果均下载，图片解码检查尺寸，视频使用 ffprobe 检查画面、帧数、时长与音轨。
- 视频每次请求 1 秒、360P、1:1；当前 H3 工作流实际产出为 448×448、22 帧、视频 0.916667 秒、容器约 0.917 秒，不能说是严格 1.000 秒。
- 图片最低已配置档位：H3 为 4MP（2048×2048）；Qwen/MOSS/Anima 为 0.25MP（512×512）。未穷举所有自定义尺寸、比例、张数和种子。
- MOSS 和 Anima 当前导出的工作流只有文生图，因此没有宣称它们支持参考图。原有接续视频模型 minimaxh3-c 保留，不属于原定 15 组合。
- 此次验证的是功能链路与单次样本；不等同于全面画质或动作一致性基准。

## 模型指南（Model Guide）

关系为：`生成模型 → 模型指南 → 系统提示词 + Skills`。指南标识使用 minimax-h3、qwen-image-2.1 等模型家族/版本名。在线与本地执行配置可以共用指南，但执行 LLM 仍由生成模型单独选择。

- 系统提示词和 Skills 在同一指南页面内管理，不再提供独立写入入口。
- IR 仅装载已引用且启用的指南，以及符合当前 text/reference 等模式的启用 Skills。
- 原 H3 规则按既有模型配置迁移。历史记录保留；被模型引用的指南禁止直接删除。
- 指南记录官方来源、内容版本及校验信息；请求详情可查看实际使用指南、技能、LLM 请求与结构化结果。

## 图片模型与规则来源

|模型|已配置模式|最低档位|指南来源|
|---|---|---|---|
|minimax-h3-image|文本、参考图|4MP|MiniMax 官方 Image PE 的系统/任务提示词原文|
|qwen-image-2.1|文本、参考图|0.25MP|Qwen 官方 prompt_rewrite，按文生图/编辑分别加载|
|moss-image|文本|0.25MP|OpenMOSS 官方 Prompt Enhancer Skill|
|anima|文本|0.25MP|根据官方模型卡整理，明确标记为派生指南|

这里复用了官方规则，并由配置的 LLM 执行；没有部署官方 Prompt Enhancer 权重。四个生产图片模型、指南和工作流均通过浏览器管理界面添加/配置；IR 测试开关也通过界面保存，最终恢复为全部开启 IR。

官方出处：

- https://huggingface.co/MiniMaxAI/MiniMax-H3-Image-PE
- https://github.com/QwenLM/Qwen-Image-2.1/tree/main/prompt_rewrite
- https://github.com/OpenMOSS/MOSS-Image/tree/main/skills/moss-image-prompt-enhancer
- https://huggingface.co/circlestone-labs/Anima

下载来源、文件名及 SHA256 留在 `artifacts/image-api-implementation/research/sources.json`，原始与准备导入的工作流分别保存在 `workflows/` 和 `prepared/`。

## 真实视频任务

|配置|模式|任务 ID|结果|
|---|---|---|---|
|minimaxh3|文本|tsk_55426be2ec3397c2c445facdb6915150|completed|
|minimaxh3|首帧|tsk_28b510de99514bc4cb025774d31a6692|completed|
|minimaxh3|尾帧|tsk_ca9cb734cf5b20953e00b78c6d1c705f|completed|
|minimaxh3|首尾帧|tsk_97dae2bbdb11eed503f4c4bdca9af9da|completed|
|minimaxh3|参考|tsk_be5cb3d52ff995b567b9b01c72674c18|completed|
|minimaxh3-context-ir|文本|tsk_3d3a67065a17e898558cc31a4b54f1f5|completed|
|minimaxh3-context-ir|首帧|tsk_1f4762d4dd36b5893c07c0cc5343ab12|completed|
|minimaxh3-context-ir|尾帧|tsk_acba4063761a64bdcec178588d570089|completed|
|minimaxh3-context-ir|首尾帧|tsk_96ce11748a87256f8809f03433b652b8|completed|
|minimaxh3-context-ir|参考|tsk_8fedd8fb730f76c985ef712862df1632|completed|
|minimaxh3-local-context-ir|文本|tsk_585a7e90518487f7f68df6a5420479a7|completed|
|minimaxh3-local-context-ir|首帧|tsk_54875ed0bd295ce6f202c442b9cf1913|completed|
|minimaxh3-local-context-ir|尾帧|tsk_fe19c79413f02b66970f99fefeae8988|completed|
|minimaxh3-local-context-ir|首尾帧|tsk_848745d5851c8de83faf685fdbc590a3|completed|
|minimaxh3-local-context-ir|参考|tsk_149ecc0c72c810aa1d941943a1610b35|completed|

音频理解关闭后的参考模式复测：

|配置|任务 ID|结果|
|---|---|---|
|minimaxh3-context-ir|tsk_7c015ad67c2681277d1c38fdb3881014|completed|
|minimaxh3-local-context-ir|tsk_ab02764f2114e4833ea8ce941787959f|completed|

## 真实图片任务

|模型/模式|IR 开启任务|IR 关闭任务|结果|
|---|---|---|---|
|minimax-h3-image--text|tsk_2f912855d57c789d015e2931e2536279|tsk_b816f7e9e6b80848df32b5342714cf19|两者均 completed|
|minimax-h3-image--reference|tsk_2a6aeef6bc3a6799a1c146b9d5e62bf0|tsk_afe6297162585bda4a6d9de9e7aaa14a|两者均 completed|
|qwen-image-2.1--text|tsk_779f211a2ed84dae848331516da526fc|tsk_49153e8bcc13fce075c63aa4026df577|两者均 completed|
|qwen-image-2.1--reference|tsk_3c502b70367f0990fd300072c19285f0|tsk_9144c62302169ce6e5f21c0688740379|两者均 completed|
|moss-image--text|tsk_07c271519694f7612d33705485a3bbaf|tsk_785383dc9889d9151351606954accd94|两者均 completed|
|anima--text|tsk_aec8147742ca57cc5b9a371b11de69ff|tsk_40dfaeff24839121f4c8190cae8cc19c|两者均 completed|

直接调用补充检查：Qwen 文生图返回 2 张 JPEG；MOSS 返回 WebP；其余案例检查 PNG。支持反向提示词的模型进行了参数传入与结果检查。直接模式的最终提示词保留用户原文。

## API 与可靠性

- `POST /v1/images/generations` 与 `POST /v1/videos/generations` 分离创建；`/v1/tasks` 统一查询、取消、下载、详情与删除。
- 接收前校验，接受即持久化。创建要求 Idempotency-Key；首次 202、重放 200、冲突 409、删除后重放 410。
- 图片也通过持久化队列执行，并支持指定任务取消；图片不支持水印或流式。
- 历史视频读取地址保留以兼容已有记录；旧创建入口不再使用。
- 离开聊天、查看详情或断开连接不会取消任务；取消只能显式触发。
- 原生 ComfyUI prompt ID 在发送前持久化；模糊提交恢复通过同一个 ID 查证，避免盲目重复提交。
- 图片输出节点图裁剪、多张串行生成、可重复种子、图片解码与格式转换已经覆盖。

## 本轮发现并修复的问题

1. DeepSeek 消耗 4096 token 后只返回思考、不返回正文。实际端点忽略 enable_thinking:false；改用官方 thinking:{type:"disabled"} 后成功，保留配置显式启用思考的能力。日志记录 finish_reason 和 usage；长度耗尽明确报告 LLM_OUTPUT_LIMIT。不会记录 reasoning_content。
2. 素材理解报告实际字段为 assets，任务详情此前读取 items，导致结果缺失。已修正，并在 IR 写词失败时从持久化报告恢复视觉理解记录。
3. 音频理解逻辑仍残留 ASR 调用，已真正关闭。音频仍可作为参考传递；视频抽帧网格用于视觉理解，并明确没有分析音轨。
4. 图片官方 PE 有独立输出格式，已把网关 JSON 输出约束放在模型指南之后，官方原文保持完整。
5. 复用网关已有输出时，直接读取归属任务文件，避免容器 loopback 和鉴权下载失败。
6. Toonflow 导出扩展到图片模型，元数据保持字面量；可选 Token 使用 gatewayToken，避免 Toonflow 把 apiKey 名称强制视为必填。

## 界面与自动检查

- 生产模型添加、API JSON 导入、输入字段/节点/输入项下拉绑定、输出节点选择、指南绑定及 IR 开关均实际操作。
- 管理页面 1591、1116、602 像素宽度检查；输入框、下拉框、JSON 文本区没有右侧越界，窄屏绑定行可折行。
- 聊天 Anima 出图、H3 参考图改色、Qwen 双图成功。H3 改色图目视确认保留狐狸/构图，蓝杯改为绿杯。Qwen 双图在查看详情并返回后保留；任务详情仅显示 Qwen 对应文生图规则。
- 后端测试 83 项通过；前端 IndexedDB/会话测试 7 项通过；前端构建和 Toonflow 适配器严格 TypeScript 检查通过。
- 非阻断提醒：Starlette/httpx 弃用提示，前端单包体积超过 500KB。

## 取消测试

自建的排队图片任务和正在原生 ComfyUI 执行的图片任务分别取消。运行任务先比对原生 queue_running 的准确 prompt ID，再取消；网关达到 cancelled/cancellation.confirmed，目标原生任务移出队列。没有取消其他任务。详见 `results/image-cancellation.json`。

## 证据与复查入口

- [结果平铺画廊](../artifacts/image-api-implementation/results/gallery.html)
- 矩阵记录：`artifacts/image-api-implementation/results/acceptance-*.json`。
- UI 截图：`model-editor-1591.png`、`model-editor-1116.png`、`model-editor-602.png`、`model-guide-final.png`、`chat-h3-reference-result.png`、`chat-qwen-double-final.png`、`toonflow-image-success.png`。
- UI 追加任务和输出：`results/final-ui-smoke.json`。
- 部署镜像：`sha256:d1278b67e94867dcff9b330f20bd66bd4c50e82178d8ba7ca1aa81690d41b3fc`；重建前确认网关和 ComfyUI 队列为空。
- 数据仍位于 media-gateway-data:/data；数据库升级前备份为 /data/tasks-before-image-api-20261111.sqlite3。

## Toonflow 实际导入与回传

通过 Toonflow 的供应商编辑界面安装 ComfyUI2API v3.4.0，UI 显示 7 个模型（4 图片、3 视频）。原服务地址保留；Gateway Token 留空的无鉴权部署可正常使用。供应商元数据、models 均为字面量。导入前备份了原 3.3.0 适配器和设置，备份留在被 Git 忽略的本地 artifacts 目录。

|UI 场景|任务|结果|
|---|---|---|
|Qwen Image 2.1 图片供应商测试|tsk_350286115ac2d0e7e77e0c649b1bd589|成功，512×512 PNG；Toonflow 显示成功 · 14.3 秒|
|H3 在线 Context IR 视频供应商测试|tsk_e8917112ceb103cd70f6177a4ad12215|成功，448×448，H.264/AAC；Toonflow 显示成功 · 28.2 秒|

视频请求确认是 1 秒、360P、1:1、启用音频，metadata.client_id 为 toonflow。Toonflow 播放器 readyState=4，无播放错误，实际时长 0.917 秒；ffprobe 确认视频 22 帧 / 0.916667 秒，音轨与容器 0.917 秒。界面时长输入控件回显为空，但实际请求已核对为 1 秒。测试界面默认关闭音频时，适配器在发请求前提示工作流必须保留音频；开启后成功。这里验证的是 Toonflow 的供应商测试界面，不是画布生成。

截图：
- ../artifacts/image-api-implementation/toonflow-image-success.png
- ../artifacts/image-api-implementation/toonflow-video-success.png

## 最终部署、文档下载与视觉复核

- 最终部署前，网关 queued/running/cancelling 与原生 ComfyUI 队列均为空；之后仅替换网关容器。
- 健康检查返回 ok/readiness=ready，模型目录包含 4 图片模型、3 原有视频配置及保留的接续配置。
- 浏览器实际打开 Swagger UI，并点击下载 OpenAPI 与 Toonflow TS。下载的 OpenAPI paths 与已部署服务一致，图片创建、视频创建、模型目录和统一任务管理均已展示。
- 下载 TS、仓库 TS、服务内置 TS 与 Toonflow 安装文件的 SHA256 全部一致：aaa32596f686f03d359d7caa8fe8e929fddf342964c31032e49396b44d392a1c。
- 最终 Developer 页显示可选 Gateway Token 和 4 图片 + 3 视频配置说明。
- 平铺画廊已在浏览器实际查看：17 个视频播放器全部加载成功、13 张矩阵图片全部解码成功。画廊额外的第 13 张图来自 Qwen 双输出。完整截图保存在 gallery-overview.png。
- 临时画廊 HTTP 服务仅用于验收，完成后停止；gallery.html 可在本地独立打开。
