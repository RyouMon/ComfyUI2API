# 在 ComfyUI2API 中使用 Tela API

网关可以单独连接 Tela，也可与原有 ComfyUI 实例一起使用。现有用户继续用原来的网关 URL、模型 ID 和任务接口。接入验证使用 [sfumato-ai/tela v0.6.3](https://github.com/sfumato-ai/tela/releases/tag/v0.6.3)。

## 启动与配置

1. 在装有权重的推理机独立启动 Tela。启动参数决定默认权重、可用组件和显存策略。确认该实例的 `GET /v1/models` 能列出需要的模型。只要服务支持对应权重，同一个服务就能按请求切换，切换时可能有卸载与加载开销。
2. 在「设置 → 生成后端 → 新增实例」选择 **Tela API**。填写服务根地址，例如 `http://127.0.0.1:8765`，省略 `/v1`。认证选择 Bearer Token，填入 Tela 的密钥。网关部署在容器内时，根地址应从容器内可达。保存后点「健康检查」，确认版本、队列和权重目录。
3. 在「生成模型 → 新增模型」定义公开 ID，例如 `h3-video`。选择媒体类型和刚才保存的后端。第一次可关闭 Context IR 直接生成。需要提示词编排时，再启用 Context IR，并关联模型指南和可用的 LLM 提供商。
4. 在「生成能力」选择模型实际支持的模式。在「执行方案」选择默认权重，必要时为首帧、尾帧、首尾帧或参考素材选择独立权重。图片编辑需开启参考图模式并设置参考图上限。采样参数留空会沿用 Tela 的默认值。
5. 返回对话页生成，或调用下面的 API。后端停用后，关联模型会退出可用列表。网关会继续跟踪已经接收的上游视频任务。

下面以本机 PowerShell 为例。请提前准备仅服务账户可读的密钥文件，并将权重名换成本机可用的 ID。Tela 与网关分别启动，网关只发 HTTP 请求。

```powershell
tela serve --listen 127.0.0.1:8765 --checkpoint minimax_h3_fl2va_pruned_int8_convrot.safetensors --api-key-file .\tela.key --start-free
```

仅部署 Tela 时，可在新建数据库前设置 `SEED_COMFYUI_MODELS=false`。默认值为 `true`，关闭后不会清除已有模型。把 `ffmpeg` 和 `ffprobe` 加到网关的 PATH，以便处理视频素材并读取产物实际尺寸和时长。

```powershell
$env:SEED_COMFYUI_MODELS = 'false'
uv run uvicorn comfyui2api.main:app --host 127.0.0.1 --port 18888
```

## 通过管理 API 配置

以下为与管理台等价的最小示例。管理请求使用网关凭据，创建后端时提交的 `token` 是上游凭据。将示例中的占位值替换为自己的配置。上游凭据保存在网关数据库中，保护数据库、备份及传输通道。

`POST /admin/generation-backends`

```json
{
  "id": "tela-gpu0",
  "name": "Tela GPU 0",
  "kind": "tela",
  "base_url": "http://127.0.0.1:8765",
  "auth_mode": "bearer",
  "token": "<Tela API Key>",
  "resource_group": "gpu-0"
}
```

`GET /admin/generation-backends/tela-gpu0/health` 会从网关访问上游的 `/health`、`/readyz`、`/v1/models`。检查响应的 `ok` 和 `models[].id`，再用确切的 ID 创建执行方案。不同后端共用显卡时可填写相同的 `resource_group`。同一网关进程内，相同组的任务串行执行。留空时同一个 Tela 后端也会串行执行。该设置无法控制从其他应用直接发起的渲染、独立网关进程或其他程序的显存占用。

`POST /admin/generation-models` 创建视频模型。对应的 `PATCH /admin/generation-models/{id}` 支持局部更新，修改 `plans` 时提交完整方案。

```json
{
  "id": "h3-video",
  "name": "H3 视频",
  "context_ir_enabled": false,
  "config_json": {
    "media_type": "video",
    "generation": { "modes": ["text", "first", "last", "first_last", "reference"] }
  },
  "plans": [{
    "kind": "tela",
    "backend_id": "tela-gpu0",
    "upstream_model": "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
    "mode_models": { "reference": "minimax_h3_ref2va_pruned_int8_convrot.safetensors" },
    "default_sampling_profile": "standard",
    "sampling_profiles": { "standard": { "audio": "none" } }
  }]
}
```

`POST /admin/generation-models` 创建图片模型，可复用同一后端。

```json
{
  "id": "h3-image",
  "name": "H3 图片",
  "context_ir_enabled": false,
  "config_json": {
    "media_type": "image",
    "generation": { "modes": ["text", "reference"], "max_images": 3 }
  },
  "plans": [{
    "kind": "tela",
    "backend_id": "tela-gpu0",
    "upstream_model": "minimax_h3_image_pruned_int8_convrot.safetensors"
  }]
}
```

每个 Tela 公开模型绑定一个执行方案。同一方案可按模式选权重。视频采样方案可设置 `steps`、`cfg`、`prompt_neg`、`sampler` 和 `audio`（`none` 或 `generate`）。H3 视频使用大于 1 的 CFG 时，需同时填写非空的视频负面提示词 `prompt_neg`。图片使用默认采样方案且不支持音频。请以本机权重支持的能力为准。现阶段不提供 Tela 分片超分、蒙版、图片负面提示词或任意命令参数透传。参考图尺寸策略仅支持 `match`。Tela 将种子 0 解释为随机值，网关对该后端要求省略种子或指定正整数。

## 视频超分

从「生成模型」打开一个 **Tela 视频模型**，在「执行方案 → Tela 原生超分」配置权重。只配置权重即可在对话中使用，默认关闭生成时超分。也可以在模型上选择默认模式。图片模型不显示这组视频选项。

| 使用位置 | 需要配置 | 提交时的选择 |
| --- | --- | --- |
| 生成后放大像素 | `Upscaler` 从服务返回的超分目录选择，例如 RelayVSR x2 | `upscaler` |
| H3 采样期间放大潜空间 | `Latent Upscaler` 选择 H3 x2 预设，或选「自定义权重与参数」填写服务端权重名和参数 | `latent-upscaler` |
| 单独放大已有视频 | 配置 `Upscaler`，上传一个本地视频或点击视频结果旁的 Upscaler | `standalone` |

Tela 0.6.3 的模型目录未列出潜空间权重。下拉菜单提供预设，需先在服务端 `latent_upscale_models` 中安装相应权重。所有采样方案步数一致且大于 1 时，还可以选择分段步数。H3 x2 预设对应 `minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors:x2`。也可用 `:6+2:x2` 指定两段步数，这时模型的每个采样方案都需设置为 8 步。若不同方案步数不同，可只写 `:x2`。生成时二选一。两种方式都会改变资源消耗，速度取决于模型、采样设置和设备。

调用方从 `GET /v1/models/{id}` 的 `parameters_schema.properties.tela_upscale` 读取可选项。在原有 `POST /v1/videos/generations` 请求中传 `"parameters": {"tela_upscale": "upscaler"}`。省略时沿用模型默认值，传 `off` 可关闭本次超分。公开请求只选择模式，权重由管理台配置。

独立请求示例使用一个网关可读的视频地址。请替换模型 ID 和视频地址，并沿用普通生成请求的认证头与 `Idempotency-Key`。

```json
{
  "model": "h3-video",
  "parameters": {"tela_upscale": "standalone"},
  "content": [
    {"type": "text", "text": "Upscaler"},
    {"type": "video_url", "role": "reference_video", "video_url": {"url": "https://example.com/clip.mp4"}}
  ]
}
```

网关的 `content` 要求一项非空文本。独立任务在转发给 Tela 的 `POST /v1/videos` 时只发送视频文件和 `upscaler`。无需启用模型的全能参考模式。不要传时长、尺寸、种子、采样方案或启用 Context IR。输出尺寸由原视频和倍率决定，实际尺寸与时长见 `outputs`。

**ComfyUI** 使用另一条配置路径。生成时超分需要在生成模型的画布内连接超分节点、选择权重并导入导出的 API JSON。处理已有视频时，在「ComfyUI 超分工作流」使用内置模板，或导入专用工作流并确认 `video_1` 输入与输出节点。固定倍率工作流按画布输出。

## 调用与恢复

客户端使用 `GET /v1/models` 查询公开模型。生成请求携带 `Content-Type: application/json` 和唯一的 `Idempotency-Key`，启用网关认证时同时传 `Authorization: Bearer <网关 API Key>`。同一逻辑请求的重放使用原幂等键。

`POST /v1/videos/generations`

```json
{
  "model": "h3-video",
  "content": [{ "type": "text", "text": "清晨湖面，一只红色纸船随微风缓缓漂过。" }],
  "duration": 2,
  "resolution": "360P",
  "ratio": "16:9",
  "seed": 42
}
```

`POST /v1/images/generations`

```json
{
  "model": "h3-image",
  "prompt": "蓝色湖面上的红色纸船，清晨自然光。",
  "resolution": "custom",
  "width": 512,
  "height": 512,
  "seed": 42
}
```

- 轮询 `GET /v1/tasks/{id}`，完成后下载 `outputs[].url`。请求详情见 `GET /v1/tasks/{id}/details`。公开 ID 与实际权重分离，管理员可在「请求与日志」中查看权重、采样参数和上游视频 ID。
- 视频调用上游 `POST /v1/videos`，网关持久化任务 ID，再轮询并下载 MP4。产物成功发布后尝试删除上游副本。网关重启、轮询或下载失败后，有 ID 的任务复用原上游任务。失败后可用 `POST /v1/tasks/{id}/retry` 显式重试。已受理的视频需要原服务地址，保留时间受上游 TTL 影响。
- 图片调用上游 `/v1/images/generations` 或 `/v1/images/edits`，每次请求一张。批量任务依次保存图片并递增种子。断连后如果无法核实是否已受理，返回 `UPSTREAM_SUBMISSION_UNKNOWN` 并阻止自动重发，先核查上游再决定是否创建新任务。
- `POST /v1/tasks/{id}/cancel` 只取消指定任务。视频通过该上游 ID 执行删除，已完成的任务优先保存。同步图片只关闭本地请求，无法确认 GPU 是否已停止。取消与生成完成同时发生时，远端删除可能丢弃未下载的文件。
- `/healthz` 检查网关存活。含 Tela 的部署通过 `/readyz` 验证至少一个启用的生成模型有可用后端。旧管理路径 `/admin/comfyui-instances` 和 `/admin/video-models` 保留原有 ComfyUI 视图。

## 验收与复现

常规验证运行 `uv run --locked python scripts/verify.py`。以下测试会实际占用 GPU，请指定专用 Tela 服务和可用的本地 H3 权重。测试在临时 SQLite 库中创建配置，执行文生视频、文生图、幂等重放、轮询和下载校验。它使用 4 步采样，仅检查数据链路。

```powershell
$env:TELA_E2E_URL = 'http://127.0.0.1:8765'
$env:TELA_E2E_TOKEN = (Get-Content -Raw .\tela.key).Trim()
$env:TELA_E2E_VIDEO_MODEL = 'minimax_h3_fl2va_pruned_int8_convrot.safetensors'
$env:TELA_E2E_IMAGE_MODEL = 'minimax_h3_image_pruned_int8_convrot.safetensors'
uv run --locked python -m pytest -q tests/generation/test_tela.py -k real_assets
```

本次在真实 Tela 0.6.3 上通过临时网关验证了文生图、图片编辑、文生视频、首帧生视频、参考图生视频和视频取消。管理台从添加实例、选择权重到预览图片也已验证。H3 在请求 1 秒时输出了 39 帧，`ffprobe` 实测 1.625 秒，网关保留实测时长。首次图片编辑遇到上游退出，重新启动后验证成功。首次网关重启测试时，Tela 报告显存不足。显存释放后重新实测，在 Tela 接收任务后终止并重启网关，网关恢复了同一个视频 ID，下载并发布了 MP4。该路径另有模拟上游与真实 SQLite 的自动化回归测试。
