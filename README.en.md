<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/logo-light.svg" />
  <img alt="ComfyUI2API Logo" src="docs/assets/logo-light.svg" width="76" height="76" />
</picture>

# ComfyUI2API

**A Unified Creative Generation API Gateway & Workbench for ComfyUI — Built for Humans and AI Agents**

Wrap exported ComfyUI API JSON workflows into configurable image & video models without exposing node graphs, node IDs, or prompt-engineering quirks.<br />
Ships with a ready-to-use **conversational generation UI**, **Context IR prompt orchestration**, **multi-instance routing**, and a **production-grade unified Task API**.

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
  <a href="README.md">简体中文</a> · <b>English</b>
</p>

<p>
  <a href="#key-features">Features</a> ·
  <a href="#interface-preview">Screenshots</a> ·
  <a href="#architecture-and-context-ir">Architecture</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#unified-http-api">API Reference</a> ·
  <a href="#built-in-model-guides">Model Guides</a> ·
  <a href="#authentication-and-configuration">Security & Config</a> ·
  <a href="#ecosystem-and-positioning">Ecosystem</a>
</p>

<br />

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/chat-workspace-dark.png" />
  <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/chat-workspace-light.png" />
  <img alt="ComfyUI2API Conversational Media Workbench (auto-adapts to GitHub Light/Dark theme)" src="docs/screenshots/chat-workspace-light.png" width="100%" />
</picture>

<sub>Automatically adapts to your GitHub Light / Dark theme · ComfyUI2API Conversational Media Workbench</sub>

</div>

---

## Why ComfyUI2API?

ComfyUI has an unmatched open-source node ecosystem, but calling it directly from user-facing apps, creative teams, or autonomous AI Agents comes with steep integration overhead. **ComfyUI2API adds a clean, durable gateway layer on top of ComfyUI**:

| Dimension | Calling Raw ComfyUI Directly | Calling Through ComfyUI2API |
| --- | --- | --- |
| **Integration Complexity** | Clients must understand node graphs, node IDs, upload APIs, and output nodes | Pick a model, send natural language + references; workflow internals stay hidden |
| **Model Prompting** | Every image/video model demands distinct prompt syntax and formatting | Built-in **Model Guides + Agent Skills** automatically compile prompts via Context IR |
| **Multimodal Inputs** | Manual preprocessing, file uploads, numbering, and reference wiring | Supports HTTP(S) / Data URI / drag-and-drop; automatic image observation & video frame-grid sampling |
| **Task Reliability** | No business-level idempotency, per-task cancellation, or restart recovery | Mandatory `Idempotency-Key`, persistent SQLite queue, targeted per-task cancel & output recovery |
| **Collaboration & Audit** | Outputs and parameters are scattered across local folders | Server-persisted cross-device chats, square output thumbnails, full-chain audit & JSON/ZIP export |

---

## Key Features

- **[Tela API](docs/tela.md)** works on its own or alongside ComfyUI. The gateway sends the selected weights with every request and can route reference inputs to a different checkpoint.

- **Conversational Media Workbench**: Ready-to-use Web UI (Light & Dark themes) with server-persisted cross-device chat history, drag-and-drop image/video/audio references, hover actions to reference/download outputs, live progress tracking, and explicit per-task stop controls.
- **Context IR & Model Guides (Agent Skills)**: Powered by a clean `Generation Model → Model Guide → System Prompt + Skills` hierarchy. Uses your configured online or local OpenAI-compatible LLM to rewrite natural-language intent into model-compliant structured prompts, loads only mode-matching skills, and supports importing Agent Skills folders or `.zip` packages.
- **Zero-Code ComfyUI Workflow Wrapping**: Import exported ComfyUI API JSON directly in the admin console, auto-detect nodes, and visually bind unified business fields (`prompt`, `negative_prompt`, `seed`, `ratio`, `resolution`, `duration`, `images`, etc.) and output nodes. Models with Context IR enabled can attach multiple workflows for intelligent routing.
- **Production-Grade Unified Task API**: Clean separation between `POST /v1/images/generations` and `POST /v1/videos/generations`, unified `/v1/tasks` polling, audit details, Range-capable output downloads, and targeted cancellation. Enforces `Idempotency-Key` protection and ships with Swagger UI (`/docs`), ReDoc (`/redoc`), and OpenAPI 3.1 (`/openapi.json`).
- **Multi-Instance ComfyUI Management**: Centrally configure local, LAN, and remote ComfyUI instances with Bearer Token / HTTP Basic / No-Auth support, per-instance HTTP(S) proxy, self-signed TLS bypass, and live health checks (latency, running/pending queue counts, ComfyUI version, and GPU VRAM telemetry).
- **Full-Chain Request Auditing & Security**: Every request records raw inputs, visual observations, final rewritten prompts, bound ComfyUI node fields, ComfyUI `prompt_id`, stage timelines, and output previews, with bulk ZIP archive export. Includes optional Argon2 single-password browser login and UI-rotatable long-lived API keys.
- **Built-in Remote MCP Server**: Native `/mcp` (Streamable HTTP) and `/mcp/sse` (legacy HTTP+SSE) endpoints authenticated by the same long-lived API key, exposing model discovery, image/video generation, sync/async waiting, Context IR inspection, breakpoint retry, cancellation, and optional inline `ImageContent` previews to Claude Code, Codex, Cursor, Antigravity, and other MCP hosts.
- **Infinite Canvas Ecosystem Integration**: One-click TypeScript adapter export for **Toonflow** (`/admin/export/toonflow.ts`, built-in [toonflow/mediaGateway.ts](toonflow/mediaGateway.ts), preserving the `mediaGateway` Provider ID).

---

## Interface Preview

### 1. Conversational Workbench (Light & Dark Themes)

Opens straight into a calm, distraction-free creative workspace. Navigating to settings, inspecting task details, switching threads, or refreshing the browser never cancels running generation jobs.

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/chat-workspace-light.png" alt="Chat Workbench - Light Mode" />
      <br />
      <sub><b>Light Mode</b> · Clean, airy daytime studio canvas</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/chat-workspace-dark.png" alt="Chat Workbench - Dark Mode" />
      <br />
      <sub><b>Dark Mode</b> · Calm, low-glare deep indigo workspace</sub>
    </td>
  </tr>
</table>

### 2. Model Wrapping, Model Guides, Instance Telemetry & Request Audits

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/model-editor.png" alt="Model & ComfyUI Workflow Binding" />
      <p align="center"><sub><b>Model & Workflow Binding</b><br />Import ComfyUI API JSON, auto-infer bindings, and map unified fields to workflow nodes</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/model-guide.png" alt="Model Guides & Agent Skills" />
      <p align="center"><sub><b>Model Guides & Agent Skills</b><br />Manage official prompt specifications, mode-scoped skills, and folder / ZIP imports</sub></p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/comfyui-instances.png" alt="ComfyUI Instances & Health Checks" />
      <p align="center"><sub><b>Multi-Instance Health & VRAM Probes</b><br />Centralize auth, proxy, and TLS settings with live queue, version, and GPU VRAM inspection</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/request-logs.png" alt="Request Logs & Output Previews" />
      <p align="center"><sub><b>Request History & Output Thumbnails</b><br />Square output previews, multi-image counters, bulk ZIP archive downloads, and log management</sub></p>
    </td>
  </tr>
</table>

<details>
<summary><b>Expand: Full-Chain Single-Task Audit View (Context IR Revised Prompt, Skills Provenance & Bound Fields)</b></summary>
<br />
<p align="center">
  <img src="docs/screenshots/request-detail.png" alt="Full-Chain Request Audit Details" width="100%" />
</p>
<p align="center"><sub>Five-tab inspection view covering Raw Input, Media Understanding, Prompt & Fields, ComfyUI Submission, and Outputs & Timeline — exportable as complete JSON.</sub></p>
</details>

---

## Architecture and Context IR

```mermaid
flowchart LR
    subgraph Clients["Clients & Consumers"]
        WebUI["Web Creative Workbench · React 19"]
        Agent["AI Agents / Apps · REST API"]
        Toonflow["Toonflow Canvas · mediaGateway.ts"]
    end

    subgraph Gateway["ComfyUI2API Gateway · FastAPI + SQLite"]
        Auth["Auth & Idempotency · Argon2 / API Key / Idempotency-Key"]
        IR["Multimodal Understanding & Context IR · Guides + Agent Skills"]
        Binder["Workflow Binding Engine · API JSON Mapping & Routing"]
        Queue["Persistent Task Queue & Audit Store · SQLite + DATA_DIR"]
    end

    subgraph Backends["Upstream Inference & Rendering"]
        LLM["OpenAI-Compatible LLM · Cloud / Local Vision & Text"]
        Tela["Tela HTTP API · Per-request weights"]
        ComfyA["Local ComfyUI Instance"]
        ComfyB["LAN / Remote ComfyUI Nodes"]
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
    Queue <-->|"Jobs and outputs"| Tela
    ComfyA -.->|"Progress · Targeted Cancel · Output Recovery"| Queue
    ComfyB -.->|"Progress · Targeted Cancel · Output Recovery"| Queue
```

### How Context IR & Multimodal Handling Work

```text
Generation Model ──▶ Model Guide ──▶ System Prompt + Agent Skills
```

- **Scoped Guide & Skill Loading** — Each generation model references a Model Guide via `config_json.guide_id`. Context IR loads only the enabled skills that match the generation mode. Online and local LLMs can share the same guide.
- **Context IR controls** — When the model's `context_ir_enabled` flag is off, new tasks use the original prompt even if a request sets `context_ir: true`. Re-enabling IR restores the saved provider selection. For an enabled model, pass `context_ir: false` to skip rewriting for one request.
- **Custom parameters** — When a model declares a `parameters_schema`, each enabled workflow must bind every declared parameter. An inactive workflow can have incomplete bindings until you enable it.
- **Multi-Workflow Routing**: Models without Context IR bind a single workflow; models with Context IR enabled can register multiple workflows and let Context IR pick `workflow_id` dynamically (an explicit caller-provided `workflow_id` always takes precedence).
- **Honest Multimodal Understanding**: Reference images are observed individually; reference videos are sampled at intervals into contact-sheet grids for vision models; reference audio is passed directly to audio-capable generators without audio content understanding or fabricated spectrogram semantics.
- **Durable Storage & Explicit Cancellation**: Task media and chat attachments are written to `DATA_DIR/tasks/<task_id>/` and `DATA_DIR/tasks/chat_<session>_<message>/` — SQLite stores only relative paths and metadata (never large Base64 blobs). Active tasks are only cancelled when a user clicks Stop or explicitly calls `POST /v1/tasks/{task_id}/cancel`.

---

## Quick Start

### Option 1: Docker Compose (Recommended)

#### 1. Build the Image

Run from the repository root:

```bash
git clone https://github.com/RyouMon/ComfyUI2API.git
cd ComfyUI2API

docker build --build-arg "VCS_REF=$(git rev-parse HEAD)" -t comfyui2api:local .
```

> On Windows PowerShell:
> ```powershell
> $Revision = git rev-parse HEAD
> docker build --build-arg "VCS_REF=$Revision" -t comfyui2api:local .
> ```

#### 2. Configure Deployment Files

Create `compose.yaml` and `.env` (copy from `.env.example`) in a dedicated deployment directory:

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
> Existing deployments should preserve the `media-gateway-data` volume name so existing SQLite state, models, and generated media remain intact.

#### 3. Start the Gateway

```bash
docker compose up -d --wait --wait-timeout 180
```

The service listens on `0.0.0.0:18888`:
- **Chat Workbench & Admin Console**: `http://127.0.0.1:18888/`
- **Swagger UI**: `http://127.0.0.1:18888/docs`
- **Health / Readiness Probes**: `http://127.0.0.1:18888/healthz` · `http://127.0.0.1:18888/readyz`

<details>
<summary><b>Advanced: Direct LAN Access from Docker Desktop / Linux (Host Network Override)</b></summary>

Standard Docker Desktop bridge networking does not route physical LAN subnets into the Linux VM. To let the gateway reach LAN ComfyUI or local LLM servers directly without running a separate proxy, use the bundled `compose.host-network.yaml` override:

```bash
# On Docker Desktop, first enable: Settings > Network > Enable host networking
cp compose.host-network.yaml /path/to/deployment/ComfyUI2API/
cd /path/to/deployment/ComfyUI2API

# Separate multiple CIDRs with commas
DOCKER_LAN_ROUTES=192.168.1.0/24 \
  docker compose -f compose.yaml -f compose.host-network.yaml up -d
```

On container startup, routes to the configured LAN subnets are installed via `host.docker.internal`, allowing you to enter LAN IPs directly in ComfyUI Instances and LLM Providers without proxy configuration. Alternatively, you can configure an HTTP(S) proxy URL per instance or LLM provider in the UI.

</details>

---

### Option 2: Run from Source (Development)

Requires **Python 3.10+**, **Node.js 20+**, and **ffmpeg** (for video frame sampling and thumbnails).

```bash
# 1. Install backend dependencies (uv recommended)
uv sync

# 2. Build the frontend console
npm ci --prefix frontend
npm run build --prefix frontend

# 3. Start the gateway server
uv run uvicorn comfyui2api.main:app --host 0.0.0.0 --port 18888
```

---

### Connect Tela

Start `tela serve`, then add a **Tela API** backend in Settings → Generation Backends (生成后端). Enter the server root URL without `/v1`, save the credentials and check the connection. Create an image or video model and select its weights under Execution Plan (执行方案). For a new Tela-only installation, set `SEED_COMFYUI_MODELS=false` before first startup. See [configuration and end-to-end tests](docs/tela.md).

### Connect ComfyUI

1. **Register a ComfyUI Instance**: Open **Settings → Generation Backends**, add your local (`http://host.docker.internal:8188` inside Docker) or remote ComfyUI URL, and run **Health Check** to verify latency, queue status, and GPU VRAM.
2. **Add an LLM Provider (Optional)**: To enable Context IR prompt rewriting, configure an online or local OpenAI-compatible endpoint under **LLM Providers** and run a connection test.
3. **Import Workflow & Create a Model**: Under **Generation Models**, import a ComfyUI API JSON file, click **Parse & Suggest Bindings** to confirm inputs and the output node, and link a **Model Guide**.
4. **Generate via UI or API**: Switch back to the **Chat Workbench** to create with natural language, or integrate your Agents/apps using `/docs`.

---

## Unified HTTP API

All generation and task routes are formally described via OpenAPI 3.1. Inspect full schemas and model capabilities at `/docs` or `GET /v1/models/{model_id}`.

### 1. Create an Image Generation Task

Creation endpoints require an `Idempotency-Key` header (1–200 chars): initial acceptance returns `202 Accepted`, identical replay returns `200 OK` without duplicate queueing, and conflicting payloads with the same key return `409 Conflict`.

```bash
curl -X POST http://127.0.0.1:18888/v1/images/generations \
  -H "Authorization: Bearer YOUR_API_KEY" \
  -H "Idempotency-Key: img-demo-20261130-001" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen-image-2.1",
    "prompt": "A handmade white paper boat floating on a misty quiet pond at dawn, gentle concentric ripples, 35mm film photography.",
    "ratio": "16:9",
    "resolution": "1MP",
    "n": 1,
    "output_format": "png",
    "seed": 42
  }'
```

### 2. Create a Video Generation Task (Text / Keyframes / Multimodal Reference)

Video workflows accept integer durations from `1` to `15` seconds (aligned to model frame cadence, with measured `duration` returned in outputs) and ordered multimodal `content[]` parts with explicit `role` tags:

```bash
curl -X POST http://127.0.0.1:18888/v1/videos/generations \
  -H "Authorization: Bearer YOUR_API_KEY" \
  -H "Idempotency-Key: vid-demo-20261130-001" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "minimaxh3-context-ir",
    "content": [
      { "type": "text", "text": "Keep the paper boat from the reference image as the subject, slow low-angle dolly forward, gentle breeze rippling the water." },
      { "type": "image_url", "image_url": { "url": "https://example.com/boat.png", "name": "paper-boat" }, "role": "reference_image" }
    ],
    "mode": "reference",
    "duration": 5,
    "ratio": "16:9",
    "resolution": "360P",
    "sampling_profile": "h3-larry6"
  }'
```

### 3. Poll Status, Inspect Audit Details, Download Outputs & Cancel

```bash
# Poll task status (queued -> running -> completed / failed / cancelled)
curl http://127.0.0.1:18888/v1/tasks/{task_id} \
  -H "Authorization: Bearer YOUR_API_KEY"

# Inspect raw inputs, visual observations, Context IR output, and mapped workflow fields
curl http://127.0.0.1:18888/v1/tasks/{task_id}/details \
  -H "Authorization: Bearer YOUR_API_KEY"

# Download output file (supports HTTP Range requests)
curl -L -o output.png http://127.0.0.1:18888/v1/tasks/{task_id}/outputs/{output_id} \
  -H "Authorization: Bearer YOUR_API_KEY"

# Cancel only this specific task without disturbing other ComfyUI jobs
curl -X POST http://127.0.0.1:18888/v1/tasks/{task_id}/cancel \
  -H "Authorization: Bearer YOUR_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"reason": "user_cancelled"}'
```

### Endpoint Quick Reference

| Category | Method | Path | Description |
| --- | --- | --- | --- |
| **Generation** | `POST` | `/v1/images/generations` | Create image task (text-to-image, reference images, multi-output) |
| **Generation** | `POST` | `/v1/videos/generations` | Create video task (text, first/last frame, first+last frame, multimodal reference) |
| **Model Catalog** | `GET` | `/v1/models` · `/v1/models/{model_id}` | List enabled models and full capability declarations / parameter schemas |
| **Task Lifecycle** | `GET` | `/v1/tasks` · `/v1/tasks/{task_id}` | Cursor-paginated task list and single-task status polling |
| **Task Lifecycle** | `GET` | `/v1/tasks/{task_id}/details` | Retrieve inputs, media understanding, Context IR trace, and workflow bindings |
| **Task Lifecycle** | `GET` | `/v1/tasks/{task_id}/outputs/{output_id}` | Stream or download generated media (`?download=true` forces download) |
| **Task Lifecycle** | `POST` | `/v1/tasks/{task_id}/cancel` | Explicitly cancel a queued or running image/video task |
| **Task Lifecycle** | `DELETE` | `/v1/tasks/{task_id}` | Hide a terminal task from history while preserving underlying media files |
| **AI Agent / MCP** | `POST` · `DELETE` | `/mcp` (plus `GET /mcp/sse`) | Built-in Streamable HTTP MCP server (11 generation & task tools + resources) |
| **Docs & Export** | `GET` | `/docs` · `/redoc` · `/openapi.json` | Swagger UI, ReDoc, and OpenAPI 3.1 schema |
| **Docs & Export** | `GET` | `/admin/export/toonflow.ts` | Export ready-to-import Toonflow adapter (`Provider ID: mediaGateway`) |
| **Health Probes** | `GET` | `/healthz` · `/readyz` | Liveness and readiness probes (remain accessible when auth is enabled) |

---

## Built-in Model Guides

Select a preset under **Model Guides → Add Model Guide → Official Guide Template** and save it, or import a custom Agent Skills folder or ZIP file.

| Guide / Model Reference | Media Type | Verified Workflow Modes | Minimum Verified Tier | Guide Provenance |
| --- | --- | --- | --- | --- |
| `minimax-h3` | Video | Text, First Frame, Last Frame, First+Last, Reference | 360P (1–15s) | Official MiniMax H3 Prompt Writing skill bundle |
| `minimax-h3-image` | Image | Text, Reference Image | 4MP | Official MiniMax Image PE system/task prompt |
| `qwen-image-2.1` | Image | Text, Reference Image | 0.25MP | Official Qwen `prompt_rewrite` (separate T2I & edit skills) |
| `moss-image` | Image | Text | 0.25MP | Official OpenMOSS Prompt Enhancer Skill |
| `anima` | Image | Text | 0.25MP | Derived guide curated from the official model card |

> [!IMPORTANT]
> The table above reflects workflows exported and verified in local acceptance runs rather than the full capability matrix of each base model. Official prompt rules are executed by your configured LLM — the gateway does not host official Prompt Enhancer weights. See [image-video-acceptance-2026-11-11.md](docs/image-video-acceptance-2026-11-11.md) for verification notes.

### MAGI-2 prompt enhancement

Save the **MAGI-2** (`magi-2`) guide. In **Generation Models**, select the guide and an LLM for your own MAGI-2 video workflow and bind `prompt` to its prompt input. This preset supplies the guide only. The gateway requests a timeline matching the requested duration, uses [SandAI’s templates](https://github.com/SandAI-org/MAGI-2/tree/7d76568cc97cae2c9788b4173a9a31cbf7e2f91c/inference/prompt_enhancement/prompts) and JSON schemas, and renders the caption as Markdown with the upstream renderer.

- **Text to video** uses `t2v.md`. With `ratio` set to `auto`, the gateway reads `global_layer.video_metadata.aspect_ratio`.
- **First frame to video** uses `i2v.md`. Set the image role to `first_frame` and configure a vision-capable LLM. When one model handles both vision and prompt writing, it receives the first-frame preview and visual observations. A separate prompt writer receives only the textual observations.
- **Reference, last-frame and paired-keyframe requests** keep the original prompt. Supported inputs depend on your workflow. Send `context_ir: false` to bypass enhancement for an existing prompt.

> [!IMPORTANT]
> The bundled **MAGI-2** templates, schemas and renderer are subject to the [MAGI Model Community License Agreement v1.0](src/comfyui2api/prompting/magi2/upstream/LICENSE), including Annex 1. Commercial use requires separate written authorization. Using the materials or outputs to train other models requires prior written permission. Redistribution requires retaining the license and [NOTICE](src/comfyui2api/prompting/magi2/upstream/NOTICE), identifying modifications and passing the same restrictions on to recipients.

---

## Authentication and Configuration

Authentication is **optional**: leave password and API key unset for open local use, or enable them to protect both the Web UI and `/v1/*` APIs. Browser sessions use [pwdlib](https://github.com/frankie567/pwdlib) (Argon2 hashing) and [itsdangerous](https://github.com/pallets/itsdangerous) signed `HttpOnly` cookies — no user tables required.

### 1. Recommended Production Setup

Generate an Argon2 password hash and set `AUTH_PASSWORD_HASH`, `AUTH_SECRET`, and `AUTH_API_KEY` in `.env`:

```bash
uv run python -c "from pwdlib import PasswordHash; print(PasswordHash.recommended().hash('replace-with-strong-password'))"
```

```env
AUTH_PASSWORD_HASH=$argon2id$v=19$m=65536,t=3,p=4$...
AUTH_SECRET=replace-with-high-entropy-secret
AUTH_API_KEY=replace-with-long-lived-api-key
# Set to true when serving behind HTTPS
AUTH_COOKIE_SECURE=false
```

### 2. Password & API Key Rotation in the UI

Once logged in, open **Settings → Security** to update your password or rotate the long-lived API key:
- Updated credentials persist in `DATA_DIR/auth.json` across restarts;
- Changing the password immediately invalidates active browser sessions without changing the API key;
- Saving a new API key immediately invalidates the old key; clients may authenticate via either header:
  - `Authorization: Bearer <API Key>`
  - `X-API-Key: <API Key>`
- You can also retrieve the active API key programmatically via `POST /auth/api-key` with your password.

<details>
<summary><b>Expand: Environment Variables Reference (.env.example)</b></summary>

| Variable | Default | Description |
| --- | --- | --- |
| `SERVICE_NAME` | `ComfyUI2API` | Display name of the gateway service |
| `DATA_DIR` | `/data` (Docker) / `./data` | Persistence directory for SQLite DB, task media, and `auth.json` |
| `AUTH_PASSWORD_HASH` | — | Recommended Argon2 password hash (preferred over plaintext `AUTH_PASSWORD`) |
| `AUTH_PASSWORD` | — | Plaintext login password for quick local testing |
| `AUTH_SECRET` | — | Signing secret for browser session cookies |
| `AUTH_API_KEY` | — | Long-lived API key (legacy `GATEWAY_TOKEN` / `AUTH_API_TOKEN` remain supported) |
| `AUTH_SESSION_TTL_SECONDS` | `86400` | Browser session lifetime in seconds (`300`–`2592000`) |
| `AUTH_COOKIE_NAME` | `comfyui2api_session` | Browser session cookie name |
| `AUTH_COOKIE_SECURE` | `false` | Require HTTPS for session cookies when set to `true` |
| `WORKER_COUNT` | `1` | Number of concurrent background task workers (`1`–`8`) |
| `SEED_COMFYUI_MODELS` | `true` | Seed ComfyUI examples in a new database. Existing models are kept. |
| `TASK_TIMEOUT_SECONDS` | `86400` | Maximum timeout per generation task in seconds |
| `POLL_SECONDS` | `5` | Polling interval in seconds, capped at 2 seconds for Tela video jobs |
| `REQUEST_LOG_MAX_ENTRIES` | `1000` | Maximum retained request audit entries (pruning never deletes task media) |
| `MAX_MEDIA_BYTES` | `536870912` | Max input media size in bytes (default 512 MiB) |
| `MEDIA_VIDEO_INTERVAL_SECONDS` | `2` | Frame sampling interval in seconds for reference video understanding |
| `MEDIA_MAX_DURATION_SECONDS` | `300` | Maximum reference video duration in seconds eligible for visual understanding |

> ComfyUI and Tela instance URLs/tokens, LLM providers, generation models, workflows, and model guides are all stored in the admin SQLite database and do not need to be placed in `.env`.

</details>

---

## Ecosystem and Positioning

### Built-in MCP Server (Model Context Protocol)

ComfyUI2API includes a native remote MCP server sharing the gateway's long-lived API key (`Authorization: Bearer <API Key>` or `X-API-Key`):

- **Streamable HTTP (Recommended)**: `POST /mcp` (supports MCP `2025-11-25`, `2025-06-18`, and `2025-03-26`)
- **Legacy HTTP+SSE**: `GET /mcp/sse` + `POST /mcp/messages` (for `2024-11-05` clients)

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

Exposes 11 tools (`check_health`, `list_models`, `get_model`, `generate_image`, `generate_video`, `get_task`, `wait_for_task`, `get_task_details`, `list_tasks`, `cancel_task`, `retry_task`) with optional `ImageContent` thumbnail/full previews and zero-loopback chaining of prior gateway task outputs (`/v1/tasks/tsk_xxx/outputs/output-1`).

### Toonflow Integration

From **Settings → Developer** or `GET /admin/export/toonflow.ts`, export the ready-to-use TypeScript provider file (retaining Provider ID `mediaGateway` for compatibility with existing Toonflow configurations). Import it into Toonflow, enter your gateway URL (and Gateway Token if auth is enabled), and use both image and video models over the unified task API.

<details>
<summary><b>Expand: Comparison with Other Open-Source ComfyUI API Projects</b></summary>

While designing ComfyUI2API, we studied existing ComfyUI API specifications and community wrappers to align with proven conventions:

- **Official Specs**: [Comfy-Org/ComfyUI OpenAPI](https://github.com/Comfy-Org/ComfyUI/blob/master/openapi.yaml), [openapi-v2.yaml](https://github.com/Comfy-Org/docs/blob/main/openapi-v2.yaml), and [API Quickstart](https://github.com/Comfy-Org/docs/blob/main/development/api-development/quickstart.mdx) — baseline conventions for API-format JSON workflows and output node retrieval.
- **Workflow Wrappers**: [ComfyUI_Rest_API](https://github.com/hay86/ComfyUI_Rest_API) (`$variable` node title bindings), [ComfyUI-OneAPI](https://github.com/puke3615/ComfyUI-OneAPI) (single-call workflow simplification), and [SaladTechnologies/comfyui-api](https://github.com/SaladTechnologies/comfyui-api) (stateless containerized OpenAPI server).
- **Queue & Reliability**: [ai-dock/comfyui-api-wrapper](https://github.com/ai-dock/comfyui-api-wrapper) (FastAPI async queues, cancellation, and multi-backend execution).

These projects focus on stateless API wrapping or in-ComfyUI plugins and do not combine **Context IR prompt orchestration, multimodal media understanding, Model Guides & Agent Skills, full-chain task auditing, cross-device chat persistence, Toonflow export, and an integrated conversational workbench**. ComfyUI2API builds on those proven API/queue practices while delivering a complete application gateway for both human creators and AI Agents.

</details>

---

## Project Structure & Verification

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
├── frontend/                    # React 19 + TypeScript + Tailwind CSS v4 + assistant-ui workbench & console
├── workflow/                    # Default ComfyUI API workflow template & notes
├── docs/                        # Acceptance records, API design specs, and README screenshots
├── scripts/                     # Docker LAN routing entrypoint & media storage migration utilities
├── tests/                       # Backend contract, auth, queue, storage, and skill-package tests
├── Dockerfile                   # Multi-stage build (Node 22 frontend + Python 3.12 + ffmpeg runtime)
├── compose.host-network.yaml    # Optional Docker host-networking LAN override
└── DESIGN.md / PRODUCT.md       # Design system specification & product principles
```

### Running Tests & Builds

Run `uv sync --locked --python 3.12` and `npm ci --prefix frontend` first. Install FFmpeg and FFprobe for the full media tests. See the [architecture and test conventions (Chinese)](docs/architecture/quality-gates.md).

```bash
# Run the same checks as CI. Add --architecture-only for a fast local check.
uv run --locked python scripts/verify.py

# Check architecture and report function code lines, complexity and nesting. File size only triggers warnings.
uv run --locked python scripts/verify.py --metrics

# Frontend unit tests & production build
npm test --prefix frontend
npm run build --prefix frontend

# Backend unit tests
uv run pytest -q
```

---

## License

Released under the [MIT License](LICENSE). Third-party official model prompt guides and reference materials bundled in this repository remain subject to their respective upstream licenses.

---

<div align="center">

If **ComfyUI2API** helps your local creative workflow or AI Agent stack, please consider giving it a **Star**!<br />
Contributions, [Issues](https://github.com/RyouMon/ComfyUI2API/issues), and Pull Requests for new Model Guides and workflow templates are welcome.

</div>
