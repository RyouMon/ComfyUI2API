import assert from 'node:assert/strict'
import { test } from 'node:test'
import { h, load, render } from '../../support/view.ts'
import { upscaleModel } from '../../support/models.ts'

test('test_should_show_supported_defaults_when_setting_up_an_upscale_scheme', async () => {
  const { UpscaleDefaults } = await load('features/models/UpscaleSettings.tsx')
  const html = render(h(UpscaleDefaults, { config: upscaleModel.config_json }))
  assert.match(html, /默认输出分辨率/)
  assert.match(html, /默认处理方式/)
  assert.match(html, /保留线条、文字和原有画风/)
  assert.doesNotMatch(render(h(UpscaleDefaults, { config: {} })), /默认处理方式/)
})

test('test_should_hide_chunk_fields_when_automatic_splitting_is_off', async () => {
  const { UpscaleProcessing } = await load('features/models/UpscaleSettings.tsx')
  const html = (auto_chunk: boolean) => render(h(UpscaleProcessing, { config: { ...upscaleModel.config_json, auto_chunk } }))
  assert.doesNotMatch(html(false), /每段时长|重叠时长/)
  assert.match(html(false), /输入时长上限/)
  assert.match(html(true), /每段时长.*重叠时长.*音轨与提示词/)
})
