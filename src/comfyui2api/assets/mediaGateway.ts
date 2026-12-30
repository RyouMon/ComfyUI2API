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

type ImageRequest = {
  model: string; prompt: string; mode?: string; images?: MediaInput[];
  mask?: MediaInput; n?: number; ratio?: string; size?: string;
  quality?: string; outputFormat?: string; other?: Record<string, unknown>;
};

type ProviderTaskData = {
  kind: string;
  taskId: string;
  model: string;
  deadline: number;
};

type Context = {
  config: { apiUrl?: unknown; apiKey?: unknown; gatewayToken?: unknown };
  signal?: AbortSignal;
  saveTaskData?: (data: ProviderTaskData) => Promise<void>;
  tool: { fetch: (input: string, init?: Record<string, unknown>) => Promise<Response> };
};

type GatewayMedia = { type: "base64"; data: string; mimeType: string; name: string };
type GatewayTask = { id?: unknown; status?: unknown; error?: unknown; cancellation?: unknown; outputs?: {id:string;type:"image"|"video"|"audio";filename:string}[] };

const PROVIDER_ID = "mediaGateway";
const MODEL_IDS = ["minimaxh3", "minimaxh3-context-ir", "minimaxh3-local-context-ir"];
const IMAGE_MODEL_IDS = ["minimax-h3-image", "qwen-image-2.1", "moss-image", "anima"];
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
  const token = context.config.gatewayToken || context.config.apiKey;
  const apiKey = typeof token === "string" ? token.trim() : "";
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
    const detail = record.error || record.detail;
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
    await context.tool.fetch(baseUrl + "/v1/tasks/" + encodeURIComponent(taskId) + "/cancel", { method: "POST", headers: headersOf(context, true), body: "{}" });
  } catch { /* A failed explicit cancellation never implies remote confirmation. */ }
}

async function pollTask(context: Context, taskId: string): Promise<GatewayTask> {
  const fetched = await withTimeout(context, baseUrlOf(context) + "/v1/tasks/" + encodeURIComponent(taskId), {method:"GET",headers:headersOf(context)}, REQUEST_TIMEOUT_MS, response=>response.text());
  if(!fetched.response.ok) throw Object.assign(new Error(errorText(responseJson(fetched.value),"读取任务失败")),{code:fetched.response.status===404?"MEDIA_TASK_NOT_FOUND":"MEDIA_TASK_HTTP"});
  return taskFromPayload(responseJson(fetched.value));
}
async function downloadTaskOutputs(context: Context, taskId: string, task: GatewayTask): Promise<MediaAsset[]> {
  const outputs = task.outputs || [];
  if (!outputs.length) throw new Error("任务已完成但没有返回产物");
  const assets: MediaAsset[] = [];
  for (const output of outputs) {
    const fetched = await withTimeout(context, baseUrlOf(context) + "/v1/tasks/" + encodeURIComponent(taskId) + "/outputs/" + encodeURIComponent(output.id), {method:"GET",headers:headersOf(context)}, REQUEST_TIMEOUT_MS,response=>response.arrayBuffer());
    if (!fetched.response.ok) throw new Error("下载生成结果失败，HTTP " + fetched.response.status);
    assets.push({mediaType:output.type,type:"binary",data:new Uint8Array(fetched.value),mimeType:fetched.response.headers.get("content-type") || (output.type==="image"?"image/png":"video/mp4"),name:output.filename});
  }
  return assets;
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
        const task = await pollTask(context, taskId);
        if (task.status === "completed") return await downloadTaskOutputs(context, taskId, task);
        if (task.status === "failed") throw taskFailure(task);
        if (task.status === "cancelled") throw taskCancelled(task);
        await new Promise<void>(resolve => setTimeout(resolve, 2000));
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
  version: "3.4.0",
  readme: "调用 ComfyUI2API 的统一异步图片/视频接口。支持四种图片模型和三种 H3 视频配置、模型指南、首尾帧与全能参考。Gateway Token 可选，无鉴权部署留空即可。停止只针对对应任务。",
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
      field: "gatewayToken",
      title: "Gateway Token（可选）",
      value: "",
      props: { type: "password", showPassword: true, autocomplete: "off" },
    },
  ],
  models: [
    {"id":"minimax-h3-image","label":"MiniMax H3 Image","type":"image","mode":["text","singleImage","multiReference"],"imageSizes":["4MP","8MP","16MP"],"imageRatios":["1:1","16:9","9:16","4:3","3:4"]},
    {"id":"qwen-image-2.1","label":"Qwen Image 2.1","type":"image","mode":["text","singleImage","multiReference"],"imageSizes":["0.25MP","1MP","2MP","4MP"],"imageRatios":["1:1","16:9","9:16","4:3","3:4"]},
    {"id":"moss-image","label":"MOSS Image","type":"image","mode":["text"],"imageSizes":["0.25MP","1MP","2MP"],"imageRatios":["1:1","16:9","9:16","4:3","3:4"]},
    {"id":"anima","label":"Anima","type":"image","mode":["text"],"imageSizes":["0.25MP","1MP","2.25MP"],"imageRatios":["1:1","16:9","9:16","4:3","3:4"]},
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
  async generateImage(this: Context, request: ImageRequest): Promise<MediaAsset[]> {
    checkAborted(this);
    if (!IMAGE_MODEL_IDS.includes(request.model)) throw new Error("不支持的图片模型");
    if (request.mask || request.quality) throw new Error("当前工作流不提供蒙版或画质档位选项");
    const prompt = typeof request.prompt === "string" ? request.prompt.trim() : "";
    if (!prompt) throw new Error("请填写图片提示词");
    const refs = request.images || [];
    const maximum = request.model === "minimax-h3-image" ? 16 : request.model === "qwen-image-2.1" ? 10 : 0;
    if (refs.length > maximum) throw new Error("当前模型最多支持 " + maximum + " 张参考图");
    if (request.mode === "text" && refs.length) throw new Error("文生图模式不能携带参考图");
    if ((request.mode === "singleImage" || request.mode === "multiReference") && !refs.length) throw new Error("请选择参考图");
    if (request.mode === "singleImage" && refs.length !== 1) throw new Error("单图模式需要一张参考图");
    const images = [];
    for (let index=0; index<refs.length; index+=1) {
      const media = await mediaToGateway(this, refs[index], "image", index+1);
      images.push({url:"data:"+media.mimeType+";base64,"+media.data,name:media.name});
    }
    const body:Record<string,unknown> = {model:request.model,prompt,images,n:request.n??1,ratio:request.ratio||"1:1",resolution:request.size||(request.model==="minimax-h3-image"?"4MP":"0.25MP"),output_format:request.outputFormat||"png",metadata:{client_id:"toonflow"}};
    if (request.size && /^\d+x\d+$/.test(request.size)) {const [width,height]=request.size.split("x").map(Number);delete body.resolution;delete body.ratio;body.width=width;body.height=height;}
    const other=request.other||{};
    if (typeof other.seed==="number") body.seed=other.seed;
    if (typeof other.negative_prompt==="string") body.negative_prompt=other.negative_prompt;
    if (typeof other.workflow_id==="string") body.workflow_id=other.workflow_id;
    const key="toonflow-image-"+Date.now().toString(36)+"-"+Math.random().toString(36).slice(2);
    const submitted=await withTimeout(this,baseUrlOf(this)+"/v1/images/generations",{method:"POST",headers:{...headersOf(this,true),"Idempotency-Key":key},body:JSON.stringify(body)},REQUEST_TIMEOUT_MS,response=>response.text());
    const payload=responseJson(submitted.value) as GatewayTask;
    if(!submitted.response.ok)throw new Error(errorText(payload,"提交图片任务失败"));
    if(typeof payload.id!=="string"||!payload.id)throw new Error("网关没有返回任务编号");
    const deadline=Date.now()+TOTAL_TIMEOUT_MS;
    await this.saveTaskData?.({kind:PROVIDER_ID,taskId:payload.id,model:request.model,deadline});
    return waitForTask(this,payload.id,deadline);
  },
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
    const ref = (value: GatewayMedia) => ({url:"data:"+value.mimeType+";base64,"+value.data,name:value.name});
    const content: Record<string,unknown>[] = [{type:"text",text:prompt}];
    if(gatewayFirstFrame)content.push({type:"image_url",image_url:ref(gatewayFirstFrame),role:"first_frame"});
    if(gatewayLastFrame)content.push({type:"image_url",image_url:ref(gatewayLastFrame),role:"last_frame"});
    const groups = {image:gatewayImages,video:gatewayVideos,audio:gatewayAudios};
    const used = new Set<string>();
    const add = (kind: "image"|"video"|"audio", index: number) => {const item=groups[kind][index-1], key=kind+":"+index;if(item&&!used.has(key)){used.add(key);content.push({type:kind+"_url",[kind+"_url"]:ref(item),role:mode==="singleImage"&&kind==="image"?"first_frame":"reference_"+kind});}};
    for(const entry of request.referenceOrder||[]){if(entry&&typeof entry==="object"){const r=entry as Record<string,unknown>;if(["image","video","audio"].includes(String(r.type)))add(r.type as "image"|"video"|"audio",Number(r.index));}}
    for(const kind of ["image","video","audio"] as const)groups[kind].forEach((_,i)=>add(kind,i+1));
    const body:Record<string,unknown>={model:request.model,content,duration,ratio,resolution,metadata:{client_id:"toonflow"}};
    if(typeof other.workflowId==="string")body.workflow_id=other.workflowId;
    if(typeof other.workflow_id==="string")body.workflow_id=other.workflow_id;
    if(typeof other.sampling_profile==="string")body.sampling_profile=other.sampling_profile;
    else if(typeof other.acceleration==="string")body.sampling_profile=other.acceleration;
    if(typeof other.seed==="number")body.seed=other.seed;
    if(typeof other.ref_image_size==="string")body.ref_image_size=other.ref_image_size;
    if(resolution==="custom"){delete body.ratio;body.width=other.width;body.height=other.height;}
    const key="toonflow-"+Date.now().toString(36)+"-"+Math.random().toString(36).slice(2);
    const submitted = await withTimeout(this, baseUrlOf(this) + "/v1/videos/generations", {method:"POST",headers:{...headersOf(this,true),"Idempotency-Key":key},body:JSON.stringify(body)},REQUEST_TIMEOUT_MS,response=>response.text());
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
    if (!data || data.kind !== PROVIDER_ID || !MODEL_IDS.includes(data.model) && !IMAGE_MODEL_IDS.includes(data.model) || typeof data.taskId !== "string" || !data.taskId) throw new Error("ComfyUI2API 任务恢复数据无效");
    return waitForTask(this, data.taskId, typeof data.deadline === "number" && data.deadline > Date.now() ? data.deadline : Date.now() + TOTAL_TIMEOUT_MS);
  },
};

