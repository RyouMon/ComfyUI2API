<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/logo-light.svg" />
  <img alt="ComfyUI2API Logo" src="docs/assets/logo-light.svg" width="76" height="76" />
</picture>

# ComfyUI2API

**面向人类创作者与 AI Agent 的 ComfyUI 统一创意生成网关**

把 ComfyUI 导出的 API JSON 工作流封装为可配置模型，隐藏节点图、节点 ID 与提示词编写门槛，<br />
对外提供开箱即用的 **自然语言对话工作台**、**Context IR 提示词编排**、**多实例调度** 与 **生产级统一任务 API**。

<p>
  <a href="https://github.com/RyouMon/ComfyUI2API/stargazers"><img src="https://img.shields.io/github/stars/RyouMon/ComfyUI2API?style=flat-square&logo=github&color=1e2438" alt="GitHub Stars" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-16a34a?style=flat-square" alt="License: MIT" /></a>
  <a href="https://github.com/RyouMon/ComfyUI2API/issues"><img src="https://img.shields.io/github/issues/RyouMon/ComfyUI2API?style=flat-square&color=475569" alt="GitHub Issues" /></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/FastAPI-OpenAPI%203.1-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/React%2019-TypeScript%20%2B%20Vite-61DAFB?style=flat-square&logo=react&logoColor=1e2438" alt="React 19" />
  <img src="https://img.shields.io/badge/Docker-Compose%20Ready-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker Ready" />
</p>

<p>
  <b>简体中文</b> · <a href="README.en.md">English</a>
</p>

<p>
  <a href="#核心特性">核心特性</a> ·
  <a href="#界面预览">界面预览</a> ·
  <a href="#架构与-context-ir">架构设计</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#统一-http-api">API 文档</a> ·
  <a href="#内置模型指南">模型指南</a> ·
  <a href="#认证与安全配置">安全配置</a> ·
  <a href="#生态集成与定位">生态集成</a>
</p>

<br />

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/chat-workspace-dark.png" />
  <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/chat-workspace-light.png" />
  <img alt="ComfyUI2API 对话式媒体创作工作台（自动适配浅色 / 深色主题）" src="docs/screenshots/chat-workspace-light.png" width="100%" />
</picture>

<sub>自动适配 GitHub 浅色 / 深色主题展示 · ComfyUI2API 对话式媒体创作工作台</sub>

</div>

---

## 为什么选择 ComfyUI2API？

ComfyUI 拥有强大的节点生态，但将其直接交付给创作者、业务系统或 AI Agent 时，往往面临高昂的工程接入成本。**ComfyUI2API 在 ComfyUI 之上建立了一层干净的业务抽象网关**：

| 维度 | 直接调用原生 ComfyUI | 接入 ComfyUI2API 网关 |
| --- | --- | --- |
| **使用与调用门槛** | 调用方需理解节点图、节点 ID、文件上传协议与输出节点 | 只需选择模型、提交自然语言与参考素材，底层工作流完全隔离 |
| **提示词与模型适配** | 每个图像/视频模型都有独特的提示词结构，人工改写繁琐 | 内置 **模型指南（Model Guide）+ Agent Skills**，由 Context IR 自动编排 |
| **多模态参考素材** | 需自行预处理、上传、编号并拼接节点引用 | 支持 HTTP(S) / Data URI / 拖拽上传，自动逐图观察与视频抽帧理解 |
| **任务队列与可靠性** | 缺少业务幂等、单任务精准取消与跨重启状态恢复 | 强制 `Idempotency-Key`、SQLite 持久化队列、单任务精准取消与产物回收 |
| **协作与可观测性** | 历史产物与参数分散在本地目录，排查困难 | 多设备同步会话、方形产物缩略图、全链路审计与 JSON/ZIP 归档导出 |

---

## 核心特性

- **[Tela API](docs/tela.md)** 支持独立部署或与 ComfyUI 共用网关。在管理台选择默认权重和参考素材等模式的专用权重。每次生成请求都向 Tela 指定模型。

- **对话式媒体创作工作台**：开箱即用的 Web 对话界面（浅色 / 深色双主题），支持多会话服务端持久化与跨设备同步、图片/视频/音频拖拽上传、悬浮快捷引用/下载，以及实时进度追踪与单任务停止。
- **Context IR 与模型指南（Model Guide + Agent Skills）**：采用 `生成模型 → 模型指南 → 系统提示词 + Skills` 分层设计。调用在线或本地 OpenAI 兼容 LLM 结合官方提示词规则改写自然语言意图；支持按生成模式动态加载技能，并可一键导入文件夹或 ZIP 格式的 Agent Skills 包。
- **ComfyUI API JSON 零代码封装**：直接在管理台导入 ComfyUI 导出的 API JSON 工作流，自动解析节点并推荐输入绑定（`prompt`、`negative_prompt`、`seed`、`ratio`、`resolution`、`duration`、`images` 等）与输出节点；开启 Context IR 时单模型可挂载多条工作流智能路由。
- **生产级统一任务 API**：`/v1/images/generations` 与 `/v1/videos/generations` 清晰分离创建，`/v1/tasks` 统一查询、详情追踪、产物预览/下载（支持 HTTP Range）与精准取消；强制 `Idempotency-Key` 幂等保护，自带 Swagger UI（`/docs`）、ReDoc（`/redoc`）与 OpenAPI 规范导出（`/openapi.json`）。
- **多 ComfyUI 实例集中调度**：统一维护多台本地、局域网或远程 ComfyUI 实例，支持 Bearer Token / HTTP Basic / 无认证、网关 HTTP(S) 代理、自签名 HTTPS 跳过校验，并提供实时健康检查（延迟、队列运行/排队数、ComfyUI 版本与 GPU 显存探测）。
- **全链路请求审计与安全管控**：每条请求完整留痕（原始输入、视觉理解观察、最终提示词、实际写入的节点字段、ComfyUI Prompt ID、阶段时间线与产物文件），支持批量 ZIP 导出；内置 Argon2 单密码登录与可在网页轮换的长期 API Key。
- **内置远程 MCP 服务端**：原生挂载 `/mcp`（Streamable HTTP）与 `/mcp/sse`（旧版 HTTP+SSE 兼容），复用长期 API Key 鉴权，向 Claude Code、Codex、Cursor、Antigravity 等 AI Agent 暴露模型能力查询、图片/视频生成、同步等待或异步追踪、Context IR 详情、断点重试、取消与产物缩略图内联预览。
- **无限画布生态兼容**：一键导出 **Toonflow** 配套 TypeScript 适配器（`/admin/export/toonflow.ts`，内置 [toonflow/mediaGateway.ts](toonflow/mediaGateway.ts)，Provider ID `mediaGateway`），开箱兼容已有画布客户端配置。

---

## 界面预览

### 1. 对话式创作工作台（浅色 / 深色双主题）

默认入口即创作工作台，聚焦提示词、参考素材与生成作品本身；刷新页面、切换会话或进入设置均不会中断后台正在执行的生成任务。

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/chat-workspace-light.png" alt="对话工作台 · 浅色主题" />
      <br />
      <sub><b>浅色主题</b> · 清爽通透的日间创作空间</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/chat-workspace-dark.png" alt="对话工作台 · 深色主题" />
      <br />
      <sub><b>深色主题</b> · 静谧低干扰的暗色画布体验</sub>
    </td>
  </tr>
</table>

### 2. 模型封装、指南技能、实例探测与全链路审计

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/model-editor.png" alt="生成模型与 ComfyUI 工作流绑定" />
      <p align="center"><sub><b>生成模型与工作流绑定</b><br />导入 ComfyUI API JSON，自动解析节点并可视化绑定统一业务字段与输出节点</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/model-guide.png" alt="模型指南与 Agent Skills 管理" />
      <p align="center"><sub><b>模型指南与 Agent Skills</b><br />内置官方提示词规范，支持按模式加载技能与文件夹 / ZIP 一键导入编辑</sub></p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/comfyui-instances.png" alt="多 ComfyUI 实例与健康检查" />
      <p align="center"><sub><b>多 ComfyUI 实例与健康探测</b><br />集中管理认证、代理与 TLS 配置，一键检查队列状态、版本与 GPU 显存</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/request-logs.png" alt="请求与日志及方形产物预览" />
      <p align="center"><sub><b>请求历史与产物缩略图</b><br />支持方形缩略图快速预览、多图计数徽章、批量 ZIP 归档导出与审计管理</sub></p>
    </td>
  </tr>
</table>

<details>
<summary><b>展开查看：单任务全链路审计详情（Context IR 最终提示词、技能来源与节点字段）</b></summary>
<br />
<p align="center">
  <img src="docs/screenshots/request-detail.png" alt="单任务全链路审计详情" width="100%" />
</p>
<p align="center"><sub>提供「原始输入 / 素材理解 / 提示词与字段 / ComfyUI 提交 / 结果与阶段」五维全链路视图，并支持导出完整 JSON 报告。</sub></p>
</details>

---

## 架构与 Context IR

```mermaid
flowchart LR
    subgraph Clients["客户端与调用方"]
        WebUI["Web 对话工作台 · React 19"]
        Agent["AI Agent / 第三方系统 · REST API"]
        Toonflow["Toonflow 无限画布 · mediaGateway.ts"]
    end

    subgraph Gateway["ComfyUI2API 网关 · FastAPI + SQLite"]
        Auth["认证与幂等校验 · Argon2 / API Key / Idempotency-Key"]
        IR["多模态理解 & Context IR · 模型指南 + Agent Skills"]
        Binder["工作流参数绑定引擎 · API JSON 映射与多路路由"]
        Queue["持久化任务队列 & 审计存储 · SQLite + DATA_DIR"]
    end

    subgraph Backends["上游推理与渲染后端"]
        LLM["OpenAI 兼容 LLM · 在线 / 本地视觉与文本"]
        Tela["Tela HTTP API · 按请求选择权重"]
        ComfyA["本机 ComfyUI 实例"]
        ComfyB["局域网 / 远程 ComfyUI 节点"]
    end

    WebUI --> Auth
    Agent --> Auth
    Toonflow --> Auth
    Auth --> Queue
    Queue --> IR
    IR <--> LLM
    IR --> Binder
    Binder --> ComfyA
    Binder --> ComfyB
    Queue <-->|"任务与产物"| Tela
    ComfyA -.->|"进度追踪 · 精准取消 · 产物回收"| Queue
    ComfyB -.->|"进度追踪 · 精准取消 · 产物回收"| Queue
```

### Context IR 与多模态处理机制

```text
生成模型（Model） ──▶ 模型指南（Model Guide） ──▶ 系统提示词（System Prompt） + Agent Skills
```

- **精准按需装载**　生成模型通过 `config_json.guide_id` 引用模型指南。每次 Context IR 仅加载该指南中匹配当前生成模式（如 `text` / `reference`）的已启用 Skill。在线与本地 LLM 可共用同一份指南。
- **Context IR 开关**　模型的 `context_ir_enabled` 关闭后，新任务直接使用原始提示词，即使请求传入 `context_ir: true` 也不会调用 IR。重新启用后恢复已保存的供应商选择。对已启用的模型，可传 `context_ir: false` 跳过单次改写。
- **扩展参数**　声明 `parameters_schema` 后，每个启用的工作流都必须绑定全部扩展参数。编辑模型时可参考[配置校验与兼容](docs/architecture/quality-gates.md#配置校验与兼容)。
- **多工作流路由**：关闭 Context IR 的模型绑定单条工作流；开启 Context IR 的模型可配置多条工作流，由 Context IR 输出的 `workflow_id` 决定本次执行的实际工作流（调用方显式指定 `workflow_id` 时优先遵循）。
- **多模态素材理解**：参考图片逐张观察，参考视频按时间间隔抽帧生成网格交由视觉模型理解；音频仅作为生成参考透传给支持音频的生成器，不做音频内容理解，也不以频谱臆测语义。
- **存储与会话可靠性**：任务输入、输出媒体与聊天附件持久化于 `DATA_DIR/tasks/<task_id>/` 与 `DATA_DIR/tasks/chat_<session>_<message>/`，SQLite 仅保存相对路径与元数据，不将 Base64 写入数据库。页面刷新、路由切换或断网不会触发取消，任务仅在用户点击停止或显式调用取消接口时终止。

---

## 快速开始

### 方式一：Docker Compose 部署（推荐）

#### 1. 构建镜像

在源码仓库根目录执行构建：

```bash
git clone https://github.com/RyouMon/ComfyUI2API.git
cd ComfyUI2API

docker build --build-arg "VCS_REF=$(git rev-parse HEAD)" -t comfyui2api:local .
```

> Windows PowerShell 可使用：
> ```powershell
> $Revision = git rev-parse HEAD
> docker build --build-arg "VCS_REF=$Revision" -t comfyui2api:local .
> ```

#### 2. 准备部署配置

在独立部署目录创建 `compose.yaml` 与 `.env`（可从仓库根目录复制 `.env.example`）：

```yaml
services:
  comfyui2api:
    image: ${COMFYUI2API_IMAGE:-comfyui2api:local}
    container_name: comfyui2api
    restart: unless-stopped
    ports:
      - "18888:18888"
    env_file:
      - .env
    volumes:
      - media-gateway-data:/data
    extra_hosts:
      - "host.docker.internal:host-gateway"
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:18888/healthz', timeout=5)"]
      interval: 15s
      timeout: 5s
      retries: 5

volumes:
  media-gateway-data:
```

> [!NOTE]
> 已有部署请继续复用 `media-gateway-data` 数据卷名称，避免更换卷名导致原有任务历史、模型配置与媒体文件丢失。

#### 3. 启动服务

```bash
docker compose up -d --wait --wait-timeout 180
```

服务默认监听 `0.0.0.0:18888`，启动后在浏览器访问：
- **对话工作台与管理台**：`http://127.0.0.1:18888/`
- **Swagger 交互文档**：`http://127.0.0.1:18888/docs`
- **健康 / 就绪探针**：`http://127.0.0.1:18888/healthz` · `http://127.0.0.1:18888/readyz`

<details>
<summary><b>进阶：Docker Desktop / Linux 容器直连局域网 ComfyUI（Host Network 模式）</b></summary>

Docker Desktop 的默认 bridge 网络通常不会将宿主机物理局域网路由带入 Linux VM。如需让容器直接访问局域网内的 ComfyUI 或本地 LLM，无需额外搭建代理，可直接使用仓库提供的 `compose.host-network.yaml` 覆盖配置：

```bash
# Docker Desktop 需先在 Settings > Network 中开启 Enable host networking
cp compose.host-network.yaml /path/to/deployment/ComfyUI2API/
cd /path/to/deployment/ComfyUI2API

# 多个网段用逗号分隔
DOCKER_LAN_ROUTES=192.168.1.0/24 \
  docker compose -f compose.yaml -f compose.host-network.yaml up -d
```

容器启动时会通过 `host.docker.internal` 自动安装目标局域网直连路由，随后即可在「生成后端」与「LLM 提供商」中直接填写局域网 IP，无需配置代理字段。若暂不开启 Host Network，也可在单个实例/LLM 编辑页填写网关可访问的 HTTP(S) 代理地址。

</details>

---

### 方式二：本地源码运行（开发 / 调试）

需提前准备 **Python 3.10+**、**Node.js 20+** 与 **ffmpeg**（用于视频抽帧与缩略图）。

```bash
# 1. 安装后端依赖（推荐使用 uv）
uv sync

# 2. 安装并构建前端管理台
npm ci --prefix frontend
npm run build --prefix frontend

# 3. 启动网关服务
uv run uvicorn comfyui2api.main:app --host 0.0.0.0 --port 18888
```

---

### 接入 Tela

启动独立的 `tela serve`，在「设置 → 生成后端」添加 **Tela API**，填写根地址与凭据，保存后检查连接。在「生成模型」选择该后端，在「执行方案」中选择权重，即可从对话页或统一 API 生成。仅用 Tela 时可在首次启动前设置 `SEED_COMFYUI_MODELS=false`。详见 [配置示例与端到端测试](docs/tela.md)。

### 接入 ComfyUI

1. **连接 ComfyUI 实例**：进入「设置 → 生成后端」，添加本机（Docker 中填 `http://host.docker.internal:8188`）或局域网 ComfyUI 地址，点击 **健康检查** 确认延迟、队列与显存信息正常。
2. **配置 LLM 提供商（可选）**：如需启用 Context IR 自动编写提示词，进入「LLM 提供商」配置在线或本地 OpenAI 兼容接口并测试连接。
3. **导入工作流并创建模型**：进入「生成模型」，导入 ComfyUI 导出的 API JSON 工作流，点击 **解析与建议绑定** 确认输入字段与输出节点，并关联对应的 **模型指南**。
4. **开始创作或接入 API**：点击右上角 **返回对话** 即可直接用自然语言生成图片/视频，或通过 `/docs` 查看统一 API 接入 Agent 与业务系统。

---

## 统一 HTTP API

所有生成与任务接口均以 OpenAPI 3.1 规范自动生成，完整参数 Schema 与模型能力可通过 `/docs` 或 `GET /v1/models/{model_id}` 查询。

### 1. 创建图片生成任务

创建任务强制携带 `Idempotency-Key` 请求头（1–200 字符）：首次接收返回 `202 Accepted`，同 Key 原样重放返回 `200 OK`（不重复入队），同 Key 提交不同参数返回 `409 Conflict`。

```bash
curl -X POST http://127.0.0.1:18888/v1/images/generations \
  -H "Authorization: Bearer YOUR_API_KEY" \
  -H "Idempotency-Key: img-demo-20261130-001" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen-image-2.1",
    "prompt": "一只手工白色纸船漂浮在清晨薄雾笼罩的池塘上，水面泛起轻柔涟漪，35mm 胶片光影。",
    "ratio": "16:9",
    "resolution": "1MP",
    "n": 1,
    "output_format": "png",
    "seed": 42
  }'
```

### 2. 创建视频生成任务（支持文生 / 首尾帧 / 全能参考）

视频支持 1–15 秒整数时长请求（实际输出帧数按模型工作流对齐，响应中返回实测 `duration`），通过有序 `content[]` 与 `role` 声明文本及参考素材：

```bash
curl -X POST http://127.0.0.1:18888/v1/videos/generations \
  -H "Authorization: Bearer YOUR_API_KEY" \
  -H "Idempotency-Key: vid-demo-20261130-001" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "minimaxh3-context-ir",
    "content": [
      { "type": "text", "text": "以参考图中的纸船为主体，镜头缓慢低机位推进，微风吹动水面波纹。" },
      { "type": "image_url", "image_url": { "url": "https://example.com/boat.png", "name": "纸船" }, "role": "reference_image" }
    ],
    "mode": "reference",
    "duration": 5,
    "ratio": "16:9",
    "resolution": "360P",
    "sampling_profile": "h3-larry6"
  }'
```

### 3. 查询状态、追踪详情、下载产物与精准取消

```bash
# 轮询任务状态（queued -> running -> completed / failed / cancelled）
curl http://127.0.0.1:18888/v1/tasks/{task_id} \
  -H "Authorization: Bearer YOUR_API_KEY"

# 查看原始输入、素材理解观察、Context IR 最终提示词与工作流节点映射
curl http://127.0.0.1:18888/v1/tasks/{task_id}/details \
  -H "Authorization: Bearer YOUR_API_KEY"

# 下载生成产物（支持 Range 分片播放与断点续传）
curl -L -o output.png http://127.0.0.1:18888/v1/tasks/{task_id}/outputs/{output_id} \
  -H "Authorization: Bearer YOUR_API_KEY"

# 仅停止指定任务（不误伤 ComfyUI 队列中其他任务）
curl -X POST http://127.0.0.1:18888/v1/tasks/{task_id}/cancel \
  -H "Authorization: Bearer YOUR_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"reason": "user_cancelled"}'
```

### API 端点速查

| 分类 | 方法 | 路径 | 说明 |
| --- | --- | --- | --- |
| **生成创建** | `POST` | `/v1/images/generations` | 创建图片生成任务（文生图 / 参考图 / 多张输出） |
| **生成创建** | `POST` | `/v1/videos/generations` | 创建视频生成任务（文生 / 首帧 / 尾帧 / 首尾帧 / 全能参考） |
| **模型目录** | `GET` | `/v1/models` · `/v1/models/{model_id}` | 列出已启用模型与完整能力声明（比例、分辨率、参数 Schema 等） |
| **任务管理** | `GET` | `/v1/tasks` · `/v1/tasks/{task_id}` | 游标分页查询队列历史 / 轮询单个任务状态与进度 |
| **任务管理** | `GET` | `/v1/tasks/{task_id}/details` | 获取素材理解、Context IR 改写结果与 ComfyUI 节点绑定详情 |
| **任务管理** | `GET` | `/v1/tasks/{task_id}/outputs/{output_id}` | 预览或下载生成产物（`?download=true` 触发附件下载） |
| **任务管理** | `POST` | `/v1/tasks/{task_id}/cancel` | 显式取消指定排队中或运行中的图片/视频任务 |
| **任务管理** | `DELETE` | `/v1/tasks/{task_id}` | 隐藏已结束任务历史（运行中需先取消，底层产物文件安全保留） |
| **AI Agent / MCP** | `POST` · `DELETE` | `/mcp`（兼容 `GET /mcp/sse`） | 内置远程 Streamable HTTP MCP 服务端（11 项生成与任务工具 + 资源读取） |
| **文档与集成** | `GET` | `/docs` · `/redoc` · `/openapi.json` | Swagger UI、ReDoc 与 OpenAPI 3.1 规范 |
| **文档与集成** | `GET` | `/admin/export/toonflow.ts` | 一键导出 Toonflow 适配器（Provider ID：`mediaGateway`） |
| **运维探针** | `GET` | `/healthz` · `/readyz` | 存活检查与就绪检查（未开启鉴权限制，便于容器编排探活） |

---

## 内置模型指南

在管理台「模型指南 → 新增模型指南 → 官方指南模板」中选择模板并保存，也可以导入自定义 Agent Skills 目录或 ZIP 包。

| 指南 / 模型参考 | 媒体类型 | 已验收配置模式 | 最低已验证分辨率档位 | 指南来源说明 |
| --- | --- | --- | --- | --- |
| `minimax-h3` | 视频 | 文本、首帧、尾帧、首尾帧、全能参考 | 360P（1–15s） | MiniMax 官方 H3 Prompt Writing 技能包原文 |
| `minimax-h3-image` | 图片 | 文本、参考图 | 4MP | MiniMax 官方 Image PE 系统/任务提示词 |
| `qwen-image-2.1` | 图片 | 文本、参考图 | 0.25MP | Qwen 官方 `prompt_rewrite`（文生图 / 编辑分模式加载） |
| `moss-image` | 图片 | 文本 | 0.25MP | OpenMOSS 官方 Prompt Enhancer Skill |
| `anima` | 图片 | 文本 | 0.25MP | 根据官方模型卡整理的派生指南 |

> [!IMPORTANT]
> 上表记录的是已导出并验收的工作流能力，不等同于基础模型的全部能力。官方提示词指令由你自行配置的在线/本地 LLM 执行，网关本身不会部署官方 Prompt Enhancer 模型权重。详细验收摘要见 [image-video-acceptance-2026-11-11.md](docs/image-video-acceptance-2026-11-11.md)。

### MAGI-2 提示词增强

保存 **MAGI-2**（`magi-2`）指南后，在「生成模型」中为自己的 MAGI-2 视频工作流选择该指南和执行 LLM，将 `prompt` 绑定到工作流的提示词输入。此预设仅提供模型指南。网关按请求时长编排镜头，使用 [SandAI 官方模板](https://github.com/SandAI-org/MAGI-2/tree/7d76568cc97cae2c9788b4173a9a31cbf7e2f91c/inference/prompt_enhancement/prompts)和对应的 JSON Schema，再用官方渲染器将结果转成 Markdown。

- **文生视频**使用 `t2v.md`。当 `ratio` 为 `auto` 时，从 `global_layer.video_metadata.aspect_ratio` 读取画幅。
- **单首帧图生视频**使用 `i2v.md`。将图片的 `role` 设为 `first_frame`，并配置支持视觉理解的 LLM。视觉理解和提示词编排共用同一模型时，编排请求包含首帧预览和观察结果。分开配置时，编排模型只接收文字观察结果。
- **全能参考、尾帧和首尾帧**保留原提示词，具体支持的输入由工作流决定。已有完整提示词时，也可以传 `context_ir: false` 跳过增强。

> [!IMPORTANT]
> 随附的 **MAGI-2 模板、Schema 和渲染器**受 [MAGI Model Community License Agreement v1.0](src/comfyui2api/prompting/magi2/upstream/LICENSE) 及其附录 1 约束。商用须另获书面授权，未经书面许可不得用相关材料或输出训练其他模型。再分发时须保留许可与 [NOTICE](src/comfyui2api/prompting/magi2/upstream/NOTICE)、标明修改并向接收方传达相同限制。

---

## 认证与安全配置

ComfyUI2API 支持**可选鉴权**：未配置密码与 API Key 时保持开放以便本地快速体验；配置后自动启用浏览器单密码登录（基于 [pwdlib](https://github.com/frankie567/pwdlib) Argon2 哈希与 [itsdangerous](https://github.com/pallets/itsdangerous) 签名 `HttpOnly` 会话 Cookie）及统一 API 长期 Key 校验。

### 1. 推荐生产配置

生成 Argon2 密码哈希并填入 `.env` 的 `AUTH_PASSWORD_HASH`，同时设置随机的 `AUTH_SECRET` 与 `AUTH_API_KEY`：

```bash
uv run python -c "from pwdlib import PasswordHash; print(PasswordHash.recommended().hash('替换为你的强密码'))"
```

```env
AUTH_PASSWORD_HASH=$argon2id$v=19$m=65536,t=3,p=4$...
AUTH_SECRET=替换为随机高熵字符串
AUTH_API_KEY=替换为长期随机APIKey
# 通过 HTTPS 反向代理访问时设为 true
AUTH_COOKIE_SECURE=false
```

### 2. 网页轮换密码与 API Key

登录管理台后，进入「安全设置」即可随时修改登录密码或重新生成/轮换长期 API Key：
- 修改结果持久化保存于 `DATA_DIR/auth.json`，重启后继续生效；
- 密码更新后当前浏览器会话立即失效，需使用新密码重新登录；
- API Key 保存后旧 Key 立即失效，客户端支持以下两种请求头传递：
  - `Authorization: Bearer <API Key>`
  - `X-API-Key: <API Key>`
- 已配置密码时，亦可通过 `POST /auth/api-key` 校验密码后取回当前有效 API Key。

<details>
<summary><b>展开查看：完整环境变量参考（.env.example）</b></summary>

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `SERVICE_NAME` | `ComfyUI2API` | 服务展示名称 |
| `DATA_DIR` | `/data`（容器）/ `./data` | SQLite 数据库、任务输入输出与认证文件持久化目录 |
| `AUTH_PASSWORD_HASH` | — | 推荐使用的 Argon2 密码哈希（优于明文 `AUTH_PASSWORD`） |
| `AUTH_PASSWORD` | — | 本地快速测试用明文密码 |
| `AUTH_SECRET` | — | 浏览器会话 Cookie 签名密钥 |
| `AUTH_API_KEY` | — | 统一 API 长期密钥（兼容旧变量 `GATEWAY_TOKEN` / `AUTH_API_TOKEN`） |
| `AUTH_SESSION_TTL_SECONDS` | `86400` | 浏览器登录会话有效期（秒，范围 300–2592000） |
| `AUTH_COOKIE_NAME` | `comfyui2api_session` | 会话 Cookie 名称 |
| `AUTH_COOKIE_SECURE` | `false` | HTTPS 访问时设为 `true` |
| `WORKER_COUNT` | `1` | 并发执行任务 Worker 数（1–8） |
| `SEED_COMFYUI_MODELS` | `true` | 在空库初始化 ComfyUI 示例模型。关闭后保留已有模型。 |
| `TASK_TIMEOUT_SECONDS` | `86400` | 单任务最大超时时间（秒） |
| `POLL_SECONDS` | `5` | 轮询间隔（秒），Tela 视频最长间隔 2 秒 |
| `REQUEST_LOG_MAX_ENTRIES` | `1000` | 请求审计日志最大保留条数（超限清理不影响磁盘媒体与任务） |
| `MAX_MEDIA_BYTES` | `536870912` | 单份媒体输入最大字节数（默认 512 MiB） |
| `MEDIA_VIDEO_INTERVAL_SECONDS` | `2` | Context IR 理解参考视频时的默认抽帧间隔（秒） |
| `MEDIA_MAX_DURATION_SECONDS` | `300` | 参考视频参与视觉理解的最大时长（秒） |

> ComfyUI 和 Tela 的实例地址、Token、LLM 供应商、生成模型、工作流与模型指南均保存在管理台 SQLite 数据库中，无需写入 `.env`。

</details>

---

## 生态集成与定位

### 内置 MCP 服务端（Model Context Protocol）

网关原生内置远程 HTTP MCP 服务端，无需额外部署桥接进程，复用同一套长期 API Key（`Authorization: Bearer <API Key>` 或 `X-API-Key`）：

- **Streamable HTTP（推荐）**：`POST /mcp`（支持 MCP `2025-11-25` / `2025-06-18` / `2025-03-26`）
- **Legacy HTTP+SSE 兼容**：`GET /mcp/sse` + `POST /mcp/messages`（兼容 `2024-11-05` 客户端）

```json
{
  "mcpServers": {
    "comfyui2api": {
      "type": "http",
      "url": "http://127.0.0.1:18888/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_API_KEY"
      }
    }
  }
}
```

内置 11 项 MCP 工具：`check_health`、`list_models`、`get_model`、`generate_image`、`generate_video`、`get_task`、`wait_for_task`、`get_task_details`、`list_tasks`、`cancel_task`、`retry_task`。`generate_image` 与 `generate_video` 默认支持同步等待完成、可选返回 MCP `ImageContent` 缩略图/原图内联预览，并可直接引用前序任务的产物路径（如 `/v1/tasks/tsk_xxx/outputs/output-1`）免二次上传串联图生视频或视频超分。

### Toonflow 无缝集成

管理台「开发者」页面及 `GET /admin/export/toonflow.ts` 支持一键导出配套的 TypeScript 适配器文件（内置 `mediaGateway` Provider ID，兼容已有 Toonflow 配置），导入 Toonflow 后填写网关地址（以及开启鉴权时的 Gateway Token）即可同时调用网关配置的图像与视频模型。

<details>
<summary><b>展开查看：与其他 ComfyUI API 封装方案的定位对比</b></summary>

在设计 ComfyUI2API 时，我们调研并核对了多个优秀的开源 ComfyUI API 规范与项目：

- **官方基础协议**：[Comfy-Org/ComfyUI OpenAPI](https://github.com/Comfy-Org/ComfyUI/blob/master/openapi.yaml)、[openapi-v2.yaml](https://github.com/Comfy-Org/docs/blob/main/openapi-v2.yaml) 与 [API Quickstart](https://github.com/Comfy-Org/docs/blob/main/development/api-development/quickstart.mdx) —— 确立了 API 格式 JSON 与输出节点结果回收约定。
- **工作流参数封装**：[ComfyUI_Rest_API](https://github.com/hay86/ComfyUI_Rest_API)（节点标题 `$variable` 标记）、[ComfyUI-OneAPI](https://github.com/puke3615/ComfyUI-OneAPI)（轻量单次 API 调用封装）、[SaladTechnologies/comfyui-api](https://github.com/SaladTechnologies/comfyui-api)（无状态容器化 OpenAPI Server）。
- **队列与可靠性**：[ai-dock/comfyui-api-wrapper](https://github.com/ai-dock/comfyui-api-wrapper)（FastAPI 长任务队列、取消与多后端模式）。

这些项目侧重无状态封装或节点插件层，通常不覆盖 **Context IR 提示词编排、多模态素材理解、模型指南与 Agent Skills 管理、全链路任务审计、服务端会话持久化、Toonflow 导出与一体化对话工作台**。ComfyUI2API 吸收了它们在参数绑定、队列语义、精准取消与 OpenAPI 交付上的成熟实践，专注于打造面向人类与 Agent 的完整业务网关层。

</details>

---

## 项目结构与本地验证

```text
ComfyUI2API/
├── src/
│   └── comfyui2api/
│       ├── main.py
│       ├── api/                    # deps.py, routes/admin/, routes/v1/
│       ├── schemas/
│       ├── preview/
│       ├── mcp/
│       ├── services/
│       ├── generation/
│       ├── workflows/
│       ├── persistence/
│       ├── prompting/
│       ├── media/
│       ├── clients/
│       ├── integrations/
│       ├── core/
│       └── assets/
├── frontend/                    # React 19 + TypeScript + Tailwind CSS v4 + assistant-ui 对话与管理台
├── workflow/                    # 默认 ComfyUI API 工作流模板与说明
├── docs/                        # 验收报告、API 设计文档与 README 展示截图
├── scripts/                     # Docker 局域网路由入口与存储迁移脚本
├── tests/                       # 后端契约、认证、任务队列、媒体存储与技能包单元测试
├── Dockerfile                   # 多阶段构建镜像（Node 22 前端构建 + Python 3.12 + ffmpeg 运行时）
├── compose.host-network.yaml    # Docker 局域网直连覆盖配置
└── DESIGN.md / PRODUCT.md       # 设计系统规范与产品定位文档
```

### 运行测试与构建验证

首次开发时运行 `uv sync --locked --python 3.12` 和 `npm ci --prefix frontend`。完整媒体测试需要 FFmpeg 和 FFprobe。详见[架构边界、测试目录与命名规则](docs/architecture/quality-gates.md)。

```bash
# 与 CI 共用的完整检查，日常只检查架构可加 --architecture-only
uv run --locked python scripts/verify.py

# 显示函数有效行数、复杂度与嵌套深度分布并检查架构。单文件行数只预警
uv run --locked python scripts/verify.py --metrics

# 前端单元测试与生产构建
npm test --prefix frontend
npm run build --prefix frontend

# 后端单元测试
uv run pytest -q
```

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。仓库中引用的第三方模型官方提示词指南与文档遵循其各自上游仓库的许可协议。

---

<div align="center">

如果 **ComfyUI2API** 对你的本地创作工作流或 Agent 开发有帮助，欢迎点一颗 **Star** 支持项目持续迭代！<br />
欢迎提交 [Issue](https://github.com/RyouMon/ComfyUI2API/issues) 或 Pull Request 一起完善更多模型指南与工作流能力。

</div>
