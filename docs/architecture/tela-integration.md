# Tela 接入与多引擎配置规划

> 接入已实现。实际配置字段、接口、兼容边界和验收命令见 [Tela API 接入指南](../tela.md)。本文保留方案选型与后续演进建议，示例反映设计阶段的设想。

2026-12-31 · 初始架构提案 · 调研基线为 [sfumato-ai/tela v0.6.3](https://github.com/sfumato-ai/tela/releases/tag/v0.6.3)

## 1. 建议先做的决定

| 决策 | 建议 | 何时调整 |
| --- | --- | --- |
| 正式接入 | 网关直连 GPU 主机上的 `tela serve`，与 ComfyUI 并列 | 若目标始终是让一张既有节点图用上 Tela，只交付工作流模板即可 |
| 试点 | 新增 `minimaxh3-tela`，先跑 H3 FL2VA 文生视频，再加首帧 | 没有 FL2VA 权重时，用已装的 Ref2VA 和一张参考图做同一套验证 |
| 配置 | 生成后端管连接，生成模型管公开能力，执行方案管参数映射。沿用管理台和 SQLite | 同一模型确实需要多个可互换实例后，再做实例池 |
| 兼容 | 现有模型 ID、工作流、IR 变体、HTTP、MCP、Toonflow 均保留 | 两条路径的能力和输出验收通过后，才考虑增加共用模型别名 |
| 名称 | 保留 **ComfyUI2API**。直连版发布时用副标题“支持 ComfyUI 与 Tela 的图像和视频生成网关” | 完成纯 Tela 安装、升级与恢复验收后再评估独立品牌 |

首版的完成标准是用户能在工作台选中一个 Tela 模型，提交视频，查看进度，取消或下载结果。网关重启后，有上游 ID 的任务能接着查询，没有可靠回执的任务不会自动重发。停止 ComfyUI 后，Tela 仍能独立服务。

## 2. 三条接入路径各自解决什么问题

| 路径 | 部署与运行 | 网关能控制什么 | 推荐用途 |
| --- | --- | --- | --- |
| 每次启动 `tela render` | 执行端需要二进制、GPU、权重和本地文件，进程之间不能直接复用常驻模型 | 需自行管理子进程、输出文件、退出码、取消与孤儿进程，远程执行还需要常驻代理 | 管理员用 `tela doctor --json` 排障、用 CLI 做基准和离线复现。首版不在 Web 服务中启动命令 |
| 直连 `tela serve` | GPU 主机长期运行服务，网关仍可用现有 CPU 容器。可复用模型和缓存 | 直接获取视频任务 ID、进度及产物，可区分提交、查询、下载和清理故障。图片需要单独处理同步响应 | 正式后端，支持只安装 Tela 的部署 |
| ComfyUI + Tela 节点 | 复用现有工作流导入、输入绑定与输出回收，依赖节点包和图版本 | 网关通常只拿到 ComfyUI prompt ID，节点内部执行情况需另行验证 | 已经有前处理、控制节点、合成、超分、后处理的图，或先验证画质 |

[官方节点](https://github.com/sfumato-ai/tela/blob/v0.6.3/comfyui/README.md)也会请求 `tela serve`。视频节点负责创建、轮询、下载和删除远端任务。纯 H3 生成走该路径会多一层队列和一套临时文件管理。需要保留画布处理时，这笔成本有价值。[第三方 Mie-Tela](https://github.com/MieMieeeee/ComfyUI-Mie-Tela)还有本机运行方式，应按具体节点包记录依赖。

**想先用节点试跑时**，在 ComfyUI 内验证输入与最终保存节点，导出 API 格式 JSON，导入为独立测试模型。明确绑定文本、种子、尺寸和素材，确认 `/history` 中有网关能取回的最终文件。测试停止任务时 GPU 是否真的停止。服务密钥留在受控部署环境中，避免写入会导出和审计的工作流。能复用现有图协议就沿用 ComfyUI 执行器，无需注册第三类后端。

## 3. 在当前代码的哪些位置拆分

目前默认配置包含 `minimaxh3`、`minimaxh3-context-ir` 和 `minimaxh3-local-context-ir`。三者可继续使用原工作流。试点单独上线，方便同参数比较、独立停用，也避免现有客户端在相同模型 ID 下得到另一种采样行为。

```mermaid
flowchart TD
    Clients["工作台 / HTTP v1 / MCP / Toonflow"] --> Accept["鉴权、幂等、模型与能力校验"]
    Accept --> Queue["SQLite 任务与队列"]
    Queue --> Prepare["准备素材、比例、可选 Context IR"]
    Prepare --> Plan["确定执行方案并保存快照"]
    Plan --> Comfy["ComfyUI 执行器"]
    Plan --> Tela["Tela 执行器"]
    Comfy --> Graph["上传素材、绑定 API JSON、追踪 prompt ID"]
    Tela --> Video["视频任务 ID、轮询、下载"]
    Tela --> Image["图片响应、保存单张结果"]
    Graph --> Output["校验、原子落盘、发布、审计"]
    Video --> Output
    Image --> Output
    Output --> Results["统一任务与产物地址"]
```

| 当前依赖 | 建议的改动 |
| --- | --- |
| [受理与幂等](../../src/comfyui2api/services/acceptance.py)、[视频规范化](../../src/comfyui2api/workflows/normalization.py)、[图片规范化](../../src/comfyui2api/workflows/images.py) 进入生成前已要求工作流路径或 JSON，并展开 ComfyUI 连接 | 提取共同输入校验、尺寸解析和素材角色。受理时固定候选方案与模型版本，保留已有幂等指纹算法。连接密钥仅在执行时解析 |
| [Context IR](../../src/comfyui2api/prompting/context_ir.py) 选完工作流还写入 ComfyUI 地址、凭据和输出节点 | IR 只读脱敏的方案 ID、用途、模式和参考序号，返回提示词与候选 ID。由网关校验并冻结最终方案。显式 `workflow_id` 优先 |
| [模型目录](../../src/comfyui2api/workflows/model_catalog.py) 固定返回 H3 采样和参考尺寸，[变体](../../src/comfyui2api/workflows/variants.py) 按 ComfyUI 实例过滤 | 从同一个解析器生成目录、提交校验、管理台预览、MCP 和 Toonflow 元数据。保留 LLM 选项顺序和 `:ir:` 变体 ID |
| [任务管理](../../src/comfyui2api/generation/manager.py)、[提交](../../src/comfyui2api/generation/submission.py)、[取消](../../src/comfyui2api/generation/cancellation.py)、[重试](../../src/comfyui2api/generation/retry.py) 判断 `comfy_prompt_id` | 由执行器判断提交状态、上游句柄与恢复动作。原有查询 history、queue、分片超分和节点判断留在 ComfyUI 分支 |
| [结果保存](../../src/comfyui2api/generation/outputs.py) 依赖 `ComfyOutput`，发布时写入 prompt ID | 抽取通用产物描述和发布事务。小结果可传字节，大视频流式写到任务目录的临时文件。保留旧视频下载所需的 `video_path` |
| [启动](../../src/comfyui2api/main.py)、[就绪检查](../../src/comfyui2api/api/routes/health.py) 和 [MCP 健康信息](../../src/comfyui2api/mcp/tools/discovery.py) 依赖主 ComfyUI 客户端 | 按已配置后端创建客户端，允许零个 ComfyUI 实例。多引擎模式下检查可服务的模型，按实例展示故障 |

按[现有依赖规则](../../scripts/quality/boundaries.py)组织代码。连接和回执的公共类型放在 `core/`，纯参数转换放在 `workflows/`，HTTP 封装放在 `clients/tela.py`，执行器和恢复策略放在 `generation/`，由 `main.py` 组装。保留一个 TaskManager、一套任务表和结果目录。先用两个明确注册的执行器，无需动态插件加载、额外消息队列或新的服务进程来管理 Tela。

## 4. 用户以后怎么配

维持 [`.env.example`](../../.env.example) 约定。网关环境变量只放部署、数据目录、认证、超时、并发和全局限制。实例、模型、指南、执行方案由管理台保存到 SQLite。旧 `COMFYUI_*` 只用于兼容，避免再加成套 `TELA_MODEL_1`、`TELA_MODEL_2`。GPU 机器上的 Tela 启动参数由其运维环境管理。

| 管理台 | 公共项 | ComfyUI | Tela |
| --- | --- | --- | --- |
| **生成后端**，由“ComfyUI 实例”扩展 | 名称、类型、服务根地址、认证、代理、TLS、启停、资源组、并发上限 | 沿用现有队列、显存、版本探测 | 连通性、就绪、凭据可用性、已安装模型、显存与队列分开显示 |
| **生成模型** | 对外 ID、媒体类型、模式、默认值、上限、扩展参数、模型指南、Context IR 与有序 LLM 选择 | 原模型和预设原样显示 | 从探测到的权重创建草稿，管理员确认能力后发布 |
| **执行方案**，在模型编辑器内 | 方案 ID、名称、用途、绑定后端、启用状态 | 继续编辑 API JSON、输入绑定、输出节点和实例覆盖 | 选上游模型、采样预设，配置经过校验的字段。无需导入 JSON 或填写节点 ID |
| **模型指南和 LLM** | 复用现有提示词、Skills、素材理解、直通及 IR | 保留模型专属指南 | H3 复用 `minimax-h3`，图片用对应图片指南。Tela 不加入 LLM 提供商列表 |

日常流程是“添加后端 → 测试连接 → 选择已安装的模型 → 套用模板 → 预览公开能力 → 试生成 → 启用”。刷新权重目录只更新发现结果，不自动发布、换权重或删除已有模型。变更地址或类型时提示受影响的模型和未完成任务。

### 配置示例

下列 JSON 展示**拟议的管理配置**，并非现在可直接导入的数据。示例采用网关与 Tela 同主机、同网络命名空间。密钥在后端详情单独填写，读取时只返回是否配置。权重 ID 用该实例的 `GET /v1/models` 返回值。示例只开文生视频，等实测后再扩大范围。

```json
{
  "backend": {
    "id": "tela-gpu0",
    "name": "工作站 A · Tela",
    "kind": "tela",
    "base_url": "http://127.0.0.1:8765",
    "auth_mode": "bearer",
    "token_configured": true,
    "resource_group": "host-a-gpu0",
    "max_inflight": 1,
    "enabled": true
  },
  "model": {
    "id": "minimaxh3-tela",
    "name": "MiniMax H3 · Tela",
    "enabled": false,
    "context_ir_enabled": false,
    "config_json": {
      "media_type": "video",
      "guide_id": "minimax-h3",
      "generation": {
        "modes": ["text"],
        "ratios": ["16:9", "9:16"],
        "resolutions": ["540P"],
        "duration": { "min": 5, "max": 5, "step": 1 },
        "defaults": { "mode": "text", "ratio": "16:9", "resolution": "540P", "duration": 5 }
      }
    },
    "plans": [{
      "id": "default",
      "name": "H3 FL2VA",
      "kind": "tela",
      "backend_id": "tela-gpu0",
      "enabled": true,
      "upstream_model": "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
      "sampling_profiles": { "tela-base25": { "steps": 25 } },
      "default_sampling_profile": "tela-base25"
    }]
  }
}
```

### 用户和 Agent 看到什么

现有 [v1 模型描述](../../src/comfyui2api/schemas/models.py)要求 `workflows` 至少一项，[任务详情](../../src/comfyui2api/schemas/tasks.py)要求 `normalized_request.workflow_id`。因此将真实的执行方案摘要投影成 `workflows[]`，`workflow_id` 仍可选中 `default`。Tela 无需伪造 ComfyUI 图。首版每个 Tela 模型一个方案。保留既有的 ComfyUI 多工作流和 IR 选择规则。

启用示例模型后，客户端照常提交 `POST /v1/videos/generations`，携带 `Idempotency-Key`。同一业务请求重放时沿用该键。图片、查询、取消、重试、下载继续走现有接口。客户端不用知道 Tela 地址、模型文件名、节点 ID 或认证方式。

```json
{
  "model": "minimaxh3-tela",
  "content": [{ "type": "text", "text": "一只纸船漂过清晨的湖面，镜头保持固定。" }],
  "duration": 5,
  "ratio": "16:9",
  "resolution": "540P",
  "seed": 42
}
```

网关按[现有尺寸算法](../../src/comfyui2api/workflows/aspect_ratio.py)将 540P、16:9 解析成 960×544。直通路径对 Tela 发出的 `POST /v1/videos` 预期如下。此处的 25 步是独立预设，不能据此认定与原图的 LoRA、采样器和输出效果相同。

```json
{
  "model": "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
  "prompt": "一只纸船漂过清晨的湖面，镜头保持固定。",
  "size": "960x544",
  "seconds": 5,
  "seed": 42,
  "steps": 25
}
```

### 能力和路由规则

- 对外能力取网关协议、适配器已验证能力、已安装模型能力和管理员配置的交集。远端卡片缺少细节时用实测模板收窄。列表、单模型详情、创建任务和编辑器必须共用同一套校验。实例停用后隐藏对应方案，临时离线则保留配置和故障原因。
- 避免把 [`h3-larry6` 和 `h3-native25`](../../src/comfyui2api/workflows/builder.py) 直接解释成步数。采样方案、默认值和 `ref_image_sizes` 改为逐模型声明。无参考能力时参考上限为零，去掉不适用的默认值，不能继承 9/3/3。未声明或无法映射的参数在受理前返回 422。
- 保留 `parameters_schema` 的封闭校验。ComfyUI 继续验证每个参数的节点绑定，Tela 逐项绑定到允许的请求字段并限制范围。拒绝任意命令行选项、文件路径、URL、凭据和覆盖标准字段的参数。明确的请求值优先于模型默认值，部署级配置不能被请求改写。
- IR 可在管理员允许的方案中选取，不能选服务器、切换引擎或提供密钥。首版不在同一模型内混排两种引擎，不做跨引擎自动重试。需要 IR 时用独立的 `minimaxh3-tela-ir` 配置验证变体枚举及 `context_ir=false`，保持直通入口可发现。
- 如未来要合并同一 H3 的多种模式，可在一个 Tela 方案内按素材角色确定 FL2VA 或 Ref2VA。只有模式、尺寸、时长、采样、参数语义和失败处理都相容的实例才能共用路由池。提交后绑定原实例，直至终态。

## 5. Tela 接口与任务可靠性

按 [v0.6.3 服务协议](https://github.com/sfumato-ai/tela/blob/v0.6.3/docs/cli.md#persistent-server--tela-serve)设计独立客户端。虽然部分路径与 OpenAI 风格相似，网关仍负责请求转换、持久化和结果发布。服务根地址不带 `/v1`，保留反代前缀。

| 目的 | Tela 请求 | 网关处理 |
| --- | --- | --- |
| 探测 | `GET /health`、`/readyz`、`/v1/models` | 前两项检查进程状态和就绪，最后一项带凭据读取模型。健康探测通过不能证明鉴权或推理成功 |
| 视频创建 | `POST /v1/videos` | 发送 JSON 或 multipart。收到 202 和非空 ID 后立即持久化，再进入轮询。禁用客户端和反代对创建请求的透明重试 |
| 视频追踪 | `GET /v1/videos/{id}` | `queued` 对应等待后端，`in_progress` 对应生成。尊重轮询提示，失败退避。首版用轮询，SSE 和预览后置 |
| 结果回收 | `GET /v1/videos/{id}/content` | 上游完成后进入 `saving_outputs`。临时文件校验和探测通过后原子替换，SQLite 发布成功才报 100%。下载失败可只重试下载 |
| 取消或清理 | `DELETE /v1/videos/{id}` | 取消和清理是两种意图。清理只在本地发布成功后执行，失败留待重试或过期回收，不回滚已完成任务 |
| 图片生成与编辑 | `POST /v1/images/generations`、`/v1/images/edits` | 上游用同步响应，网关对外依旧返回任务。先支持单张，后续按张提交并保存断点。URL 方式只允许从已绑定后端取回图片，校验路径、类型与长度 |

### 重启、取消与幂等

[现有 ComfyUI 提交逻辑](../../src/comfyui2api/generation/submission.py)可以先保存候选 prompt ID，再查队列和历史。Tela 的[视频 ID 在服务端生成](https://github.com/sfumato-ai/tela/blob/v0.6.3/native/src/serve/videos.cpp#L317-L359)，[`X-Request-Id`](https://github.com/sfumato-ai/tela/blob/v0.6.3/native/src/serve/http.cpp#L556-L571)用于跟踪，未见按这个值去重或找回视频的协议保证。网关 `Idempotency-Key` 保证同一请求取回同一本地任务，无法单独保证 GPU 恰好执行一次。

| 现场 | 恢复策略 |
| --- | --- |
| 尚未发起 POST | 可恢复准备阶段。发出请求前先持久化本次尝试、目标实例、请求摘要、`submitting` 和关联 ID |
| 请求可能已发送，ID 尚未落库 | 进入已有 `submission_unknown` 阶段。若无可验证回执，结束为 `failed / UPSTREAM_SUBMISSION_UNKNOWN`。启动恢复、普通重试和刷新 IR 都不能绕开。提示核查上游，明确重新生成时使用新幂等键。不能凭时间和相似提示词认领任务 |
| 已保存视频 ID | 网关重启后从原实例查询，跳过素材上传和 IR。凭据可轮换，实例地址变化则阻止误查。暂时断网继续退避。上游 404 先核查实例与已保存文件，确认不可恢复后报告丢失，避免自动重算 |
| 用户在提交过程中取消 | 先写取消意图，允许回执在 `cancelling` 下按尝试号落库，再处理准确的 ID。不可因本地 ID 为空就认定未提交。浏览器关闭或 MCP 断线不触发取消 |
| 已知 ID 的视频取消 | 先查是否已完成。已完成优先回收。仍在运行时发定向 DELETE，匹配 ID 且明确删除成功才确认远端作业已删除。409 说明本次未能删除，继续追踪或报告取消失败。无确认的 404 或超时不能冒充成功 |
| 文件已写，数据库尚未发布 | 从关联到同一尝试的文件和回执恢复，校验后补发布。使用现有任务锁和条件更新解决并发，终态不能被迟到的下载覆盖 |
| 同步图片连接中断 | 先查是否有已保存结果或可恢复的下载句柄。没有凭证时按结果不明处理。主动取消时关闭网关到 Tela 的连接，区别记录本地停止与上游确认，绝不伪造可查询的视频 ID |

特别注意[视频删除实现](https://github.com/sfumato-ai/tela/blob/v0.6.3/native/src/serve/jobs.cpp#L766-L810)。上游在查询和删除之间可能完成，DELETE 也可能移除刚完成的文件。界面应说明停止可能丢弃尚未保存的结果。远端接受删除与 GPU 已释放是两个事件。上游内部取消还可能在[对外状态](https://github.com/sfumato-ai/tela/blob/v0.6.3/native/src/serve/jobs.h#L43-L45)表现为 `failed`，应结合本地取消意图和回执判断。禁止通过 `/free`、清空整个队列或杀进程取消单个任务。

已知上游明确拒绝入队（例如 Tela 自身队列满的 503）才可以按 `Retry-After` 限次重试。代理 502/503、读超时和缺失 ID 均可能发生在接单之后。现有对外 [TaskStatus 和 TaskStage](../../src/comfyui2api/schemas/common.py) 无需新增枚举，内部尝试状态单独存储。

### 媒体与推理参数

下表结合 [Tela 服务字段说明](https://github.com/sfumato-ai/tela/blob/v0.6.3/skills/tela/tasks/serve.md)与网关现有协议给出映射建议。支持范围以对应版本、权重和目标机器上的验收结果为准。

| 网关输入 | Tela 映射与验收 |
| --- | --- |
| `model`、`prompt`、`content` | 公开模型映射到绑定的权重 ID。直通保持文本，IR 使用最终提示词。保留原顺序及同类素材 1 起始编号，验证 `<Picture N>`、`<Video N>`、`<Audio N>` 对应关系 |
| 首帧、尾帧及参考 | 用 `first_frame`、`last_frame` 表达关键帧，用 `refs` 或等价的有序上传表达参考。逐项验证传输格式和权重支持。尾帧单独输入、音频参考、引导视频原音均单测。参考音频与生成音轨是两种能力 |
| `duration`、`ratio`、`resolution` | 传 `seconds` 或 `frames` 二选一，尺寸传 `size`。先保留网关整数秒协议。按模型帧对齐规则比较请求秒数、回执和 ffprobe 实际帧数、时长、音轨，不承诺秒数精确相等。长视频另行评估当前 15 秒校验 |
| `seed` | [现有契约](../../src/comfyui2api/schemas/common.py)允许 0，[Tela 将 0 视为随机](https://github.com/sfumato-ai/tela/blob/v0.6.3/docs/cli.md#core-flags)。试点省略时网关一次生成正种子并持久化。显式 0 先对 Tela 返回带说明的 422，在模型描述和表单标注限制。ComfyUI 保持原行为 |
| 图片、蒙版与批次 | 参考或蒙版使用 edits，校验遮罩极性、尺寸和图片数量。验收 `n=1` 后再开放批量，沿用已保存图片和逐张 seed 的策略，测试种子递增回绕。无可验证映射的负面提示词、格式或蒙版选项不展示 |

网关先按现有流程将 URL、上传或 data URI 素材落到任务目录，再传给 Tela。优先 multipart，结构复杂的小素材可用 data URI。不要依赖两台主机共享磁盘。网关默认媒体限制为 512 MiB，Tela [默认整个请求体为 256 MiB](https://github.com/sfumato-ai/tela/blob/v0.6.3/docs/cli.md#server-flags)。需要按序列化后的合计大小预检，计算 base64 膨胀、multipart 开销和反代上限，过大时给出可操作的错误。

## 6. 管理台、数据库和兼容迁移

### 一次只改一层

1. **先统一读写接口**。增加 `/admin/generation-backends` 与 `/admin/generation-models`，接入统一的实例探测、模型预览和配置校验。旧 `/admin/comfyui-instances`、`/admin/video-models` 只操作可兼容的 ComfyUI 记录，按 ID 的读写和删除也要检查类型。新旧入口共同操作同一条记录。[`/admin/bootstrap`](../../src/comfyui2api/api/routes/admin/dashboard.py) 增补 `generationBackends`、`generationModels`，旧键保留兼容视图。
2. **先扩列，暂缓物理改名**。沿用现有 [SQLite 升级机制](../../src/comfyui2api/persistence/database.py)，配合[列白名单](../../src/comfyui2api/persistence/configurations.py)和类型化读写。旧数据默认按 ComfyUI 解释，绝不按 URL 或端口猜测类型。维护单一配置来源，避免双写。
3. **逐个迁移调用方**。先在 ComfyUI 上跑通通用执行入口并做零行为变化回归，再接 Tela。后续如需把表物理改名，单独处理数据迁移、脚本和降级工具，不与启用新引擎绑定发布。

| 位置 | 首版存储提案 |
| --- | --- |
| `comfyui_instances` | 加 `kind DEFAULT 'comfyui'`、`options_json`，后者只放并发、资源组、超时等非密钥配置。复用地址、认证、代理、TLS 与既有凭据列，仓储层对外统一为 token 写入与配置标志。类型创建后不可原地修改 |
| `video_models` | 加 `execution_json` 可空列。NULL 表示继续按原有 `workflows_json`、默认实例与工作流实例覆盖解析。Tela 存带版本和类型的 `plans`，复用公共 `config_json`、IR、指南和启停。旧非空字符串列只在存储层填空串，`workflows_json` 留空数组，阻止旧逻辑自动补默认图。两种载荷互斥 |
| `tasks` | 加可空的 `backend_kind`、`backend_id`、`upstream_job_id`、`submission_state`、`attempt_no`。已有 `comfy_prompt_id` 仍供旧任务读取，ComfyUI 新任务在同一事务维护兼容值。Tela 绝不填此列。按单张图片或分片推进当前断点，历史尝试写事件 |
| `request_json` 与审计 | 保存去密钥的方案快照、实例标识及地址指纹、已解析参数、上游模型和版本、输出索引。凭据从实例取。只允许明确的摘要字段进入详情、归档与日志，验证旧任务反序列化与嵌套脱敏 |

**三个容易遗漏的迁移点**

- [启动时的实例迁移](../../src/comfyui2api/persistence/instances.py)会扫描所有缺少 `comfyui_instance_id` 的模型。显式排除新执行方案，调整引用检查、停用及删除保护、旧 URL 去重和 [默认模型初始化](../../src/comfyui2api/persistence/defaults.py)。新安装提供空目录或 ComfyUI 示例选项，纯 Tela 模式不能每次启动都创建 ComfyUI 默认项。
- [模型写入](../../src/comfyui2api/persistence/video_models.py) 和 [前端表单](../../frontend/src/features/models/ModelForm.tsx) 都要求工作流。抽出通用校验和两类编辑器，同时更新实例列表、预设、聊天参数、历史恢复、[阶段文案](../../frontend/src/lib/api.ts)、请求详情及 ZIP 导出。主界面显示“提交生成任务”“生成中”，详情显示实际后端、方案和脱敏回执。
- [任务存储](../../src/comfyui2api/persistence/tasks.py)的 `recover_in_progress`、`request_cancel`、`retry_failed` 和 [任务查询](../../src/comfyui2api/services/task_queries.py) 都要一起更新。新取消结果用通用 `upstream`，兼读 `cancel_json.comfyui`。现有 `update_if_active` 拒绝在取消中写入，需专门的“只登记本次回执”条件更新，不能放开所有写入。

### 部署和资源分配

同机验证可参考下列启动命令，要求对应权重、编码器和 VAE 已就位。请在仓库外的受控目录准备密钥文件并从该目录运行命令。网关只发送 HTTP 请求。示例中的 120 秒为空闲卸载的试验值。

```sh
tela doctor --json
tela serve --listen 127.0.0.1:8765 --checkpoint minimax_h3_fl2va_pruned_int8_convrot.safetensors --api-key-file ./tela.key --start-free --idle-unload-seconds 120
```

- 网关继续 Docker Compose 部署，Tela 作为 GPU 主机上的独立服务运行，单独锁版本、更新和回滚。设备、量化、模型目录、显存预算和启动 LoRA 由 Tela 管理。已有权重可先用 [`COMFYUI_MODELS` 只读查找](https://github.com/sfumato-ai/tela/blob/v0.6.3/docs/cli.md#model-directory--weights)验证兼容性。只加载已确认的模型，避免首版把下载、编译和驱动管理引入网关。
- 原生同机可用 `127.0.0.1:8765`。容器访问宿主机要使用容器可达的地址（如 Docker Desktop 的 `host.docker.internal`），并核实监听接口和防火墙。同一 Compose 网络可用服务名。远程部署建议私网、TLS 和独立 Bearer 密钥。[`--api-key-file`](https://github.com/sfumato-ai/tela/blob/v0.6.3/docs/cli.md#server-flags) 保护业务路由，健康与指标接口仍需网络隔离。默认不开本地路径访问。
- 网关继续作为主队列。当前默认 `WORKER_COUNT=1`，试点保持每个 GPU 资源组同时一个任务。同卡的 ComfyUI 和 Tela 显式加入同一组，包括经节点间接调用 Tela 的图。串行能避免本进程并发提交，无法消除已驻留权重或其他客户端的显存占用。测试 `--start-free`、`--idle-unload-seconds` 和切换峰值，优先使用独立显卡或明确卸载策略。
- 多卡需要并行时再提高 Worker 数。按可用资源组派发，避免多个 Worker 都在等待同一张卡。重启后优先登记未完成作业。对同一物理卡上的外部任务只可观测，不承诺全局互斥。遇到提交结果不明时核实资源占用，暂停该卡自动补发。
- [Tela 默认保留已完成视频 3600 秒](https://github.com/sfumato-ai/tela/blob/v0.6.3/docs/cli.md#server-flags)，队列或磁盘压力可更早淘汰。尽快下载，设置覆盖预期停机窗口的保留时间并监控空间。不能把网关任务超时当成上游保留期，也不能假设只指定工作目录即可恢复 Tela 重启前的内存作业。
- `/healthz` 检查网关进程。多引擎 `/readyz` 要求存储与 Worker 就绪，且至少一条已发布模型的执行路径可用。部分后端故障按实例展示，保留单 ComfyUI 部署的响应兼容。管理台在空配置下仍能打开。

## 7. 实施顺序与验收

人日是单人开发的初步估算，假定已有能运行 H3 的 GPU 环境和权重。验证阶段结束后应按实际接口差异重新估算。无需等图片、长视频或改名完成才发布视频试点。

| 阶段 | 交付 | 通过条件 | 估算 |
| --- | --- | --- | --- |
| 0 · 协议与基准 | 固定 Tela 版本和权重，录制脱敏响应样本，跑通一条视频及取消 | 能从网关部署环境请求、取回可播放文件。确认任务 ID、删除、认证、超时、帧数和显存占用 | 0.5–1 人日 |
| 1 · 提取公共逻辑 | 定义执行方案、回执、产物和恢复动作，把原 ComfyUI 路径包入执行器 | 旧库重复启动、三套 H3 入口、原工作流、IR、超分分片、取消和重试回归通过 | 2–3 人日 |
| 2 · Tela 视频 | 实现客户端、实例探测、配置持久化、视频创建与恢复、下载和取消 | 直通文生视频可用，模拟丢失回执和网关重启没有重复提交。首帧在实测通过后启用 | 2–4 人日 |
| 3 · 试点上线 | 管理台新增 Tela、模型预设和日志，完成纯 Tela 启动、MCP、Toonflow、备份与回滚 | 用户无需修改数据库或上传节点图即可配置，停用 Tela 后原模型仍可用 | 2–4 人日 |
| 4 · 逐项扩展 | 优先 IR 和多参考，再按使用量做图片、蒙版、批次，最后评估长视频、超分和预览 | 每项均有独立能力开关、素材样例、错误处理和真实产物验收 | 每项另估 |

阶段 0–3 合计约 **7–12 人日**。若阶段 0 的对照结果显示现有图需要不可替代的节点，先将该图留在 ComfyUI，优先直连能独立完成的任务。若唯一诉求已经由节点模板满足，可以在这一步结束。

**第一轮建议用同一组素材比较**。记录权重、量化、LoRA、采样器、步数、输入、尺寸、目标时长和正种子。先对照裸 Tela HTTP 与网关直连的额外开销，再比较现有 ComfyUI 路径。节点方案仅在确实需要复合图时加入。分别记录冷启动、连续运行、上传、排队、推理、下载、峰值显存、产物时长、音画同步和主观画质。若两端权重或采样条件不同，分开报告。性能数据由目标设备实测。

### 发布前检查表

- [ ] 复制旧库做两次升级。对比模型 ID、LLM 顺序、工作流覆盖、停用实例、请求日志、会话与历史产物。新装纯 Tela、单 ComfyUI、两者混合各跑一次冷启动。
- [ ] 用 HTTP 模拟服务覆盖 401、413、明确队列满、未知提交、回执已存后断网、错误实例、过期 404、取消 409、下载中断、磁盘写失败、发布后清理失败。分别断言上游 POST 次数、任务版本和已有结果不丢失。
- [ ] 在真实 GPU 上验证文本、首帧、首尾帧、尾帧单独、图视频音频混合顺序和 IR 直通。边界样例覆盖 1、5、15 秒，360P、540P、自定义尺寸以及 seed 0。未开放的组合应明确拒绝。已开放的组合检查实际时长、尺寸、音轨、可下载性和同卡切换。
- [ ] 验证 HTTP 与 MCP 重放同一幂等请求只生成一次。关闭页面、取消、服务重启与下载同时发生时，不能误停其他任务。重新导出 Toonflow 适配器后可发现新模型，旧适配器和旧模型仍可使用。
- [ ] 扫描请求详情、模型目录、MCP、导出 ZIP、快照及异常消息，确认不含新凭据、鉴权头、内网地址或宿主机路径。按[质量门禁](quality-gates.md)运行 `uv run --locked python scripts/verify.py`，核对生产 OpenAPI 快照和前端构建。

### 回滚

上线前用 SQLite 一致性备份和媒体目录快照做恢复演练。试点模型默认停用，验证后显式发布。遇到异常先停用新模型，停止新提交，原实例仍可查询、回收或取消在途任务。确认没有未处理回执或清理项后，再停用实例。保留历史 ID 和产物，用户可切回原 ComfyUI 模型。

回退程序版本另行处理。旧版本会把缺少 ComfyUI 实例的模型当旧数据迁移，也可能重新执行无法识别的排队任务。不能直接让旧程序接管混合库。优先停用试点模型。必须退版本时先停写、导出新增记录和媒体，再用已验证的兼容迁移或升级前备份恢复，并核对备份后的新增数据。

## 8. 项目名称与定位

**当前保留 ComfyUI2API**，与[产品约定](../../PRODUCT.md)一致。试点阶段只在支持列表和文档中说明 Tela。正式上线后，管理台导航改用“生成后端”“生成模型”“执行方案”，仅在 ComfyUI 相关页面使用“节点”“工作流 JSON”等术语。

当全新用户能完全跳过 ComfyUI，且两种后端都成为长期维护对象时，才值得讨论独立品牌。可先用 **MediaGen Gateway** 作为展示名候选，正式使用前另查重名。若主要使用者依旧为 ComfyUI 工作流用户，保留原名和新副标题即可。

即使要改名，也先改展示名、README、产品定位及界面，再单独评估仓库、包名和镜像迁移。保留 `comfyui2api.main:app`、Compose 服务与数据目录、环境变量、Cookie 名、`comfyui2api://` MCP 资源 URI、既有 API 路径、模型 ID 和 Toonflow Provider ID `mediaGateway`。切换品牌无需用户重配客户端。
