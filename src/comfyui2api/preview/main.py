from __future__ import annotations

import json
import uuid
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Body, Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles

from comfyui2api.preview import examples as ex
from comfyui2api.schemas.common import ErrorInfo, ErrorResponse, TaskStatus
from comfyui2api.schemas.images import ImageGenerationRequest
from comfyui2api.schemas.models import ModelDescriptor, ModelList
from comfyui2api.schemas.tasks import CancelRequest, Task, TaskDetails, TaskList
from comfyui2api.schemas.videos import VideoGenerationRequest

_PACKAGED = Path(str(files("comfyui2api.preview"))) / "static"
_SOURCE = Path(__file__).resolve().parents[3] / "docs"
DOCS = _PACKAGED if _PACKAGED.is_dir() else _SOURCE / "api-design"
VENDOR = (
    _PACKAGED / "vendor"
    if _PACKAGED.is_dir()
    else _SOURCE / "api-reference" / "volcengine-ark" / "vendor"
)
VERSION = "1.0.0-draft.1"

DESCRIPTION = """**设计草案，等待接口对齐；不是已经上线的生成服务。**

这里的请求、响应和示例由独立的 FastAPI/Pydantic 声明生成。预览服务不连接数据库、LLM 或 ComfyUI；所有业务路由仅返回 `501 CONTRACT_PREVIEW_ONLY`。

- **图片生成、视频生成、任务管理**三组业务接口；模型目录用于发现能力。
- 两类创建都异步：先持久化任务与幂等记录，再返回 `202`，随后准备素材、执行 Context IR 和 ComfyUI。
- 图片可取消；不提供水印、流式生成、SSE 任务事件或同步返回 Base64 的分支。
- Context IR 由所选模型配置决定；保留直通 / 在线 IR / 本地 IR 三种使用方式。
- 不照搬云端配额；当前 H3 的 1–15 秒、360P 等来自模型配置。

[设计决策与字段迁移](/design) · [下载 OpenAPI JSON](/openapi.json?download=true) · [火山原始协议参考](http://127.0.0.1:19141/)

文档示例中的 `example-image` 是待配置模型；所有任务与媒体地址都是示意数据。
"""

security = HTTPBearer(
    auto_error=False,
    scheme_name="GatewayBearer",
    description="正式接口使用 ComfyUI2API 长期 API Key（Authorization: Bearer 或 X-API-Key）。设计预览不校验 API Key，也不会创建或停止任务。",
)


async def documented_auth(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
):
    # Metadata for OpenAPI only. No production credentials or services are read.
    return None


def error_response(code, message):
    return {
        "model": ErrorResponse,
        "description": message,
        "content": {
            "application/json": {
                "example": {
                    "error": {
                        "code": code,
                        "message": message,
                        "param": None,
                        "retryable": code in {"RATE_LIMITED", "SERVICE_UNAVAILABLE"},
                        "details": [],
                    },
                    "request_id": "req_example",
                }
            }
        },
    }


COMMON = {
    401: error_response("UNAUTHORIZED", "API Key 缺失或无效。"),
    403: error_response("FORBIDDEN", "无权访问该资源。metadata 不提供授权。"),
    422: error_response(
        "VALIDATION_ERROR", "请求结构、字段组合或模型能力不匹配；不静默忽略未知参数。"
    ),
    429: error_response("RATE_LIMITED", "请求频率或任务队列容量超出限制。"),
    503: error_response(
        "SERVICE_UNAVAILABLE", "服务暂不可用；未接受请求时不产生任务。"
    ),
    501: error_response(
        "CONTRACT_PREVIEW_ONLY", "此处是接口设计预览，尚未接入执行器。"
    ),
}
NOT_FOUND = {404: error_response("TASK_NOT_FOUND", "任务不存在、已删除或不可见。")}
ACCEPT_HEADERS = {
    "Location": {
        "description": "任务查询 URL。",
        "schema": {"type": "string"},
        "example": "/v1/tasks/tsk_demo_video",
    },
    "Retry-After": {
        "description": "建议轮询间隔（秒）。",
        "schema": {"type": "integer", "minimum": 1},
        "example": 2,
    },
    "Idempotency-Replayed": {
        "description": "true 表示返回原请求对应任务，而非再次提交。",
        "schema": {"type": "boolean"},
    },
}

IDEMPOTENCY = """必须提供 `Idempotency-Key`（建议 UUID）。同一调用身份 + 方法 + 路径下，相同 key 和相同请求返回同一任务的当前快照；请求内容不同返回 409。
接受记录先落盘再入队，跨重启有效。至少保留 24 小时；窗口内已删除任务的 key 返回 410，不重新生成。
新任务首次接受为 202；幂等重放为 200。网络超时重试原 key，用户重新生成使用新 key。
任务接受后才下载/解码素材、运行 IR；这些阶段失败也保留任务记录。校验失败 422 不创建任务，前端保留失败消息与重新生成入口。
上游提交结果未知时标记 stage=submission_unknown，按已知提交标识恢复；不能自动再次提交。"""

app = FastAPI(
    title="ComfyUI2API · 媒体生成 API 设计草案",
    version=VERSION,
    description=DESCRIPTION,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    openapi_tags=[
        {
            "name": "图片生成",
            "description": "文生图、参考图生成和按模型能力开放的蒙版编辑；统一异步队列，可取消，不支持水印或流式。",
        },
        {
            "name": "视频生成",
            "description": "借鉴 content + role；文生、首帧、尾帧、首尾帧、全能参考。",
        },
        {
            "name": "任务管理",
            "description": "图片与视频共享查询、列表、取消、详情、素材和产物访问；取消与删除分开。",
        },
        {
            "name": "模型目录",
            "description": "辅助接口：返回模型能力、默认值、公开工作流与扩展参数 Schema。",
        },
    ],
)


@app.middleware("http")
async def preview_headers(request: Request, call_next):
    request.state.request_id = "req_" + uuid.uuid4().hex
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["X-Contract-Preview"] = "true"
    response.headers["Cache-Control"] = "no-store"
    return response


def preview(request: Request):
    return JSONResponse(
        status_code=501,
        content=ErrorResponse(
            error=ErrorInfo(
                code="CONTRACT_PREVIEW_ONLY",
                message="这是 API 设计预览；未创建、查询、取消或删除任何真实任务。",
            ),
            request_id=request.state.request_id,
        ).model_dump(),
    )


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # Do not echo Base64 media, credentials, or complete user input in errors.
    items = [
        {"loc": list(e["loc"]), "type": e["type"], "message": e["msg"]}
        for e in exc.errors()
    ]
    body = ErrorResponse(
        error=ErrorInfo(
            code="VALIDATION_ERROR", message="请求不符合草案定义。", details=items
        ),
        request_id=request.state.request_id,
    )
    return JSONResponse(status_code=422, content=body.model_dump())


IdempotencyKey = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=200,
        pattern=r"^[!-~]+$",
        description="同一次创建重试必须复用；用户重新生成必须换新 key。",
    ),
]


@app.post(
    "/v1/images/generations",
    tags=["图片生成"],
    operation_id="createImageGeneration",
    summary="创建图片生成任务",
    status_code=202,
    response_model=Task,
    dependencies=[Depends(documented_auth)],
    responses={
        **COMMON,
        202: {
            "description": "新任务已持久化并入队。",
            "headers": ACCEPT_HEADERS,
            "content": {"application/json": {"example": ex.IMAGE_QUEUED}},
        },
        200: {
            "model": Task,
            "description": "幂等重放：原任务的当前快照。",
            "headers": ACCEPT_HEADERS,
            "content": {"application/json": {"example": ex.IMAGE_COMPLETED}},
        },
        409: error_response("IDEMPOTENCY_CONFLICT", "同一 key 已用于不同参数。"),
        410: error_response(
            "IDEMPOTENCY_TASK_DELETED",
            "幂等记录尚有效，但原任务已删除；必须显式使用新 key。",
        ),
    },
    description=IDEMPOTENCY
    + "\n\n无 images 为文生图，有 images 为参考图生成；有 mask 为局部重绘。后两者需要模型明确支持。n 是准确数量；部分失败保留已完成图片，任务标记 failed 并给出各失败索引。",
)
async def create_image(
    request: Request,
    body: Annotated[ImageGenerationRequest, Body(openapi_examples=ex.IMAGE_EXAMPLES)],
    idempotency_key: IdempotencyKey,
):
    return preview(request)


@app.post(
    "/v1/videos/generations",
    tags=["视频生成"],
    operation_id="createVideoGeneration",
    summary="创建视频生成任务",
    status_code=202,
    response_model=Task,
    dependencies=[Depends(documented_auth)],
    responses={
        **COMMON,
        202: {
            "description": "新任务已持久化并入队。",
            "headers": ACCEPT_HEADERS,
            "content": {"application/json": {"example": ex.QUEUED_TASK}},
        },
        200: {
            "model": Task,
            "description": "幂等重放：原任务的当前快照。",
            "headers": ACCEPT_HEADERS,
            "content": {"application/json": {"example": ex.COMPLETED_TASK}},
        },
        409: error_response("IDEMPOTENCY_CONFLICT", "同一 key 已用于不同参数。"),
        410: error_response(
            "IDEMPOTENCY_TASK_DELETED", "原任务已删除，不能靠重试原 key 重新生成。"
        ),
    },
    description=IDEMPOTENCY
    + "\n\ncontent 必须恰好一项 text。首尾帧和全能参考互斥；尾帧可单独输入。全能参考至少包含图片或视频。IR 模型先理解所有视觉素材，再编排提示词；尚未实现的音频理解必须标记 skipped，不把频谱当作理解。直通模型不改写 text。\n\n比例、分辨率、时长、音频开关、采样方案均按模型能力校验。H3 当前仍支持 1 秒 / 360P；不引入云端 4 秒下限。",
)
async def create_video(
    request: Request,
    body: Annotated[VideoGenerationRequest, Body(openapi_examples=ex.VIDEO_EXAMPLES)],
    idempotency_key: IdempotencyKey,
):
    return preview(request)


@app.get(
    "/v1/tasks",
    tags=["任务管理"],
    operation_id="listTasks",
    summary="分页与筛选图片 / 视频任务",
    response_model=TaskList,
    dependencies=[Depends(documented_auth)],
    responses={
        **COMMON,
        200: {
            "content": {
                "application/json": {
                    "example": {
                        "object": "list",
                        "data": [ex.IMAGE_COMPLETED, ex.COMPLETED_TASK],
                        "next_cursor": None,
                        "has_more": False,
                    }
                }
            }
        },
    },
    description="默认返回调用身份可见的任务，按 created_at/id 倒序。筛选条件取交集。游标翻页必须保持原筛选；非法或不匹配游标返回 422。session_id 与 client_id 只匹配创建时 metadata 中的值，不构成权限隔离。",
)
async def list_tasks(
    request: Request,
    type: Literal["image", "video"] | None = None,
    model: str | None = None,
    status: Annotated[
        list[TaskStatus] | None,
        Query(description="可重复，例如 status=queued&status=running。"),
    ] = None,
    client_id: str | None = None,
    session_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: str | None = None,
):
    return preview(request)


@app.get(
    "/v1/tasks/{task_id}",
    tags=["任务管理"],
    operation_id="getTask",
    summary="查询任务状态及产物",
    response_model=Task,
    dependencies=[Depends(documented_auth)],
    responses={
        **COMMON,
        **NOT_FOUND,
        200: {
            "headers": {"Retry-After": ACCEPT_HEADERS["Retry-After"]},
            "content": {
                "application/json": {
                    "examples": {
                        "completed": {
                            "summary": "视频完成",
                            "value": ex.COMPLETED_TASK,
                        },
                        "image": {"summary": "图片完成", "value": ex.IMAGE_COMPLETED},
                        "partial": {
                            "summary": "图片部分失败，仍保留产物",
                            "value": ex.PARTIAL_FAILURE,
                        },
                        "cancelling": {
                            "summary": "取消待确认",
                            "value": ex.CANCELLING_TASK,
                        },
                    }
                }
            },
        },
    },
    description="轮询接口；completed/failed/cancelled 为终态。状态迁移不会由查看、返回、断连或轮询停止触发。客户端按 task_id 定位消息、按 version 防止旧响应覆盖新结果。outputs 对两种媒体采用相同结构；结果地址留在本地网关，不直接依赖供应商短期 CDN URL。",
)
async def get_task(request: Request, task_id: str):
    return preview(request)


@app.post(
    "/v1/tasks/{task_id}/cancel",
    tags=["任务管理"],
    operation_id="cancelTask",
    summary="显式取消指定图片 / 视频任务",
    response_model=Task,
    dependencies=[Depends(documented_auth)],
    responses={
        **COMMON,
        **NOT_FOUND,
        200: {
            "description": "取消已确认，或任务早已终止；返回当前快照。",
            "content": {"application/json": {"example": ex.CANCELLED_TASK}},
        },
        202: {
            "model": Task,
            "description": "已接受取消，尚在等待执行器停止确认；继续轮询。",
            "content": {"application/json": {"example": ex.CANCELLING_TASK}},
        },
        409: error_response(
            "CANCEL_NOT_SUPPORTED",
            "执行器无法安全停止此任务，任务保持真实状态，不伪报 cancelled。",
        ),
    },
    description="适用于排队、素材准备、Context IR 和 ComfyUI 执行阶段。请求幂等；重复点击不会影响其他任务。body 可省略。\n\n运行中先进入 cancelling，收到指定 prompt_id 的停止确认才进入 cancelled。不能通过全局中断碰停另一个任务；无法安全定位时返回 409。取消传递失败会在 cancellation.error 中报告，并继续跟踪真实执行状态。在停止确认前任务已完成且产物已保存时，可从 cancelling 转为 completed；已确认的 cancelled 不得被后到回执改写。\n\n若完成结果已经提交，取消返回该 completed 任务，不抹掉产物。终态不可被取消改写。关闭页面、切换会话、停止轮询均不得自动调用此接口。",
)
async def cancel_task(
    request: Request, task_id: str, body: CancelRequest | None = None
):
    return preview(request)


@app.get(
    "/v1/tasks/{task_id}/details",
    tags=["任务管理"],
    operation_id="getTaskDetails",
    summary="原始输入、Context IR、字段映射与执行记录",
    response_model=TaskDetails,
    dependencies=[Depends(documented_auth)],
    responses={
        **COMMON,
        **NOT_FOUND,
        200: {"content": {"application/json": {"example": ex.TASK_DETAILS}}},
    },
    description="为管理日志和重新生成提供完整记录。原始输入、素材清单、理解结果、IR 整理出的字段、最终规范化参数、ComfyUI 提交回执与错误分层返回。处理中尚不存在的数据为 null 或空列表。所有阶段输入输出均脱敏；不暴露凭据、内部地址、宿主机路径和隐藏推理。轮询状态用轻量 getTask。",
)
async def get_details(request: Request, task_id: str):
    return preview(request)


BINARY_RESPONSES = {
    **COMMON,
    **NOT_FOUND,
    200: {
        "description": "二进制文件；使用同一长期 API Key。",
        "content": {
            "application/octet-stream": {
                "schema": {"type": "string", "format": "binary"}
            }
        },
        "headers": {
            "Content-Type": {"schema": {"type": "string"}},
            "Content-Disposition": {"schema": {"type": "string"}},
            "Accept-Ranges": {"schema": {"type": "string", "enum": ["bytes"]}},
        },
    },
    206: {
        "description": "Range 分段读取成功。",
        "content": {
            "application/octet-stream": {
                "schema": {"type": "string", "format": "binary"}
            }
        },
        "headers": {"Content-Range": {"schema": {"type": "string"}}},
    },
    416: error_response("RANGE_NOT_SATISFIABLE", "Range 超出文件范围。"),
}


@app.get(
    "/v1/tasks/{task_id}/inputs/{input_id}",
    tags=["任务管理"],
    operation_id="getTaskInput",
    summary="读取已持久化的原始素材",
    response_class=Response,
    dependencies=[Depends(documented_auth)],
    responses=BINARY_RESPONSES,
    description="按登记的 input_id 取文件，不接收任意文件路径。用于预览与重新生成复用，必须保留素材和 role 的对应关系。",
)
async def get_input(
    request: Request,
    task_id: str,
    input_id: str,
    range: Annotated[str | None, Header(alias="Range")] = None,
):
    return preview(request)


@app.get(
    "/v1/tasks/{task_id}/outputs/{output_id}",
    tags=["任务管理"],
    operation_id="getTaskOutput",
    summary="预览 / 下载图片或视频产物",
    response_class=Response,
    dependencies=[Depends(documented_auth)],
    responses=BINARY_RESPONSES,
    description="图片、视频及附属音频均从该地址交付；Content-Type 区分媒体。只访问已登记且已写完的产物；任务未完成不代表已完成的部分产物必须被隐藏。支持 Range 便于视频播放，download=true 设置附件下载。",
)
async def get_output(
    request: Request,
    task_id: str,
    output_id: str,
    download: bool = False,
    range: Annotated[str | None, Header(alias="Range")] = None,
):
    return preview(request)


@app.delete(
    "/v1/tasks/{task_id}",
    tags=["任务管理"],
    operation_id="deleteTask",
    summary="删除已结束任务的历史记录",
    status_code=204,
    response_class=Response,
    dependencies=[Depends(documented_auth)],
    responses={
        **COMMON,
        **NOT_FOUND,
        204: {"description": "该终态记录已删除。"},
        409: error_response(
            "TASK_NOT_TERMINAL",
            "运行中或正在取消的任务禁止删除；先明确取消并等待终态。",
        ),
    },
    description="只接受 completed/failed/cancelled；绝不隐含停止操作。删除历史与该任务专属且无其他引用的托管文件，不删除用户原始文件或其他任务引用的素材。保留幂等去重墓碑到有效期结束，后续查询返回 404。界面必须由用户明确发起，导航不得调用。",
)
async def delete_task(request: Request, task_id: str):
    return preview(request)


@app.get(
    "/v1/models",
    tags=["模型目录"],
    operation_id="listGenerationModels",
    summary="列出启用的图片与视频模型",
    response_model=ModelList,
    dependencies=[Depends(documented_auth)],
    responses={
        **COMMON,
        200: {
            "content": {
                "application/json": {
                    "example": {
                        "object": "list",
                        "data": [ex.VIDEO_MODEL, ex.IMAGE_MODEL],
                    }
                }
            }
        },
    },
    description="参数范围来自模型配置，不来自 OpenAPI 的全局字段集合。只返回已启用模型与工作流，不暴露 API JSON、ComfyUI 地址或 LLM 密钥。示例仅用于设计讨论。",
)
async def list_models(request: Request, type: Literal["image", "video"] | None = None):
    return preview(request)


@app.get(
    "/v1/models/{model_id}",
    tags=["模型目录"],
    operation_id="getGenerationModel",
    summary="查询模型能力和扩展参数定义",
    response_model=ModelDescriptor,
    dependencies=[Depends(documented_auth)],
    responses={
        **COMMON,
        404: error_response("MODEL_NOT_FOUND", "模型不存在、停用或不可见。"),
        200: {
            "content": {
                "application/json": {
                    "examples": {
                        "video": {
                            "summary": "H3 视频能力示例",
                            "value": ex.VIDEO_MODEL,
                        },
                        "image": {
                            "summary": "待配置图片模型示例",
                            "value": ex.IMAGE_MODEL,
                        },
                    }
                }
            }
        },
    },
    description="客户端根据 capabilities 生成模式、比例、分辨率和时长选项，根据 parameters_schema 生成扩展参数控件。不支持的字段、值、n、格式、音频开关和尺寸一律 422。Context IR 不能覆盖用户显式参数。",
)
async def get_model(request: Request, model_id: str):
    return preview(request)


def _mark_preview_operation(op) -> None:
    if not isinstance(op, dict) or "responses" not in op:
        return
    op["x-implementation-status"] = "planned"
    for response in op["responses"].values():
        response.setdefault("headers", {})["X-Request-ID"] = {
            "schema": {"type": "string"},
            "description": "本次 HTTP 请求的跟踪 ID；不是任务 ID。",
        }


def _order_request_properties(schema: dict) -> None:
    schemas = schema["components"]["schemas"]
    for key in ("HTTPValidationError", "ValidationError"):
        schemas.pop(key, None)
    for name, front in {
        "ImageGenerationRequest": [
            "model",
            "prompt",
            "images",
            "mask",
            "negative_prompt",
            "n",
        ],
        "VideoGenerationRequest": ["model", "content", "mode", "duration"],
    }.items():
        props = schemas[name]["properties"]
        schemas[name]["properties"] = {
            k: props[k] for k in front + [k for k in props if k not in front]
        }


def contract_openapi():
    if app.openapi_schema is None:
        schema = get_openapi(
            title=app.title,
            version=VERSION,
            description=DESCRIPTION,
            routes=app.routes,
            tags=app.openapi_tags,
            servers=[
                {
                    "url": "http://127.0.0.1:19142",
                    "description": "设计预览：不执行任何生成、取消或删除操作",
                }
            ],
        )
        schema["x-contract-status"] = "draft-not-implemented"
        schema["x-source-reviewed-at"] = "2026-11-11"
        schema["x-preview-only"] = True
        for item in schema["paths"].values():
            for op in item.values():
                _mark_preview_operation(op)
        _order_request_properties(schema)
        app.openapi_schema = schema
    return app.openapi_schema


app.openapi = contract_openapi
app.mount("/assets", StaticFiles(directory=VENDOR), name="swagger-assets")


@app.get("/", include_in_schema=False)
@app.get("/docs", include_in_schema=False)
async def docs():
    return HTMLResponse((DOCS / "index.html").read_text(encoding="utf-8-sig"))


@app.get("/design", include_in_schema=False)
async def design():
    return HTMLResponse((DOCS / "design.html").read_text(encoding="utf-8-sig"))


@app.get("/openapi.json", include_in_schema=False)
async def openapi(download: bool = False):
    headers = (
        {
            "Content-Disposition": 'attachment; filename="comfyui2api-v1-draft.openapi.json"'
        }
        if download
        else {}
    )
    return JSONResponse(app.openapi(), headers=headers)


def export_openapi(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(app.openapi(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    export_openapi(DOCS / "openapi.json")
    print(DOCS / "openapi.json")
