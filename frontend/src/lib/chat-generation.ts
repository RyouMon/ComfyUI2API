import { inputModel, isStandalone, nativeSelection, standaloneConfig, telaVideoPlan } from './tela-upscale.ts'
import { canvasSize, currentStrategy, upscalePromptText, upscaleSizeLabel } from './upscale.ts'
import type { CompleteAttachment } from '@assistant-ui/react'
import type { ChatConfig, ChatMessage } from './chat-store'
import { type Capabilities, type Mode, type GenerationModel } from './api.ts'
import { defaultGenerationRatio, isVideoUpscaleModel, validateGenerationMedia } from './generation-input.ts'
import { createId } from './ids.ts'

export function apiModelId(config: ChatConfig, model: GenerationModel): string {
  if (config.apiModelId) return config.apiModelId
  if (config.contextIR === false) return model.id
  if (!model.context_ir_enabled) return model.id
  const option = model.ir_llms?.find((p) => p.id === config.irProviderId) || (!config.irProviderId ? model.ir_llms?.[0] : undefined)
  if (!option && model.ir_llms) throw new Error('所选 IR LLM 已不可用，请重新选择。')
  return option?.api_model_id || model.id
}

export type MediaKind = 'image' | 'video' | 'audio'
export type GatewayAsset =
  | { type: 'base64'; data: string; mimeType: string; name: string }
  | { type: 'url'; url: string; mimeType: string; name: string }
type InputAsset = { kind: MediaKind; name: string; payload: GatewayAsset }
export const promptText = (message: ChatMessage) =>
  message.content
    .filter((part) => part.type === 'text')
    .map((part) => part.text)
    .join('\n')
    .trim()
export function extractAssets(message: ChatMessage) {
  const assets: Array<InputAsset> = []
  const seen = new Set<string>()
  const addPart = (part: any, fallbackName?: string, fallbackMime?: string) => {
    const value = part.type === 'image' ? part.image : part.type === 'file' ? part.data : undefined
    if (typeof value !== 'string') return
    const { match, mimeType } = attachmentMime(value, part, fallbackMime)
    const kind = mimeType.split('/')[0] as MediaKind
    if (!['image', 'video', 'audio'].includes(kind)) return
    const name = part.filename || fallbackName || `${kind}-reference`
    const isUrl = !match && (/^https?:\/\//i.test(value) || value.startsWith('/'))
    if (!match && !isUrl) throw new Error('参考素材尚未完整读取，请重新添加后生成。')
    const key = `${kind}:${name}:${value}`
    if (seen.has(key)) return
    seen.add(key)
    assets.push({ kind, name, payload: match ? { type: 'base64', mimeType, data: match[2], name } : { type: 'url', mimeType, url: value, name } })
  }
  message.content.forEach((part) => addPart(part))
  message.attachments?.forEach((attachment) => attachment.content.forEach((part) => addPart(part, attachment.name, attachment.contentType)))
  return assets
}
function attachmentMime(value: string, part: any, fallbackMime?: string) {
  const match = value.match(/^data:([^;,]+)(?:;[^,]*)?;base64,(.*)$/s)
  const mimeType = match?.[1] || part.mimeType || fallbackMime || (part.type === 'image' ? 'image/png' : 'application/octet-stream')
  return { match, mimeType }
}

export function generationBody(user: ChatMessage, current: ChatConfig, models: GenerationModel[], maxBytes: number) {
  const model = models.find((item) => item.id === current.modelId && item.enabled)
  if (model && isStandalone(current)) {
    const { assets } = resolveReferences(user, inputModel(model, current)!, current, maxBytes)
    if (assets.length !== 1 || assets[0].kind !== 'video') throw new Error('请添加一个待超分的视频。')
    return nativeBody(model, source(assets[0]), chatMetadata(user, current))
  }
  const caps = model?.capabilities
  const mode = caps?.modes.find((item) => item.id === current.modeId)
  if (!model || !caps || !mode) throw new Error('请先选择可用的生成模型和生成模式')
  const { assets, resolved } = resolveReferences(user, model, current, maxBytes)
  const filteredParams: Record<string, unknown> = generationParameters(model, current)
  const common = generationMetadata(user, current, model, filteredParams)
  if (model.config_json?.media_type === 'image')
    return {
      ...common,
      prompt: resolved || '根据参考素材生成图片。',
      images: assets.filter((asset) => asset.kind === 'image').map(source),
      n: current.n || 1,
      output_format: current.outputFormat || 'png',
      ...(caps.negative_prompt && current.negativePrompt ? { negative_prompt: current.negativePrompt } : {}),
    }
  const content: any[] = videoContent(model, current, resolved, assets, mode)
  return { ...common, content, duration: current.duration }
}

function videoContent(model: GenerationModel, current: ChatConfig, resolved: string, assets: InputAsset[], mode: Mode) {
  const defaultVideoPrompt = isVideoUpscaleModel(model)
    ? upscalePromptText(model.config_json, current.resolution)
    : model.config_json?.default_prompt?.trim() || '根据参考素材生成视频，保持主体、动作与镜头连贯。'
  const effectivePrompt = current.promptOverride?.trim() || resolved || defaultVideoPrompt
  const content: any[] = [{ type: 'text', text: effectivePrompt }]
  let imageIndex = 0
  for (const asset of assets) {
    const role =
      asset.kind === 'image'
        ? mode.first_frame && imageIndex++ === 0
          ? 'first_frame'
          : mode.last_frame
            ? 'last_frame'
            : 'reference_image'
        : 'reference_' + asset.kind
    content.push({ type: asset.kind + '_url', [asset.kind + '_url']: source(asset), role })
  }
  return content
}

function nativeBody(model: GenerationModel, video: { url: string; name: string }, metadata: Record<string, string>) {
  const config = standaloneConfig(model)
  return {
    model: model.id, context_ir: false, parameters: config.parameters, metadata: { ...metadata, action: 'tela_upscale' },
    // The gateway requires one text part. The native multipart request only carries video + upscaler.
    content: [{ type: 'text', text: 'Upscaler' }, { type: 'video_url', video_url: video, role: 'reference_video' }],
  }
}

function chatMetadata(user: ChatMessage, current: ChatConfig) {
  return {
    client_id: 'comfyui2api-chat',
    session_id: user.threadId,
    message_id: user.id,
    ...(current.extraMetadata || {}),
  }
}

function generationMetadata(user: ChatMessage, current: ChatConfig, model: GenerationModel, filteredParams: Record<string, unknown>) {
  const metadata = chatMetadata(user, current)
  const common = {
    model: apiModelId(current, model),
    context_ir: model.context_ir_enabled && current.contextIR !== false,
    ...(model.context_ir_enabled && current.contextIR !== false && current.refreshMediaUnderstanding ? { refresh_media_understanding: true } : {}),
    ...(current.resolution === 'custom'
      ? { resolution: 'custom', width: current.width, height: current.height }
      : { ratio: current.ratio, resolution: current.resolution }),
    ...(Object.keys(filteredParams).length ? { parameters: filteredParams } : {}),
    metadata,
  }
  return common
}

function generationParameters(model: GenerationModel, current: ChatConfig) {
  const plan = telaVideoPlan(model)
  if (plan) {
    const selected = nativeSelection(model, current)
    if (!selected) throw new Error('该 Tela 超分设置已不可用，请重新选择。')
    return plan.upscaler || plan.latent_upscaler ? { tela_upscale: selected.value } : {}
  }
  const allowedParamKeys = new Set(Object.keys(model.config_json?.parameters_schema?.properties || {}))
  const filteredParams: Record<string, unknown> = {}
  if (current.parameters && allowedParamKeys.size > 0) {
    for (const [key, value] of Object.entries(current.parameters)) {
      if (allowedParamKeys.has(key) && value !== undefined) filteredParams[key] = value
    }
  }
  return filteredParams
}

function resolveReferences(user: ChatMessage, model: GenerationModel, current: ChatConfig, maxBytes: number) {
  const prompt = promptText(user)
  const assets = extractAssets(user)
  const issue = validateGenerationMedia(
    model,
    current.modeId,
    assets.map((asset) => ({
      kind: asset.kind,
      name: asset.name,
      size: asset.payload.type === 'base64' ? Math.ceil((asset.payload.data.length * 3) / 4) : 0,
    })),
    maxBytes,
  )
  if (issue) throw new Error(issue)
  if (!prompt && !assets.length) throw new Error('请输入生成描述，或先添加参考素材')
  const counters = { image: 0, video: 0, audio: 0 }
  const referenceOrder = assets.map((asset) => ({ type: asset.kind, index: ++counters[asset.kind] }))
  let resolved = prompt
  assets.forEach((asset, index) => {
    const type = { image: 'Picture', video: 'Video', audio: 'Audio' }[asset.kind]
    resolved = resolved.replaceAll(`@${asset.name}`, `<${type} ${referenceOrder[index].index}>`)
  })
  return { assets, resolved }
}

type UpscaleOptions = {
  sourceVideoUrl: string
  sourceVideoName: string
  sourceTaskId?: string
  model: GenerationModel
  resolution?: string
  parameters?: Record<string, unknown>
  clientId?: string
  origin?: string
}
export function buildUpscaleSubmission(options: UpscaleOptions & { threadId: string }): {
  user: ChatMessage
  assistant: ChatMessage
  config: ChatConfig
} {
  const { threadId, sourceVideoUrl, sourceVideoName, sourceTaskId, model } = options
  const caps = model.capabilities
  if (!model.enabled || !caps?.modes?.length) throw new Error('当前没有可用的视频超分配置')
  const config = upscaleConfig(options, caps)
  const { resolution } = config
  const strategy = currentStrategy(model.config_json, options.parameters)
  const target = canvasSize(model.workflows) ? '超分 · 按画布输出' : '超分至 ' + resolution
  const title = isStandalone(config) ? 'Upscaler · ' + resolution : target + (strategy ? '（' + strategy.label + '）' : '')
  const now = new Date().toISOString()
  const userId = createId()
  const responseId = createId()
  const filename = sourceVideoName || `${sourceTaskId || 'video'}.mp4`
  const user: ChatMessage = {
    id: userId,
    threadId,
    role: 'user',
    createdAt: now,
    content: [{ type: 'text', text: title }],
    attachments: [
      {
        id: createId(),
        type: 'file',
        name: filename,
        contentType: 'video/mp4',
        status: { type: 'complete' },
        content: [{ type: 'file', data: sourceVideoUrl, mimeType: 'video/mp4', filename }],
      },
    ],
    metadata: { custom: {} },
  }
  const assistant: ChatMessage = {
    id: responseId,
    threadId,
    role: 'assistant',
    createdAt: now,
    content: [{ type: 'text', text: `正在提交 ${upscaleSizeLabel(model, resolution)} 超分任务…` }],
    status: { type: 'complete', reason: 'stop' },
    metadata: {
      custom: {
        status: 'creating',
        stage: 'creating',
        createdAt: now,
        userMessageId: userId,
        requestConfig: config,
        modelName: model.name,
      },
    },
  }
  return { user, assistant, config }
}

function upscaleConfig(options: UpscaleOptions, caps: Capabilities): ChatConfig {
  const { model, sourceTaskId } = options
  const source: Record<string, string> = sourceTaskId ? { source_task_id: sourceTaskId } : {}
  if (telaVideoPlan(model)) {
    return { ...standaloneConfig(model), extraMetadata: { action: 'tela_upscale', ...source } }
  }
  const { contextIR, mode, ratio, resolution } = upscaleSettings(caps, options, model)
  const config: ChatConfig = {
    modelId: model.id,
    irProviderId: model.ir_llms?.[0]?.id,
    contextIR,
    modeId: mode.id,
    ratio,
    resolution,
    duration: caps.defaults.duration || caps.duration.min || 5,
    width: 2560,
    height: 1440,
    ...(options.parameters ? { parameters: { ...options.parameters } } : {}),
    promptOverride: upscalePromptText(model.config_json, resolution),
    extraMetadata: {
      action: 'upscale_2k', ...source,
    },
  }
  config.apiModelId = apiModelId(config, model)
  return config
}

function upscaleSettings(caps: Capabilities, options: UpscaleOptions, model: GenerationModel) {
  const mode = caps.modes.find((item) => item.id === 'reference') || caps.modes[0]
  const { contextIR, ratio, resolution } = directUpscaleSettings(options, caps, model)
  return { contextIR, mode, ratio, resolution }
}

function directUpscaleSettings(options: UpscaleOptions, caps: Capabilities, model: GenerationModel) {
  const resolution =
    options.resolution && caps.resolutions.includes(options.resolution)
      ? options.resolution
      : caps.defaults.resolution || caps.resolutions[0] || '2K'
  const ratio = defaultGenerationRatio(caps) || 'auto'
  const contextIR = model.context_ir_enabled && Boolean(model.config_json?.default_context_ir)
  return { contextIR, ratio, resolution }
}

export function buildDirectUpscaleRequest(options: UpscaleOptions): { body: Record<string, unknown>; idempotencyKey: string; resolution: string } {
  const { sourceVideoUrl, sourceVideoName, sourceTaskId, model } = options
  const caps = model.capabilities
  if (!model.enabled || !caps?.modes?.length) throw new Error('当前没有可用的视频超分配置')
  const { resolution, ratio, contextIR } = directUpscaleSettings(options, caps, model)
  const resolvedUrl = resolveSourceUrl(sourceVideoUrl, options)
  const filteredParams: Record<string, unknown> = upscaleParameters(model, options)
  const prompt = upscalePromptText(model.config_json, resolution)
  const metadata = upscaleMetadata(options)
  if (telaVideoPlan(model)) {
    const video = { url: resolvedUrl, name: sourceVideoName || (sourceTaskId || 'video') + '.mp4' }
    return { body: nativeBody(model, video, metadata), idempotencyKey: 'upscale_' + createId(), resolution: standaloneConfig(model).resolution }
  }
  const body: Record<string, unknown> = {
    model: model.id,
    context_ir: contextIR,
    ratio,
    resolution,
    duration: caps.defaults.duration || caps.duration.min || 5,
    ...(Object.keys(filteredParams).length ? { parameters: filteredParams } : {}),
    metadata,
    content: [
      { type: 'text', text: prompt },
      { type: 'video_url', video_url: { url: resolvedUrl, name: sourceVideoName || `${sourceTaskId || 'video'}.mp4` }, role: 'reference_video' },
    ],
  }
  return { body, idempotencyKey: 'upscale_' + createId(), resolution: upscaleSizeLabel(model, resolution) }
}
function upscaleMetadata(options: UpscaleOptions) {
  const { sourceTaskId } = options
  const metadata: Record<string, string> = {
    client_id: options.clientId || 'comfyui2api-logs',
    action: 'upscale_2k',
    ...(sourceTaskId ? { source_task_id: sourceTaskId } : {}),
  }
  return metadata
}

function upscaleParameters(model: GenerationModel, options: UpscaleOptions) {
  const allowedParamKeys = new Set(Object.keys(model.config_json?.parameters_schema?.properties || {}))
  const filteredParams: Record<string, unknown> = {}
  if (options.parameters && allowedParamKeys.size > 0) {
    for (const [key, value] of Object.entries(options.parameters)) {
      if (allowedParamKeys.has(key) && value !== undefined) filteredParams[key] = value
    }
  }
  return filteredParams
}

function resolveSourceUrl(sourceVideoUrl: string, options: UpscaleOptions) {
  return /^https?:\/\//i.test(sourceVideoUrl)
    ? sourceVideoUrl
    : options.origin || (typeof window !== 'undefined' ? window.location.origin : '')
      ? new URL(sourceVideoUrl, options.origin || window.location.origin).toString()
      : sourceVideoUrl
}

export async function attachmentFile(attachment: CompleteAttachment) {
  const part = attachment.content.find((item: any) => item.type === 'image' || item.type === 'file') as any
  const url = part?.image || part?.data
  if (!url) throw new Error(`无法恢复素材：${attachment.name}`)
  const response = await fetch(url)
  if (!response.ok) throw new Error(`无法恢复素材：${attachment.name}（HTTP ${response.status}）`)
  const blob = await response.blob()
  return new File([blob], attachment.name, { type: attachment.contentType || blob.type })
}

function source(asset: InputAsset) {
  if (asset.payload.type === 'url') {
    const url =
      /^https?:\/\//i.test(asset.payload.url) || typeof window === 'undefined'
        ? asset.payload.url
        : new URL(asset.payload.url, window.location.origin).toString()
    return { url, name: asset.name }
  }
  return { url: 'data:' + asset.payload.mimeType + ';base64,' + asset.payload.data, name: asset.name }
}
