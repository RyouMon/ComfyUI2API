import type { GenerationModel } from './api'
import type { ChatConfig } from './chat-store'
import type { TelaPlan } from './model-editor-config'

export type TelaChoice = NonNullable<TelaPlan['default_upscale']>
export type NativeCard = { id: string; family?: string; capabilities: { image?: boolean; video?: boolean } }

export function telaVideoPlan(model?: GenerationModel) {
  if (model?.config_json?.media_type === 'image') return undefined
  const plan = model?.plans?.[0]
  return plan?.kind === 'tela' ? plan : undefined
}

export function sourceModel(models: GenerationModel[], id?: string) {
  if (!id) return undefined
  return models.find((item) => item.id === id || item.ir_llms?.some((provider) => provider.api_model_id === id))
}

export function upscalerScale(spec: string) {
  return /:x4$|(?:^|[_-])x4(?:[_.-]|$)/i.test(spec) ? 'x4' : 'x2'
}

export function nativeUpscalerName(spec: string) {
  const name = spec.split(':')[0]
  const scale = upscalerScale(spec)
  if (/^relayvsr([_.-]|$)/i.test(name)) return 'RelayVSR ' + scale
  if (/^seedvr2([_.-]|$)/i.test(name)) return 'SeedVR2 ' + (/7b/i.test(name) ? '7B' : '3B') + (/sharp/i.test(name) ? ' Sharp' : '') + ' ' + scale
  return name + ' · ' + scale
}

const h3LatentWeight = 'minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors'

// Tela's model catalog does not enumerate latent_upscale_models. These are H3 presets.
export function latentPresets(profiles: TelaPlan['sampling_profiles'] = {}) {
  const options = [{ value: h3LatentWeight + ':x2', label: 'MiniMax H3 x2' }]
  const steps = Object.values(profiles).map((profile) => profile.steps)
  const total = steps[0]
  if (total && total > 1 && steps.every((n) => n === total)) {
    const after = Math.min(2, total - 1)
    const before = total - after
    options.push({
      value: h3LatentWeight + ':' + before + '+' + after + ':x2',
      label: 'MiniMax H3 x2 · ' + before + ' + ' + after + ' 步',
    })
  }
  return options
}

export function nativeChoices(plan: Pick<TelaPlan, 'upscaler' | 'latent_upscaler'>) {
  const choices: { value: TelaChoice; label: string; description: string }[] = [
    { value: 'off', label: '关闭', description: '按生成分辨率输出' },
  ]
  if (plan.upscaler) choices.push({ value: 'upscaler', label: 'Upscaler', description: nativeUpscalerName(plan.upscaler) + ' · 生成后放大' })
  if (plan.latent_upscaler) choices.push({ value: 'latent-upscaler', label: 'Latent Upscaler', description: 'H3 采样过程中放大潜空间' })
  return choices
}

export function modelSettingsHash(modelId: string) {
  return '#models/edit/' + encodeURIComponent(modelId) + '?tab=workflows'
}

export function videoSourceId(detail: any): string | undefined {
  return detail?.normalized?.base_model_id || detail?.final_fields?.base_model_id ||
    detail?.input?.model || detail?.model_id || detail?.task?.model
}

export function nativeAction(model?: GenerationModel) {
  const plan = telaVideoPlan(model)
  if (!plan || !model) return undefined
  return {
    id: model.id, name: model.name, href: modelSettingsHash(model.id),
    upscaler: plan.upscaler ? nativeUpscalerName(plan.upscaler) : undefined,
    scale: plan.upscaler ? upscalerScale(plan.upscaler) : '',
  }
}

export function isStandalone(config?: Pick<ChatConfig, 'parameters'>) {
  return config?.parameters?.tela_upscale === 'standalone'
}

export function nativeGenerationLabel(config?: ChatConfig) {
  const mode = config?.parameters?.tela_upscale
  if (mode === 'upscaler') return 'Upscaler'
  if (mode === 'latent-upscaler') return 'Latent Upscaler'
}

export function isUpscaleTask(config?: ChatConfig) {
  return config?.extraMetadata?.action === 'upscale_2k' || isStandalone(config)
}

export function standaloneConfig(model: GenerationModel): ChatConfig {
  const spec = telaVideoPlan(model)?.upscaler
  if (!spec) throw new Error('此 Tela 视频模型未配置 Upscaler。')
  return {
    modelId: model.id, modeId: 'reference', resolution: upscalerScale(spec), duration: 1, ratio: 'auto',
    width: 0, height: 0, contextIR: false, parameters: { tela_upscale: 'standalone' },
  }
}

// A standalone Upscaler accepts exactly one video, independently of the generator's input modes.
export function inputModel(model: GenerationModel | undefined, config: ChatConfig): GenerationModel | undefined {
  if (!model?.capabilities || !isStandalone(config)) return model
  return {
    ...model, context_ir_enabled: false, config_json: { media_type: 'video', role: 'video_upscale' },
    capabilities: { ...model.capabilities, modes: [
      { id: 'reference', request_mode: 'reference', label: 'Upscaler', images: 0, audios: 0, videos: 1, requires_visual: true },
    ] },
  }
}

export function nativeSelection(model: GenerationModel, config: ChatConfig) {
  const plan = telaVideoPlan(model)
  if (!plan) return undefined
  const selected = config.parameters?.tela_upscale ?? plan.default_upscale ?? 'off'
  return nativeChoices(plan).find((item) => item.value === selected)
}
