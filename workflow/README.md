# H3 Easy Unified v001

普通参考视频生成使用用户指定的 `10-video/minimax-h3/30-minimax-h3-easy-unified-v01` 单片段路线。此目录冻结通用 UI/API 模板，不保存项目媒体和角色内容。来源模板及改造后文件的 SHA256 见 `来源.json`。

制作 Agent 继续使用原有 `prompt.create`、`production.schedule`、`generation.prepare/enqueue`、审片和合成接口。`director_reference_v1` 保留为已有计划的兼容输入；新作业默认构建 `h3_easy_unified_v1`。明确指定 `native_reference_guides_v1` 的原生目标帧路线继续使用自己的模板。旧 Director 作业按已冻结的图恢复、归档和导出，不迁移历史输入。

## 固定执行与输入

- 展开原模板子图，保留 Ref2VA、Easy Media Loader、Easy Context、采样、原生 AV 解码和 SaveVideo；去掉与本条路线无关的 FL2VA/GPU选择分支。
- 根据项目与冻结计划选择 6步 Larry、pruned native25 或 full native25。不改变 Agent 提交的档位和 seed。
- 原视频按既定逻辑帧到原生帧映射，准备本段 FFV1/MKV 输入，编码后逐帧解码比对 RGB hash。只重复本镜头末帧补到 `17n+5`，归档裁掉推理补尾。源帧画布仅补黑边对齐32，不修改原件。
- 文本通过外接字符串节点连接，防止 Easy 全局自动优化设置改写已冻结提示词。除已有补尾时序说明外不改写 Agent 创作内容。
- 每个作业保存真实 UI/API 图、输入 hash、完整计划、源帧配方及 Easy 规格。标准 SaveVideo 与旧 VHS 视频回执均可归档；嵌套输出也参与崩溃恢复检查，已有输出时禁止盲重跑。
- 归档中的 v001 执行图仍保持原始字节。审核台下载或拖拽 Easy 工作流时，会生成带三个原生子图（“权重与 VAE”“加速预设”“采样”）的 v002 展示副本；副本保留候选的提示词、素材、seed、步数、模型和输出链，源文件 hash 记录在 `X-Workflow-Source-SHA256` 与 `extra.recast_layout`。人工修改 prompt/seed 后运行，通过准确成功历史另存新候选；改变来源、模型或输出链的图不能冒用原冻结身份。

## 当前外部插件兼容补丁

本机安装的 `comfyui-minimaxh3-easy` 1.2.0 在序列化提示词文档时把 Vue proxy 放进工作流，导致前端 `structuredClone` 抛出 `DataCloneError`。`easy-serialize-plain-json.patch` 仅把提示词文档和优化标记转为普通 JSON。用户指定的原始模板没有改写。

- 上游：`https://github.com/nkxx188/ComfyUI-MiniMaxH3-Easy`
- 目标：`web/minimax_h3_easy_ui.js`
- 补丁前 SHA256：`871cb4bc87f4fafa861e0a60a80a1fa55ca714a3c05325d416bdcfe926b6ec5e`
- 补丁后 SHA256：`c4ec7cc0ad0c9c253cf06707ba8373395991e46bf7146ecc29f57bb9e8c06eca`

这是本机兼容修复，未宣称上游已合入。插件升级后应重新核对，不能对未知版本盲套补丁。应用位于登记的 ComfyUI 外部目录；ComfyUI2API 只引用冻结的 ComfyUI 工作流，不复用 ReCast 的技术栈或管理界面。原文件备份仍在该应用的 `.codex/work/recast-easy-unified-compile/backups/`。

## 验证记录

2026-11-05：JSON/结构检查、相关 Python 与 Node 回归、6步及25步真实 ComfyUI 编译通过。25步同一冻结作业重复编译的 API 图 hash 一致。真实6步采样也已完成：56帧原生输出归档成49帧、864×480、24fps预览；冻结输入审计与网页工作流下载hash通过，下载图包含Easy且不含Director。旧Director候选输入审计与下载兼容核验通过。技术验收不代表画面质量通过，语义审片仍由制作Agent完成。项目内评测目录保留准确作业、原生prompt_id和全部核验JSON。
