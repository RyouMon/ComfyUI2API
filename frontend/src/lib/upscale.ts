import type { GenerationModel, ModelConfigJson } from './api'
import { isVideoUpscaleModel } from './generation-input.ts'

const strategies = [
  { value: 'fidelity', label: '2 步 · 不锐化', description: '保留线条、文字和原有画风', parameters: { steps: '2', sharp_curve: false } },
  { value: 'realistic', label: '3 步 · 增强锐度', description: '增强实拍画面的纹理和细节', parameters: { steps: '3', sharp_curve: true } },
]

export function upscaleStrategies(config?: ModelConfigJson) {
  const fields = config?.parameters_schema?.properties
  if (!fields?.sharp_curve || fields.sharp_curve.type !== 'boolean' || !Array.isArray(fields.steps?.enum)) return []
  const allowed = fields.steps.enum
  return strategies.every((item) => allowed.includes(item.parameters.steps)) ? strategies : []
}

export function currentStrategy(config?: ModelConfigJson, parameters?: Record<string, unknown>) {
  const fields = config?.parameters_schema?.properties
  const steps = parameters?.steps ?? fields?.steps?.default
  const sharp = parameters?.sharp_curve ?? fields?.sharp_curve?.default
  return upscaleStrategies(config).find((item) => item.parameters.steps === steps && item.parameters.sharp_curve === sharp)
}

export function canvasSize(workflows: GenerationModel['workflows']) {
  const active = workflows?.filter((item) => item.enabled !== false)
  return Boolean(active?.length && active.every((workflow) => {
    const bindings = workflow.input_bindings
    if (!bindings?.length) return false
    return !bindings.some(({ key }) => ['width', 'height', 'resolution', 'ratio'].includes(key))
  }))
}

export function upscaleSizeLabel(model: GenerationModel | undefined, resolution: string) {
  return canvasSize(model?.workflows) ? '按画布输出' : resolution
}

export function upscaleTargets(models: GenerationModel[]) {
  return models.filter((model) => model.enabled && isVideoUpscaleModel(model) && model.capabilities?.modes?.length).map((model) => {
    const caps = model.capabilities!
    const resolutions = caps.resolutions.filter((value) => value !== 'custom')
    return {
      id: model.id, name: model.name, resolutions, canvasSize: canvasSize(model.workflows),
      resolution: resolutions.includes(caps.defaults.resolution) ? caps.defaults.resolution : resolutions[0],
      strategies: upscaleStrategies(model.config_json),
      strategy: currentStrategy(model.config_json)?.value,
      maxDuration: model.config_json?.max_input_duration,
    }
  })
}

export function withDefaultStrategy(config: ModelConfigJson, value: string) {
  const strategy = upscaleStrategies(config).find((item) => item.value === value)
  if (!strategy) return config
  const schema = config.parameters_schema
  const fields = schema?.properties
  return {
    ...config,
    parameters_schema: { ...schema, properties: {
      ...fields,
      steps: { ...fields?.steps, default: strategy.parameters.steps },
      sharp_curve: { ...fields?.sharp_curve, default: strategy.parameters.sharp_curve },
    } },
  }
}

export function upscalePromptText(config: ModelConfigJson | undefined, resolution: string) {
  const prompt = config?.default_prompt?.trim()
  if (prompt) return prompt
  const output = resolution === 'custom' ? 'the requested' : resolution
  return `<Video 1> is the exact reference video. Faithfully upscale and refine <Video 1> to ${output} resolution while preserving original art style, characters, framing, motion, colors, and text.`
}
