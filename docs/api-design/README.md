# ComfyUI2API 媒体 API 设计草案 v1

本目录保存独立预览的请求、响应与生命周期示例。生产入口和预览入口共享 `src/comfyui2api/schemas`。预览不会导入生产入口 `comfyui2api.main`，也不会访问服务数据、LLM 或 ComfyUI。合法的业务请求返回 501，结构非法的请求可返回 422。Swagger 禁止试运行。

预览与生产分别维护快照，预览只展示草案中的操作。生产接口以网关的 `/openapi.json` 为准。修改共享定义后运行导出脚本，核对差异，并运行 `uv run --locked python -m pytest tests/preview tests/api/test_main.py`。

## 展示与导出

```powershell
Set-Location D:\Projects\ComfyUI2API
.\.venv\Scripts\python.exe docs\api-design\export.py
.\.venv\Scripts\python.exe -m uvicorn comfyui2api.preview.main:app --app-dir src --host 127.0.0.1 --port 19142
```

- Swagger：`http://127.0.0.1:19142/docs`
- 说明：`http://127.0.0.1:19142/design`
- 自动生成：`http://127.0.0.1:19142/openapi.json`
- 下载：`http://127.0.0.1:19142/openapi.json?download=true`
- 导出文件：本目录 `openapi.json`

## 业务分组与 URL

| 分组 | 方法 | 路径 |
|---|---|---|
| 图片生成 | POST | /v1/images/generations |
| 视频生成 | POST | /v1/videos/generations |
| 任务管理 | GET | /v1/tasks |
| 任务管理 | GET | /v1/tasks/{task_id} |
| 任务管理 | POST | /v1/tasks/{task_id}/cancel |
| 任务管理 | GET | /v1/tasks/{task_id}/details |
| 任务管理 | GET | /v1/tasks/{task_id}/inputs/{input_id} |
| 任务管理 | GET | /v1/tasks/{task_id}/outputs/{output_id} |
| 任务管理 | DELETE | /v1/tasks/{task_id} |
| 辅助：模型目录 | GET | /v1/models |
| 辅助：模型目录 | GET | /v1/models/{model_id} |

两类创建首次返回 202 + Task；幂等重放返回 200 + 原任务当前快照。Location 指向统一查询 URL，Retry-After 提供轮询间隔。所有正式接口使用长期 API Key（可放在 `Authorization: Bearer` 或 `X-API-Key`），所有响应带 X-Request-ID。preview-only 的 501 是预览站保护，不代表最终生产实现。

## 选用与不采用

1. 借鉴方舟与 MiniMax 视频 `content[] + type + role`，并保留 ordered 输入；不照搬视频专属查询 URL。
2. 图片接受 `prompt + images[]`，同一路由覆盖文生图和参考图；不按 MiniMax 再拆 /images/edits，降低客户端分支。每项素材为 `{url, name?}`。
3. 借鉴 MiniMax 尺寸互斥规则：`ratio + resolution` 与 `resolution=custom + width + height` 二选一，后者禁止 ratio。不默默忽略冲突或舍入不合法尺寸。
4. 图片 `n` 为准确数量，保留每个产物实际 seed；不用方舟 max_images 上限替代 n。部分失败保留成功产物，status=failed，error.details 列出失败的 0 基输出索引。
5. 借鉴 MiniMax `revised_prompt` 的可观测性：任务详情给出 Context IR 最终提示词、素材理解与编排、规范化字段、ComfyUI 提交结果。
6. 不采用图片同步、SSE、水印、供应商临时链接直接交付、云端账单字段、HTTP 回调、服务优先级、任意工作流透传、供应商文件协议 mm_file://。
7. 当前 H3 的 1–15 秒/步长 1、360P、尾帧单独生成、参考素材能力继续来自本地模型配置。不复制 MiniMax 云端 4 秒起步、768P/2K 等配额。
8. 本轮不加入独立 IR 预览或“基于供应商 task_id 再生成”接口。IR 由模型配置控制；重新生成在客户端回填参数后，用新幂等 key 创建任务。若未来需要先审阅 IR 再生成，可单独设计预处理资源，避免把它假装成成片任务。

## 请求与能力校验

- `model` 必填；选择直通、在线 IR 或本地 IR 模型，不额外开放请求级 LLM 凭据、system_prompt 覆盖或 IR 开关。
- 公共字段：model、ratio、resolution、width、height、seed、workflow_id、parameters、metadata。
- 视频：content（恰好一个非空 text）、可选 mode、duration、generate_audio、sampling_profile、ref_image_size。mode 可从 role 推导；显式值冲突则 422。
- 图片：prompt、negative_prompt、images、mask、n、output_format。mask/negative_prompt/n/format 等都必须由模型明确支持；草案列出字段不表示现有后端已实现。
- 视频首帧和尾帧各最多一张，不与 reference_* 混用；全能参考至少有一张图片或一个视频；数量、尺寸、格式、时长按模型能力校验。
- 素材支持 HTTP(S) 和带 MIME 的 data URI；裸 Base64 先由客户端适配。允许服务器可达的本地 HTTP 地址，不接受客户端 file:// 和磁盘路径。引用本网关的 inputs/outputs URL 时走内部授权读取，不把网关 API Key 发到外部 URL；下载外部媒体也不继承客户端鉴权头。
- 数量/大小/类型/采样方案等约束按模型与服务配置，不把一家供应商限制硬编码为整个网关上限。
- 标准 JSON 字段禁止额外 key；`parameters` 仅按该模型公开 JSON Schema 2020-12 放行，不能作为绕过标准字段校验的通道。声明为 disabled 的特性也不能放入 parameters 偷渡。
- `workflow_id` 明确给定后不得由 IR 改选；IR 关闭只允许一个工作流，IR 开启可配置多个。公开 API 不返回工作流节点 JSON 和 ComfyUI/LLM 凭据。
- 视觉素材必须先理解再写提示词；视频抽帧网格及局限记录在 media_observations。当前不引入音频理解；音频素材可按模型能力转交生成器，理解记录明确 skipped，不能据频谱编造语义。
- 直通模型保留原始提示词。IR 不得修改显式指定的尺寸、时长、种子等生成参数；最终全部字段保存在 normalized_request。

## 可靠性和状态

`queued → running → completed / failed`；活动任务显式取消：`queued / running → cancelling → cancelled`。已经确认的终态不可逆。取消操作失败时保留 cancellation.error 并继续追踪实际执行；不得仅因 HTTP 接受取消就把状态标为 cancelled。

stage 细分素材准备、理解、写提示词、图映射、等待后端、生成、保存；不把 IR 阶段当独立生成任务。上游接单状态未知用 stage=submission_unknown，按回执核对，禁止盲目二次提交。终态失败允许保留部分 outputs。取消与完成竞态采用原子终态提交：在停止确认前真实完成且产物已保存时，可从 cancelling 转为 completed；取消确认一旦落盘，后到的回执不得改写 cancelled。

- Idempotency-Key 必填、最多 200 个 ASCII 非空白字符；身份+方法+路径为作用域，相同 key 不得重复入队。
- 幂等至少持久化 24 小时，跨重启；同 key 不同参数 409；已删除任务在去重窗口内返回 410，不复活。
- 先保存任务与幂等记录，再做耗时下载、理解和生成。参数错误 422 无任务，前端保留输入与重试按钮。
- 同一任务更新 version 递增，前端按 task_id+version 接收；session_id 只负责关联，不得将另一会话结果写入当前消息。
- 查看详情、路由切换、关页、断网、停止轮询不发取消。取消请求仅由用户点击停止或明确 API 调用触发。
- 取消同时适用于图片/视频、IR/Comfy 阶段。仅对该任务的 ComfyUI prompt_id 发停止；不可使用可能误伤其他任务的全局中断。
- 已完成任务再收到取消，返回原 completed。DELETE 仅可删除终态，活动任务返回 409；不把 DELETE 用作停止按钮。
- 下载地址由网关持久化交付；二进制支持 Range/206/416，任务列表不塞原始媒体和执行大对象。
- 历史详情中的 original_request 保留原始输入；重新生成使用 inputs 里的持久化素材 URL，避免原始外部链接过期。

## 旧字段迁移（下一实施阶段）

| 旧字段或地址 | 新契约 |
|---|---|
| POST /v1/videos | POST /v1/videos/generations |
| /v1/videos/{id} 与 /v1/tasks/{id} 别名 | 只保留 /v1/tasks/{id} |
| /v1/videos/{id}/cancel | /v1/tasks/{id}/cancel |
| /v1/videos/{id}/content | /v1/tasks/{id}/outputs/{output_id} |
| prompt（视频） | content 中唯一 text 项 |
| images / videos / audios / firstFrame / lastFrame / referenceOrder | 有序 content + 明确 role；各类型从 1 编号 |
| duration / seconds | 只留 duration（绑定层可映射到 seconds） |
| generateAudio | generate_audio |
| workflowId | workflow_id |
| acceleration / sampling_profile | sampling_profile |
| other.ref_image_size | ref_image_size |
| other 与任意 extra | 已声明的 parameters |
| in_progress | running；成功仍是 completed |
| video_url | outputs[].url |
| /events、cancel_on_disconnect、水印、stream | 新协议不提供 |

后续需修改服务实现、聊天轮询/持久化和 Toonflow .ts 导出，再做真实图像/视频/取消端到端测试。Toonflow 可以分别实现 generateImage/generateVideo，再共享任务轮询和取消逻辑；供应商元数据和 models 继续用字面量。协议通过不等于已经实机生成。

## 开发校验

```powershell
uv pip install --python .venv\Scripts\python.exe --target artifacts\api-design\tooling "openapi-spec-validator>=0.7,<0.8" "Markdown>=3.7,<4"
.\.venv\Scripts\python.exe docs\api-design\export.py
.\.venv\Scripts\python.exe docs\api-design\render.py
.\.venv\Scripts\python.exe docs\api-design\validate.py
.\.venv\Scripts\python.exe -m pytest tests\test_api_contract.py -q
```

工具依赖只装在忽略目录，不更改生产依赖。

## 来源与验证边界

- MiniMax 图片指南：https://platform.minimax.cn/docs/guides/image-generation
- MiniMax 视频指南：https://platform.minimax.cn/docs/guides/video-generation
- MiniMax H3 创建：https://platform.minimax.cn/docs/api-reference/video-generation-v2-create
- MiniMax H3 查询：https://platform.minimax.cn/docs/api-reference/video-generation-v2-query
- MiniMax H3 删除：https://platform.minimax.cn/docs/api-reference/video-generation-v2-delete
- MiniMax H3 Context IR：https://platform.minimax.cn/docs/api-reference/video-generation-v2-h3-context-ir
- 方舟官方文档与快照：`../api-reference/volcengine-ark/README.md`
- 当前网关依据：models.py、capabilities.py、workflow.py、tasks.py、main.py 和 context_ir.py。

实际验证仅覆盖契约模型校验、示例、OpenAPI 生成和预览页面。模型能力动态校验、幂等存储、任务状态机、下载 Range 和取消行为属于待实施要求，预览 stub 不会执行它们。
