import { isStandalone } from './tela-upscale.ts'
import type { Capabilities, GenerationModel, Mode } from './api'
import type { ChatConfig } from './chat-store'

export type MediaKind = 'image' | 'video' | 'audio'
export type MediaReference = { kind: MediaKind; name: string; size?: number }
const kinds: MediaKind[] = ['image', 'video', 'audio']
const labels = { image: '图片', video: '视频', audio: '音频' }
export const mediaLimit = (mode: Mode, kind: MediaKind) => mode[`${kind}s` as 'images' | 'videos' | 'audios'] ?? 0

export function isVideoUpscaleModel(model?: GenerationModel): boolean {
  return Boolean(model && model.config_json?.media_type !== 'image' && model.config_json?.role === 'video_upscale')
}

export function findVideoUpscaleModel(models: GenerationModel[]): GenerationModel | undefined {
  return models.find((model) => model.enabled && isVideoUpscaleModel(model) && Boolean(model.capabilities?.modes?.length))
}

export function modelMediaAccept(model?: GenerationModel) {
  return kinds
    .filter((kind) => model?.capabilities?.modes.some((mode) => mediaLimit(mode, kind) > 0))
    .map((kind) => `${kind}/*`)
    .join(',')
}

export function defaultGenerationRatio(caps?: Pick<Capabilities, 'ratios' | 'defaults'>): string {
  if (!caps) return 'auto'
  if (caps.ratios.includes('auto')) return 'auto'
  return caps.defaults.ratio || caps.ratios[0] || ''
}

export function configDefaults(model?: GenerationModel): ChatConfig {
  const caps = model?.capabilities
  return {
    modelId: model?.id || '',
    irProviderId: model?.ir_llms?.[0]?.id,
    contextIR: model?.config_json?.default_context_ir !== undefined ? Boolean(model.config_json.default_context_ir) : true,
    modeId: caps?.defaults.mode || caps?.modes[0]?.id || '',
    ratio: defaultGenerationRatio(caps),
    resolution: caps?.defaults.resolution || caps?.resolutions[0] || '',
    duration: caps?.defaults.duration || caps?.duration.min || 1,
    width: 864,
    height: 480,
  }
}

function isMediaMode(mode?: Mode): boolean {
  return Boolean(mode && (mode.first_frame || mode.last_frame || mode.requires_visual || mode.id === 'reference'))
}

// Keep compatible choices, but commit the model and its dependent fields together.
export function reconcileGenerationConfig(config: ChatConfig, model?: GenerationModel, previousModel?: GenerationModel): ChatConfig {
  const caps = model?.capabilities
  if (!model || !caps) return config
  if (isStandalone(config) && (!previousModel || previousModel.id === model.id) && config.modelId === model.id) return config
  const { switchedModel, providerId, mode } = compatibleSelection(previousModel, model, config, caps)
  const dimension = (value: number) => {
    const limits = caps.custom_dimensions
    if (!limits) return value
    return Math.min(
      Math.floor(limits.max / limits.step) * limits.step,
      Math.max(Math.ceil(limits.min / limits.step) * limits.step, Math.round(value / limits.step) * limits.step),
    )
  }
  const nextContextIR = contextForSelection(switchedModel, model, config)
  return {
    ...config,
    modelId: model.id,
    irProviderId: providerId,
    apiModelId: switchedModel || providerId !== config.irProviderId ? undefined : config.apiModelId,
    contextIR: nextContextIR,
    modeId: mode?.id || '',
    ratio: caps.ratios.includes(config.ratio) ? config.ratio : defaultGenerationRatio(caps),
    resolution: caps.resolutions.includes(config.resolution) ? config.resolution : caps.defaults.resolution || caps.resolutions[0],
    duration: compatibleDuration(config, caps),
    width: dimension(config.width),
    height: dimension(config.height),
    n: compatibleCount(config, caps),
    outputFormat: compatibleFormat(caps, config),
    ...(switchedModel ? { parameters: undefined, promptOverride: undefined, extraMetadata: undefined } : {}),
  }
}

function compatibleFormat(caps: Capabilities, config: ChatConfig): string | undefined {
  return caps.output_formats?.includes(config.outputFormat || '') ? config.outputFormat : caps.output_formats?.[0] || 'png'
}

function compatibleCount(config: ChatConfig, caps: Capabilities): number | undefined {
  return config.n && Number.isInteger(config.n) && config.n >= (caps.n?.min || 1) && config.n <= (caps.n?.max || 1) ? config.n : caps.n?.default || 1
}

function compatibleDuration(config: ChatConfig, caps: Capabilities): number {
  return config.duration >= caps.duration.min &&
    config.duration <= caps.duration.max &&
    (config.duration - caps.duration.min) % caps.duration.step === 0
    ? config.duration
    : caps.defaults.duration || caps.duration.min
}

function contextForSelection(switchedModel: boolean, model: GenerationModel, config: ChatConfig) {
  return switchedModel
    ? model.config_json?.default_context_ir !== undefined
      ? Boolean(model.config_json.default_context_ir)
      : true
    : config.contextIR
}

function compatibleSelection(previousModel: GenerationModel | undefined, model: GenerationModel, config: ChatConfig, caps: Capabilities) {
  const switchedModel = Boolean(previousModel && previousModel.id !== model.id) || (Boolean(config.modelId) && config.modelId !== model.id)
  const previousMode = previousModel?.capabilities?.modes.find((mode) => mode.id === config.modeId)
  const mode =
    caps.modes.find((mode) => mode.id === config.modeId) ||
    (isMediaMode(previousMode) ? caps.modes.find((mode) => mode.id === 'reference') : undefined) ||
    caps.modes.find((mode) => mode.id === caps.defaults.mode) ||
    caps.modes[0]
  const providerId = model.ir_llms?.find((provider) => provider.id === config.irProviderId)?.id || model.ir_llms?.[0]?.id
  return { switchedModel, providerId, mode }
}

function checkReferenceMedia(mode: Mode, media: MediaReference[]): string | undefined {
  if (mode.requires_visual && !media.some((item) => item.kind === 'image' || item.kind === 'video')) {
    if (mode.videos > 0 && mode.images === 0) return '请添加需要超分的视频。'
    return mode.videos > 0 ? '请添加至少一张参考图片或一个参考视频。' : '请添加至少一张参考图片，或切换到文本生成。'
  }
  if (!mode.requires_visual && mode.id === 'reference' && !media.length) {
    return '请添加至少一个参考素材（图片、视频或音频），或切换到文本生成。'
  }
}

function unsupportedMedia(model: GenerationModel, mode: Mode, kind: MediaKind, items: MediaReference[]) {
  const names =
    items
      .slice(0, 2)
      .map((item) => `“${item.name}”`)
      .join('、') + (items.length > 2 ? '等' : '')
  if (isVideoUpscaleModel(model)) return `视频超分不支持${labels[kind]}素材。请移除${names}，然后添加一个视频。`
  return `${model.name} 的“${mode.label}”不支持${labels[kind]}素材。请移除${names}，或切换支持${labels[kind]}参考的模式 / 模型。`
}

export function validateGenerationMedia(
  model: GenerationModel | undefined,
  modeId: string,
  media: MediaReference[],
  maxBytes = Infinity,
): string | undefined {
  const mode = model?.capabilities?.modes.find((mode) => mode.id === modeId)
  if (!model?.enabled || !mode) return '请先选择可用的生成模型和生成模式。'
  if (media.reduce((total, item) => total + (item.size || 0), 0) > maxBytes) return `素材总大小超过限制（${Math.round(maxBytes / 1024 / 1024)} MB）。`
  for (const kind of kinds) {
    const items = media.filter((item) => item.kind === kind)
    const allowed = mediaLimit(mode, kind)
    if (!allowed && items.length) {
      return unsupportedMedia(model, mode, kind, items)
    }
    if (items.length > allowed) return `“${mode.label}”最多支持 ${allowed} 个${labels[kind]}，当前已添加 ${items.length} 个，请移除多余素材。`
  }
  const imageCount = media.filter((item) => item.kind === 'image').length
  const required = Number(Boolean(mode.first_frame)) + Number(Boolean(mode.last_frame))
  if (imageCount < required) return `“${mode.label}”需要 ${required} 张图片，当前已添加 ${imageCount} 张。`
  return checkReferenceMedia(mode, media)
}

export function compatibleMediaMode(model: GenerationModel | undefined, modeId: string, media: MediaReference[]) {
  return model?.capabilities?.modes.find((mode) => mode.id !== modeId && !validateGenerationMedia(model, mode.id, media))
}
