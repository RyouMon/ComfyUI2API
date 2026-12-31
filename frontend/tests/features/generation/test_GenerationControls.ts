import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'
import { regularVideo, upscaleModel } from '../../support/models.ts'

test('test_should_show_model_options_when_model_is_selected', async () => {
  const { GenerationControls } = await load('features/generation/GenerationControls.tsx')
  const { configDefaults } = await load('lib/generation-input.ts')
  const html = render(h(GenerationControls, { models: [regularVideo], config: configDefaults(regularVideo) }))
  assert.match(html, /MiniMax H3|选择模型|生成模型/)
  assert.doesNotMatch(html, /固定音频|生成音频/)
})

test('test_should_link_the_workflow_when_only_one_comfy_upscaler_is_available', async () => {
  const { GenerationControls } = await load('features/generation/GenerationControls.tsx')
  const { configDefaults } = await load('lib/generation-input.ts')
  const model = { ...upscaleModel, name: 'ComfyUI H3', context_ir_enabled: true }
  const view = (models: any[]) => render(h(GenerationControls, { models, config: { ...configDefaults(model), contextIR: true } }))
  const html = view([regularVideo, model])
  assert.match(html, /目标分辨率/)
  assert.match(html, /2 步 · 不锐化/)
  assert.match(html, /编辑超分工作流 ComfyUI H3/)
  assert.doesNotMatch(html, /超分方案|生成模型|Tela|IR 使用的 LLM|超分步数/)
  const multiple = view([model, { ...model, id: 'second', name: '动画增强' }])
  assert.match(multiple, /超分工作流/)
  assert.match(multiple, /ComfyUI H3/)
})

test('test_should_offer_native_upscaling_when_tela_video_model_is_configured', async () => {
  const { GenerationControls } = await load('features/generation/GenerationControls.tsx')
  const { configDefaults } = await load('lib/generation-input.ts')
  const { standaloneConfig } = await load('lib/tela-upscale.ts')
  const plan = { kind: 'tela', backend_id: 'local', upscaler: 'relayvsr:x2', default_upscale: 'upscaler' }
  const model = { ...regularVideo, plans: [plan] }
  const html = (config: any, selected = model) => render(h(GenerationControls, { models: [selected, upscaleModel], config }))
  assert.match(html(configDefaults(model)), /Tela 原生超分/)
  assert.doesNotMatch(html(configDefaults(model), { ...model, plans: [] }), /Tela 原生超分/)
  const standalone = html(standaloneConfig(model))
  assert.match(standalone, /RelayVSR x2/)
  assert.doesNotMatch(standalone, /目标分辨率|时长|处理方式|超分工作流|生成模式/)
})
