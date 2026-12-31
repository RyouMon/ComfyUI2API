import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_show_import_help_when_no_models_exist', async () => {
  const { ModelEditor } = await load('features/models/ModelEditor.tsx')
  const html = render(h(ModelEditor, { data: { videoModels: [] }, navigation: {} }))
  assert.match(html, /还没有模型/)
})

test('test_should_keep_upscale_recipes_separate_when_browsing_generation_models', async () => {
  const { ModelEditor } = await load('features/models/ModelEditor.tsx')
  const { regularVideo, upscaleModel } = await import('../../support/models.ts')
  const props = { data: { videoModels: [regularVideo, upscaleModel], comfyuiInstances: [{ id: 'gpu', enabled: true }] }, navigation: {} }
  const normal = render(h(ModelEditor, props))
  assert.ok(!normal.includes(upscaleModel.id))
  assert.ok(normal.includes(regularVideo.id))
  const settings = render(h(ModelEditor, { ...props, upscale: true }))
  assert.ok(settings.includes(upscaleModel.id))
  assert.match(settings, /默认输出/)
  assert.doesNotMatch(settings, /新增模型/)
})

test('test_should_require_comfyui_when_creating_the_builtin_upscale_scheme', async () => {
  const { ModelEditor } = await load('features/models/ModelEditor.tsx')
  const view = (kind: string) => render(h(ModelEditor, {
    data: { videoModels: [], modelPresets: [{ label: '2K' }], comfyuiInstances: [{ kind, enabled: true }] },
    navigation: {}, upscale: true,
  }))
  assert.match(view('comfyui'), /使用内置模板/)
  assert.match(view('tela'), /管理生成后端/)
  assert.doesNotMatch(view('tela'), /使用内置模板/)
})
