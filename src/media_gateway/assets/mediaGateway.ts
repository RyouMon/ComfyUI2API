type MediaInput =
  | { type: "url"; url: string; mimeType?: string; name?: string }
  | { type: "base64"; data: string; mimeType: string; name?: string }
  | { type: "binary"; data: Uint8Array; mimeType: string; name?: string };

type MediaAsset = MediaInput & { mediaType: "image" | "video" | "audio" };
type VideoRequest = {
  model: string;
  prompt: string;
  mode?: unknown;
  images?: MediaInput[];
  videos?: MediaInput[];
  audios?: MediaInput[];
  firstFrame?: MediaInput;
  lastFrame?: MediaInput;
  referenceOrder?: unknown[];
  duration?: number;
  seconds?: number;
  ratio?: string;
  resolution?: string;
  generateAudio?: boolean;
  watermark?: boolean;
  other?: Record<string, unknown>;
};

type ProviderTaskData = {
  kind: string;
  taskId: string;
  model: string;
  deadline: number;
};

type Context = {
  config: { apiUrl?: unknown; apiKey?: unknown };
  signal?: AbortSignal;
  saveTaskData?: (data: ProviderTaskData) => Promise<void>;
  tool: { fetch: (input: string, init?: Record<string, unknown>) => Promise<Response> };
};

type GatewayMedia = { type: "base64"; data: string; mimeType: string; name: string };
type GatewayTask = { id?: unknown; status?: unknown; error?: unknown; cancellation?: unknown };

const PROVIDER_ID = "mediaGateway";
const MODEL_IDS = ["minimaxh3", "minimaxh3-context-ir", "minimaxh3-local-context-ir"];
const TOTAL_TIMEOUT_MS = 60 * 60 * 1000;
const REQUEST_TIMEOUT_MS = 600 * 1000;
const EVENT_RECONNECT_MS = 1000;
const RATIOS = ["1:1", "2:3", "3:2", "3:4", "4:3", "9:16", "16:9", "21:9"];
const RESOLUTIONS = ["360P", "416P", "480P", "540P", "640P", "720P", "768P", "832P", "928P", "1024P", "1080P", "custom"];

function cancellationError(): Error {
  return Object.assign(new Error("已停止等待视频结果"), { code: "MEDIA_TASK_CANCELLED" });
}

function checkAborted(context: Context): void {
  if (context.signal?.aborted) throw cancellationError();
}

function baseUrlOf(context: Context): string {
  const value = typeof context.config.apiUrl === "string" ? context.config.apiUrl.trim() : "";
  if (!value) throw new Error("请填写 ComfyUI2API 地址");
  let parsed: URL;
  try { parsed = new URL(value); } catch { throw new Error("ComfyUI2API 地址必须是 HTTP(S) 地址"); }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") throw new Error("ComfyUI2API 地址必须是 HTTP(S) 地址");
  return value.replace(/\/+$/, "");
}

function headersOf(context: Context, json = false): Record<string, string> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const apiKey = typeof context.config.apiKey === "string" ? context.config.apiKey.trim() : "";
  if (apiKey) headers.Authorization = "Bearer " + apiKey;
  if (json) headers["Content-Type"] = "application/json";
  return headers;
}

function responseJson(text: string): unknown {
  if (!text.trim()) return {};
  try { return JSON.parse(text); } catch { return { raw: text.slice(0, 2000) }; }
}

function errorText(payload: unknown, fallback: string): string {
  if (typeof payload === "string" && payload.trim()) return payload.trim().slice(0, 2000);
  if (payload && typeof payload === "object") {
    const record = payload as Record<string, unknown>;
    const detail = record.detail;
    if (typeof detail === "string" && detail.trim()) return detail.trim().slice(0, 2000);
    if (detail && typeof detail === "object" && typeof (detail as Record<string, unknown>).message === "string") return String((detail as Record<string, unknown>).message).slice(0, 2000);
    if (typeof record.message === "string" && record.message.trim()) return record.message.trim().slice(0, 2000);
    if (typeof record.raw === "string" && record.raw.trim()) return record.raw.trim().slice(0, 2000);
  }
  return fallback;
}

function toBase64(bytes: Uint8Array): string {
  let result = "";
  for (let offset = 0; offset < bytes.length; offset += 0x8000) result += String.fromCharCode(...bytes.subarray(offset, Math.min(offset + 0x8000, bytes.length)));
  return btoa(result);
}

function safeName(value: unknown, fallback: string): string {
  const raw = typeof value === "string" ? value.split(/[\\/]/).pop() || "" : "";
  return raw.replace(/[^A-Za-z0-9._-]+/g, "_").replace(/^\.+|\.+$/g, "") || fallback;
}

function defaultMime(mediaType: "image" | "video" | "audio"): string {
  return mediaType === "image" ? "image/png" : mediaType === "video" ? "video/mp4" : "audio/wav";
}

function decodeBase64(value: string, declaredMime: string): { data: string; mimeType: string } {
  let data = value.trim();
  let mimeType = declaredMime.trim();
  if (data.startsWith("data:")) {
    const comma = data.indexOf(",");
    const header = comma >= 0 ? data.slice(5, comma) : "";
    if (comma < 0 || !header.toLowerCase().includes(";base64")) throw new Error("参考素材只支持 base64 或 data URL");
    mimeType = header.split(";", 1)[0] || mimeType;
    data = data.slice(comma + 1);
  }
  if (!data) throw new Error("参考素材 base64 内容为空");
  return { data, mimeType };
}

async function withTimeout<T>(context: Context, url: string, init: Record<string, unknown>, timeoutMs: number, read: (response: Response) => Promise<T>): Promise<{ response: Response; value: T }> {
  checkAborted(context);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const abortParent = () => controller.abort();
  context.signal?.addEventListener("abort", abortParent, { once: true });
  try {
    const response = await context.tool.fetch(url, { ...init, signal: controller.signal });
    return { response, value: await read(response) };
  } finally {
    clearTimeout(timer);
    context.signal?.removeEventListener("abort", abortParent);
  }
}

async function mediaToGateway(context: Context, input: MediaInput, mediaType: "image" | "video" | "audio", index: number): Promise<GatewayMedia> {
  checkAborted(context);
  if (!input || typeof input !== "object") throw new Error("参考素材格式无效");
  const fallback = mediaType + "-" + index;
  if (input.type === "url") {
    let url: URL;
    try { url = new URL(input.url); } catch { throw new Error("参考素材 URL 无效"); }
    if (!["http:", "https:"].includes(url.protocol)) throw new Error("参考素材 URL 必须是 HTTP(S) 地址");
    const fetched = await withTimeout(context, input.url, { method: "GET", headers: { Accept: "*/*" } }, REQUEST_TIMEOUT_MS, (response) => response.arrayBuffer());
    if (!fetched.response.ok) throw new Error("下载参考素材失败，HTTP " + fetched.response.status);
    return { type: "base64", data: toBase64(new Uint8Array(fetched.value)), mimeType: fetched.response.headers.get("content-type")?.split(";", 1)[0]?.trim() || input.mimeType || defaultMime(mediaType), name: safeName(input.name || url.pathname, fallback) };
  }
  if (input.type === "base64") {
    const decoded = decodeBase64(input.data, input.mimeType || defaultMime(mediaType));
    return { type: "base64", data: decoded.data, mimeType: decoded.mimeType || defaultMime(mediaType), name: safeName(input.name, fallback) };
  }
  if (input.type === "binary") {
    if (!(input.data instanceof Uint8Array) || input.data.length === 0) throw new Error("参考素材二进制内容为空");
    return { type: "base64", data: toBase64(input.data), mimeType: input.mimeType || defaultMime(mediaType), name: safeName(input.name, fallback) };
  }
  throw new Error("参考素材类型不支持");
}

function taskFromPayload(payload: unknown): GatewayTask { return payload && typeof payload === "object" && !Array.isArray(payload) ? payload as GatewayTask : {}; }
function taskFailure(task: GatewayTask): Error { const failure = task.error && typeof task.error === "object" ? task.error as Record<string, unknown> : {}; return Object.assign(new Error(typeof failure.message === "string" ? failure.message : "视频任务失败"), { code: "MEDIA_TASK_FAILED" }); }
function taskCancelled(task: GatewayTask): Error { const cancellation = task.cancellation && typeof task.cancellation === "object" ? task.cancellation as Record<string, unknown> : {}; return Object.assign(cancellationError(), { remoteReason: typeof cancellation.reason === "string" ? cancellation.reason : "用户停止" }); }
function isTerminal(task: GatewayTask): boolean { return task.status === "completed" || task.status === "failed" || task.status === "cancelled"; }

async function cancelGatewayTask(context: Context, taskId: string): Promise<void> {
  const baseUrl = baseUrlOf(context);
  try {
    await context.tool.fetch(baseUrl + "/v1/videos/" + encodeURIComponent(taskId) + "/cancel", { method: "POST", headers: headersOf(context, true), body: "{}" });
  } catch { /* The gateway also cancels on event-stream disconnect; this call is best effort. */ }
}

function eventData(frame: string): string { return frame.split(/\r?\n/).filter((line) => line.startsWith("data:")).map((line) => line.slice(5).replace(/^ /, "")).join("\n"); }

async function waitForTaskStream(context: Context, taskId: string, deadline: number): Promise<GatewayTask> {
  const baseUrl = baseUrlOf(context);
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), Math.max(1, Math.min(deadline - Date.now(), TOTAL_TIMEOUT_MS)));
  const abortParent = () => controller.abort();
  context.signal?.addEventListener("abort", abortParent, { once: true });
  try {
    const response = await context.tool.fetch(baseUrl + "/v1/videos/" + encodeURIComponent(taskId) + "/events?cancel_on_disconnect=true", { method: "GET", headers: { ...headersOf(context), Accept: "text/event-stream", "Cache-Control": "no-cache" }, signal: controller.signal });
    if (!response.ok) throw Object.assign(new Error(errorText(responseJson(await response.text()), "连接视频事件流失败，HTTP " + response.status)), { code: response.status === 404 ? "MEDIA_TASK_NOT_FOUND" : "MEDIA_EVENT_HTTP" });
    if (!response.body) throw Object.assign(new Error("ComfyUI2API 没有返回事件流"), { code: "MEDIA_EVENT_PROTOCOL" });
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let last: GatewayTask = {};
    try {
      while (true) {
        checkAborted(context);
        if (Date.now() >= deadline) throw new Error("等待视频结果超时");
        const chunk = await reader.read();
        if (chunk.done) break;
        buffer += decoder.decode(chunk.value, { stream: true });
        while (true) {
          const match = buffer.match(/\r?\n\r?\n/);
          if (!match || match.index === undefined) break;
          const frame = buffer.slice(0, match.index);
          buffer = buffer.slice(match.index + match[0].length);
          const data = eventData(frame);
          if (!data) continue;
          last = taskFromPayload(responseJson(data));
          if (isTerminal(last)) return last;
        }
      }
      buffer += decoder.decode();
      const finalData = eventData(buffer);
      if (finalData) last = taskFromPayload(responseJson(finalData));
      if (isTerminal(last)) return last;
      throw Object.assign(new Error("视频事件流提前结束"), { code: "MEDIA_EVENT_ENDED" });
    } finally {
      try { await reader.cancel(); } catch { /* stream already closed */ }
      reader.releaseLock();
    }
  } finally {
    clearTimeout(timeout);
    context.signal?.removeEventListener("abort", abortParent);
  }
}

async function downloadTaskVideo(context: Context, taskId: string): Promise<MediaAsset[]> {
  const fetched = await withTimeout(context, baseUrlOf(context) + "/v1/videos/" + encodeURIComponent(taskId) + "/content", { method: "GET", headers: headersOf(context) }, REQUEST_TIMEOUT_MS, (response) => response.arrayBuffer());
  if (!fetched.response.ok) throw new Error(errorText(responseJson(new TextDecoder().decode(fetched.value)), "下载视频失败，HTTP " + fetched.response.status));
  return [{ mediaType: "video", type: "binary", data: new Uint8Array(fetched.value), mimeType: fetched.response.headers.get("content-type")?.split(";", 1)[0]?.trim() || "video/mp4", name: taskId + ".mp4" }];
}

async function waitForTask(context: Context, taskId: string, deadline: number): Promise<MediaAsset[]> {
  let cancelSent = false;
  const onAbort = () => { if (!cancelSent) { cancelSent = true; void cancelGatewayTask(context, taskId); } };
  context.signal?.addEventListener("abort", onAbort, { once: true });
  let lastError: unknown;
  try {
    while (Date.now() < deadline) {
      checkAborted(context);
      try {
        const task = await waitForTaskStream(context, taskId, deadline);
        if (task.status === "completed") return await downloadTaskVideo(context, taskId);
        if (task.status === "failed") throw taskFailure(task);
        if (task.status === "cancelled") throw taskCancelled(task);
      } catch (error) {
        if (context.signal?.aborted) throw cancellationError();
        const code = error && typeof error === "object" && "code" in error ? String((error as Record<string, unknown>).code) : "";
        if (["MEDIA_TASK_FAILED", "MEDIA_TASK_CANCELLED", "MEDIA_TASK_NOT_FOUND"].includes(code)) throw error;
        lastError = error;
        if (Date.now() >= deadline) break;
        await new Promise<void>((resolve, reject) => { const timer = setTimeout(resolve, EVENT_RECONNECT_MS); const onCancel = () => { clearTimeout(timer); reject(cancellationError()); }; context.signal?.addEventListener("abort", onCancel, { once: true }); });
      }
    }
  } finally { context.signal?.removeEventListener("abort", onAbort); }
  throw new Error("等待视频结果超时" + (lastError instanceof Error ? "：" + lastError.message : ""));
}

function normaliseMode(request: VideoRequest): { mode: string; frameMode: boolean } {
  const name = Array.isArray(request.mode) ? "reference" : String(request.mode || "");
  const frameMode = ["startEndRequired", "endFrameOptional", "startFrameOptional"].includes(name);
  if (frameMode || name === "text" || name === "singleImage") return { mode: name, frameMode };
  return { mode: name === "reference" ? "reference" : request.firstFrame || request.lastFrame ? "image" : "reference", frameMode };
}

export default {
  id: "mediaGateway",
  label: "ComfyUI2API",
  version: "3.3.0",
  readme: "调用本地或自建 ComfyUI2API。支持 MiniMax H3、Context IR、本地 Context IR、1 到 15 秒、首尾帧、图片/视频/音频参考素材，以及按任务 ID停止对应的 ComfyUI 任务。",
  rules: [
    {
      type: "input",
      field: "apiUrl",
      title: "ComfyUI2API 地址",
      value: "http://127.0.0.1:19140",
      props: { type: "text", autocomplete: "url" },
    },
    {
      type: "input",
      field: "apiKey",
      title: "Gateway Token（可选）",
      value: "",
      props: { type: "password", showPassword: true, autocomplete: "off" },
    },
  ],
  models: [
    {
      id: "minimaxh3",
      label: "MiniMax H3 · 完整提示词",
      type: "video",
      mode: ["text", "singleImage", "startEndRequired", "endFrameOptional", "startFrameOptional", ["imageReference:9", "videoReference:3", "audioReference:3"]],
      audio: true,
      imageRatios: ["1:1", "2:3", "3:2", "3:4", "4:3", "9:16", "16:9", "21:9"],
      durationResolutionMap: [{ duration: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15], resolution: ["360P", "416P", "480P", "540P", "640P", "720P", "768P", "832P", "928P", "1024P", "1080P", "custom"] }],
    },
    {
      id: "minimaxh3-context-ir",
      label: "MiniMax H3 · Context IR（在线）",
      type: "video",
      mode: ["text", "singleImage", "startEndRequired", "endFrameOptional", "startFrameOptional", ["imageReference:9", "videoReference:3", "audioReference:3"]],
      audio: true,
      imageRatios: ["1:1", "2:3", "3:2", "3:4", "4:3", "9:16", "16:9", "21:9"],
      durationResolutionMap: [{ duration: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15], resolution: ["360P", "416P", "480P", "540P", "640P", "720P", "768P", "832P", "928P", "1024P", "1080P", "custom"] }],
    },
    {
      id: "minimaxh3-local-context-ir",
      label: "MiniMax H3 · Context IR（本地）",
      type: "video",
      mode: ["text", "singleImage", "startEndRequired", "endFrameOptional", "startFrameOptional", ["imageReference:9", "videoReference:3", "audioReference:3"]],
      audio: true,
      imageRatios: ["1:1", "2:3", "3:2", "3:4", "4:3", "9:16", "16:9", "21:9"],
      durationResolutionMap: [{ duration: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15], resolution: ["360P", "416P", "480P", "540P", "640P", "720P", "768P", "832P", "928P", "1024P", "1080P", "custom"] }],
    },
  ],
  async generateVideo(this: Context, request: VideoRequest): Promise<MediaAsset[]> {
    checkAborted(this);
    if (!MODEL_IDS.includes(request.model)) throw new Error("未指定或不支持的 ComfyUI2API 模型");
    const prompt = typeof request.prompt === "string" ? request.prompt.trim() : "";
    if (!prompt) throw new Error("请填写视频提示词");
    if (request.generateAudio === false) throw new Error("当前 H3 工作流固定保留音频输出");
    if (request.watermark === true) throw new Error("当前 H3 工作流不提供水印选项");
    const images = request.images || [];
    const videos = request.videos || [];
    const audios = request.audios || [];
    const { mode, frameMode } = normaliseMode(request);
    const firstFrame = request.firstFrame;
    const lastFrame = request.lastFrame;
    if (frameMode && (videos.length || audios.length)) throw new Error("首尾帧模式不能传入参考视频或参考音频");
    if (mode === "text" && (images.length || videos.length || audios.length || firstFrame || lastFrame)) throw new Error("文生视频模式不能传入参考素材");
    if (mode === "singleImage" && images.length !== 1) throw new Error("单图模式需要且只能提供一张图片");
    if (mode === "startEndRequired" && (!firstFrame || !lastFrame)) throw new Error("首尾帧必填模式需要同时提供首帧和尾帧");
    if (mode === "endFrameOptional" && !firstFrame) throw new Error("尾帧可选模式至少需要首帧");
    if (mode === "startFrameOptional" && !lastFrame) throw new Error("首帧可选模式至少需要尾帧");
    if (!frameMode && mode !== "text" && mode !== "singleImage" && images.length + videos.length + audios.length > 15) throw new Error("参考素材最多支持 15 个");
    const duration = request.duration ?? request.seconds ?? 5;
    if (!Number.isInteger(duration) || duration < 1 || duration > 15) throw new Error("视频时长必须是 1 到 15 的整数秒");
    const ratio = request.ratio || "16:9";
    if (!RATIOS.includes(ratio)) throw new Error("画面比例不受当前 H3 工作流支持");
    const resolution = request.resolution || "480P";
    if (!RESOLUTIONS.includes(resolution === "CUSTOM" ? "custom" : resolution.toUpperCase())) throw new Error("分辨率不受当前 H3 工作流支持");
    const keyframeRequest = frameMode || Boolean(firstFrame || lastFrame);
    const gatewayImages: GatewayMedia[] = [];
    const gatewayVideos: GatewayMedia[] = [];
    const gatewayAudios: GatewayMedia[] = [];
    let gatewayFirstFrame: GatewayMedia | undefined;
    let gatewayLastFrame: GatewayMedia | undefined;
    if (keyframeRequest) {
      if (firstFrame) gatewayFirstFrame = await mediaToGateway(this, firstFrame, "image", 1);
      if (lastFrame) gatewayLastFrame = await mediaToGateway(this, lastFrame, "image", 2);
    } else {
      for (let index = 0; index < images.length; index += 1) gatewayImages.push(await mediaToGateway(this, images[index], "image", index + 1));
    }
    if (!keyframeRequest && mode !== "text" && mode !== "singleImage") {
      for (let index = 0; index < videos.length; index += 1) gatewayVideos.push(await mediaToGateway(this, videos[index], "video", index + 1));
      for (let index = 0; index < audios.length; index += 1) gatewayAudios.push(await mediaToGateway(this, audios[index], "audio", index + 1));
    }
    const other = request.other || {};
    const body: Record<string, unknown> = { model: request.model, prompt, duration, seconds: duration, ratio, resolution, mode, images: keyframeRequest ? [] : gatewayImages, videos: gatewayVideos, audios: gatewayAudios, firstFrame: gatewayFirstFrame, lastFrame: gatewayLastFrame, referenceOrder: request.referenceOrder || [] };
    if (typeof other.workflowId === "string") body.workflowId = other.workflowId;
    if (typeof other.workflow_id === "string") body.workflowId = other.workflow_id;
    if (typeof other.sampling_profile === "string") body.sampling_profile = other.sampling_profile;
    if (typeof other.acceleration === "string") body.acceleration = other.acceleration;
    if (typeof other.seed === "number") body.seed = other.seed;
    if (typeof other.ref_image_size === "string") body.other = { ref_image_size: other.ref_image_size };
    const submitted = await withTimeout(this, baseUrlOf(this) + "/v1/videos", { method: "POST", headers: headersOf(this, true), body: JSON.stringify(body) }, REQUEST_TIMEOUT_MS, (response) => response.text());
    const payload = responseJson(submitted.value);
    if (!submitted.response.ok) throw new Error(errorText(payload, "提交 ComfyUI2API 任务失败，HTTP " + submitted.response.status));
    const taskId = payload && typeof payload === "object" && typeof (payload as Record<string, unknown>).id === "string" ? String((payload as Record<string, unknown>).id) : "";
    if (!taskId) throw new Error("ComfyUI2API 没有返回任务编号");
    const deadline = Date.now() + TOTAL_TIMEOUT_MS;
    const waiting = waitForTask(this, taskId, deadline);
    try {
      await this.saveTaskData?.({ kind: PROVIDER_ID, taskId, model: request.model, deadline });
    } catch {
      // The gateway task is already accepted; continue waiting even if Toonflow
      // rejects persistence of the recovery checkpoint.
    }
    return waiting;
  },
  async resumeTask(this: Context, data: ProviderTaskData): Promise<MediaAsset[]> {
    if (!data || data.kind !== PROVIDER_ID || !MODEL_IDS.includes(data.model) || typeof data.taskId !== "string" || !data.taskId) throw new Error("ComfyUI2API 任务恢复数据无效");
    return waitForTask(this, data.taskId, typeof data.deadline === "number" && data.deadline > Date.now() ? data.deadline : Date.now() + TOTAL_TIMEOUT_MS);
  },
};

