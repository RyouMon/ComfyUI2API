import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_separate_native_pixel_and_latent_options_when_using_h3', async () => {
  const { TelaUpscaleSettings } = await load('features/models/TelaUpscaleSettings.tsx')
  const plan = { upscaler: 'relayvsr:x2' }
  const view = (h3: boolean, cards?: any[]) => render(h(TelaUpscaleSettings, { plan, cards, h3, loaded: true }))
  const html = view(true, [{ id: 'relayvsr', capabilities: { video: true } }])
  assert.match(html, /Upscaler · 像素超分/)
  assert.match(html, /Latent Upscaler · 潜空间超分/)
  assert.match(html, /生成时默认超分/)
  assert.doesNotMatch(html, /工作流|原画保真|精细重绘/)
  assert.doesNotMatch(view(false, []), /aria-label="Latent Upscaler"/)
  assert.match(view(false), /当前网关尚未接入/)
})

test('test_should_show_a_dropdown_and_preserve_manual_values_when_editing_latent_upscalers', async () => {
  const { TelaUpscaleSettings } = await load('features/models/TelaUpscaleSettings.tsx')
  const view = (spec?: string) => render(h(TelaUpscaleSettings, {
    plan: { sampling_profiles: { main: { steps: 25 } }, latent_upscaler: spec }, cards: [], h3: true, loaded: true,
  }))
  for (const spec of [undefined, 'minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors:23+2:x2']) {
    const html = view(spec)
    assert.match(html, /<button[^>]*aria-label="Latent Upscaler"/)
    assert.doesNotMatch(html, /<input|填入 H3 x2 示例/)
  }
  const custom = view('local.safetensors:20+5:size=1920x1088')
  assert.match(custom, /<input[^>]*aria-label="自定义 Latent Upscaler"/)
  assert.match(custom, /value="local.safetensors:20\+5:size=1920x1088"/)
})
