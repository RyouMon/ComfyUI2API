# ComfyUI2API

**创意生成 API 网关 for ComfyUI**

ComfyUI2API 把 ComfyUI 导出的 API JSON 工作流封装成可配置的模型，对外提供统一的对话 UI 和 HTTP API。客户端只需要选择模型、提交文本和素材，不需要了解节点图、节点 ID、上传协议或输出节点；网关负责素材接收、Context IR、工作流参数绑定、ComfyUI 任务队列、取消、结果回收和审计记录。

```text
ComfyUI  ->  ComfyUI2API  ->  Toonflow / 其他本地无限画布应用
OtherAPI ->  Toonflow
```

## 主要能力

- Context IR：把自然语言、图片和视频参考整理为工作流需要的结构化输入；
- 视频生成和图像生成：工作流以 ComfyUI API JSON 形式注册，模型层只暴露稳定的业务参数；
- 本地或远程 ComfyUI：每个工作流可配置 ComfyUI 地址、Token、输入绑定和输出节点；
- 持久化任务：任务状态、输入、Context IR 中间结果、最终提示词、实际写入的节点字段、ComfyUI prompt ID 和输出文件都可追踪；
- 统一 API：图片和视频分别创建，统一通过 `/v1/tasks` 查询、取消、下载和删除；接受任务即持久化，支持幂等重试；
- 对话 UI：默认进入生成对话，设置页管理 LLM、生成模型、工作流、模型指南和请求日志；
- OpenAPI / Swagger：`/openapi.json` 下载规范，`/docs` 打开 Swagger UI，管理台开发者页面也提供入口；
- Toonflow：`/admin/export/toonflow.ts` 导出可直接导入的适配器。Provider ID 继续使用 `mediaGateway`，以兼容已经配置的 Toonflow 客户端。

## 生成模型与模型指南

- `minimaxh3`：用户直接提交完整 MiniMax H3 提示词；
- `minimaxh3-context-ir`：在线 LLM 根据自然语言、素材和技能生成 H3 提示词，并选择已启用的工作流；
- `minimaxh3-local-context-ir`：使用本地模型完成同样的 Context IR 流程。

图片模型由管理页面导入当前 ComfyUI 导出的 API JSON：

| 模型 ID | 已配置模式 | 最低分辨率档位 | 指南来源 |
| --- | --- | --- | --- |
| minimax-h3-image | 文本、参考图 | 4MP | MiniMax 官方 Image PE |
| qwen-image-2.1 | 文本、参考图 | 0.25MP | Qwen 官方 prompt_rewrite |
| moss-image | 文本 | 0.25MP | OpenMOSS 官方 Prompt Enhancer Skill |
| anima | 文本 | 0.25MP | 根据官方模型卡整理，非官方独立 Skill |

这些是本机已导出并验收的工作流能力，不等同于基础模型的全部能力。官方指令由配置的 LLM 执行，不会在网关部署官方 PE 模型权重。

```text
生成模型 → 模型指南（Model Guide）→ 系统提示词 + Skills
```

生成模型用 `config_json.guide_id` 引用指南；指南拥有系统提示词和 Skills。每次 IR 只加载这份指南中匹配当前生成模式的已启用 Skill，不读取全局技能。在线和本地 IR 模型可以共用指南，执行用的 LLM 独立配置。关闭 IR 时提示词直接写入工作流。

图片逐张观察，视频按时间抽帧并生成网格供视觉模型理解。音频仅作为生成参考传递；当前不做音频内容理解，不用频谱替代理解。

模型可以绑定一个或多个 ComfyUI API JSON 工作流。关闭 Context IR 的模型只配置一个工作流；开启 Context IR 的模型可以配置多个，Context IR 输出的 `workflow_id` 决定本次任务使用哪一个。

## 启动

源码维护目录是 `D:\Projects\ComfyUI2API`。部署文件和运行配置位于 `D:\Services\infrastructure\ComfyUI2API`，其中 `.env` 不进入 Git，服务数据继续使用现有 Docker 外部卷 `media-gateway-data`。

首次部署时，在部署目录复制 `.env.example` 为 `.env`，按实际环境填写 ComfyUI、LLM 和 Token，然后执行：

```powershell
Set-Location D:\Services\infrastructure\ComfyUI2API
docker compose up -d --build
```

Compose 会从 `D:\Projects\ComfyUI2API` 构建源码，服务运行后管理台仍为 `http://127.0.0.1:19140/`。

管理台：`http://127.0.0.1:19140/`

- 健康检查：`/healthz`
- 就绪检查：`/readyz`
- Swagger UI：`/docs`
- OpenAPI：`/openapi.json`
- ReDoc：`/redoc`
- Toonflow 导出：`/admin/export/toonflow.ts`

现有 Docker 数据继续使用 `media-gateway-data` 卷。这个卷名是兼容层，不能因为品牌改名而删除或新建空卷。

## API

创建接口：

- `POST /v1/images/generations`：提示词、参考图、比例/尺寸、数量、格式等。
- `POST /v1/videos/generations`：content 中传文本及带角色的图片/视频/音频引用，另设时长、比例、分辨率等。
- 创建必须带 `Idempotency-Key`。首次接受返回 202，原样重放返回同一任务（200），相同 key 配不同请求返回 409。
- `GET /v1/tasks`、`GET /v1/tasks/{id}` 统一列出和轮询任务。
- `POST /v1/tasks/{id}/cancel` 只停止指定任务；图片和视频都支持。
- `GET /v1/tasks/{id}/details` 查看输入、素材观察、IR 结果与工作流字段。
- `GET /v1/tasks/{id}/outputs/{output_id}` 下载结果。
- `DELETE /v1/tasks/{id}` 隐藏已结束任务，运行中任务需先取消；底层媒体保留以保护已有引用。

视频工作流支持 1–15 秒整数请求。实际输出帧数由模型工作流对齐，输出的 duration 返回实测时长。旧版视频查询/内容路由仅为历史记录保留，不再使用旧创建或 SSE 接口。

完整字段与模型能力请查本机 `/docs` 和 `/v1/models/{model_id}`。

管理接口包括：

- `/admin/llm-providers`
- `/admin/video-models`
- `/admin/model-guides`（系统提示词与 Skills 归属指南）
- `/admin/requests`
- `/admin/bootstrap`

## 公开项目调研

本项目没有基于 ReCast 的技术栈或 UI 重做；下面的项目用于核对 ComfyUI API 约定和参考可复用的边界。

### 基础协议

- [Comfy-Org/ComfyUI OpenAPI](https://github.com/Comfy-Org/ComfyUI/blob/master/openapi.yaml)：ComfyUI 当前 API 的公开 OpenAPI 定义；
- [Comfy-Org/docs openapi-v2.yaml](https://github.com/Comfy-Org/docs/blob/main/openapi-v2.yaml)：官方版本化 HTTP API，覆盖素材、工作流提交、执行观察和结果获取；
- [Comfy-Org/docs API quickstart](https://github.com/Comfy-Org/docs/blob/main/development/api-development/quickstart.mdx)：官方推荐使用 API 格式 JSON 工作流，并根据输出节点 ID 读取结果。

### 工作流 JSON 封装

- [ComfyUI_Rest_API](https://github.com/hay86/ComfyUI_Rest_API)：ComfyUI 内部插件，用节点标题中的 `$variable` 标记把工作流输入变成 REST 参数，支持文本、文件和 URL。它适合参考“输入绑定表单”和轻量工作流暴露方式，但本身不持久化业务任务；
- [ComfyUI-OneAPI](https://github.com/puke3615/ComfyUI-OneAPI)：通过输入 / 输出标记把复杂工作流简化为一次 API 调用，适合参考参数标记、输出节点整理和 ComfyUI 内部菜单集成；
- [SaladTechnologies/comfyui-api](https://github.com/SaladTechnologies/comfyui-api)：独立的无状态 API server，提供 Swagger、OpenAPI、Webhook、存储后端和可动态加载的工作流端点，适合参考容器化和服务化边界。

### 任务队列和可靠性

- [ai-dock/comfyui-api-wrapper](https://github.com/ai-dock/comfyui-api-wrapper)：FastAPI wrapper，提供异步、同步、SSE 三种提交方式、取消、队列、Webhook、输出上传和多 ComfyUI 后端，适合参考长任务的队列和取消语义；
- [ComfyUI SDK quickstart](https://github.com/Comfy-Org/docs/blob/main/development/api-development/quickstart.mdx)：适合参考客户端的提交、等待和下载流程。

这些项目没有同时提供本项目需要的 Context IR、素材理解、技能 / 系统提示词管理、任务审计、浏览器会话持久化、Toonflow 导出和统一对话 UI。因此 ComfyUI2API 保持自己的业务网关层，只吸收它们在 API 格式、参数绑定、队列、取消、OpenAPI 和结果交付方面的通用做法。

## 会话与任务兼容性

聊天历史和素材保存在当前浏览器的 IndexedDB（`media-gateway-chat-v2`）中；旧版 localStorage 历史会迁移并保留备份。这个内部数据库名和 `media-gateway:*` 会话键属于兼容数据，不随品牌改名改变。

每次发送会先保存用户输入、附件、参数和 assistant 回复，再提交生成接口。进入设置、查看详情、切换会话或刷新页面不会自动取消任务；取消只在用户点击对应任务的停止按钮或明确调用取消 API 时发生。重新生成会恢复原始输入、素材和参数，但不会自动提交。

## 验证

```powershell
npm test --prefix frontend
npm run build --prefix frontend
.\\.venv\\Scripts\\python.exe -m pytest -q
```

本机真实生成结果、探测信息和浏览器截图保存在 `artifacts/image-api-implementation/`。测试摘要与模型来源见 `docs/image-video-acceptance-2026-11-11.md`。
