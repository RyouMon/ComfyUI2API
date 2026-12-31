import assert from 'node:assert/strict'
import { test } from 'node:test'
import { Root as Popover } from '@radix-ui/react-popover'
import { load, h, render } from '../../support/view.ts'
import { upscaleModel } from '../../support/models.ts'
import { upscaleTargets } from '../../../src/lib/upscale.ts'

test('test_should_explain_the_output_when_confirming_upscaling', async () => {
  const { UpscaleOptions } = await load('components/layout/UpscaleAction.tsx')
  const target = upscaleTargets([upscaleModel])[0]
  const html = render(h(UpscaleOptions, { target, busy: false }))
  assert.match(html, /开始超分至 2K/)
  assert.match(html, /2 步 · 不锐化/)
  assert.match(html, /3 步 · 增强锐度/)
  assert.match(html, /原视频保留/)
  assert.match(html, /最长 6 秒/)
  const minimal = render(h(UpscaleOptions, { target: { ...target, strategies: [] }, busy: true }))
  assert.doesNotMatch(minimal, /2 步 · 不锐化|处理方式/)
  assert.match(minimal, /正在提交/)
})

test('test_should_use_the_source_tela_model_when_upscaling_a_result', async () => {
  const { TelaAction } = await load('components/layout/UpscaleAction.tsx')
  const model = { id: 't1', name: 'H3', href: '#models/edit/t1?tab=workflows', scale: 'x2' }
  const missing = render(h(Popover, {}, h(TelaAction, { model, source: 'test.mp4', busy: false })))
  assert.match(missing, /打开 Tela 模型设置/)
  assert.doesNotMatch(missing, /开始超分|ComfyUI/)
  const ready = render(h(TelaAction, { model: { ...model, upscaler: 'RelayVSR x2' }, source: 'test.mp4', busy: false }))
  assert.match(ready, /RelayVSR x2/)
  assert.match(ready, /开始超分 · x2/)
  assert.doesNotMatch(ready, /超分工作流|目标分辨率/)
})

test('test_should_follow_canvas_size_when_the_workflow_has_no_size_inputs', async () => {
  const { UpscaleOptions } = await load('components/layout/UpscaleAction.tsx')
  const workflow = { id: 'v', name: 'Fixed', enabled: true, input_bindings: [{ key: 'video_1' }] }
  const model = { ...upscaleModel, workflows: [workflow] }
  const target = upscaleTargets([model])[0]
  const html = render(h(UpscaleOptions, { target, busy: false }))
  assert.match(html, /由 ComfyUI 画布/)
  assert.doesNotMatch(html, /目标分辨率|开始超分至/)
  workflow.input_bindings.push({ key: 'resolution' })
  assert.equal(upscaleTargets([model])[0].canvasSize, false)
})
