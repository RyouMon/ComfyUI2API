import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_render_stage_artifacts_and_summary_hints_when_stage_has_data', async () => {
  const { StageArtifactBody, hasStageArtifact, stageSummaryHint } = await load('features/logs/RequestStageArtifacts.tsx')
  const ctx = {
    detail: {
      mode: 'context-ir',
      input: { prompt: '清晨薄雾中的山谷', ratio: '16:9' },
      media: [{ id: 'image-1', kind: 'image', index: 1, role: 'reference', name: 'valley.png', url: '/files/valley.png' }],
      comfyui: { workflow_id: 'h3_i2v', bindings: [{ key: 'prompt', node_id: '6', field: 'text', value: 'misty valley' }] },
    },
    task: {},
    ir: { provider_model: 'minimax-m2', prompt: 'misty valley at dawn' },
    report: null,
    cacheSummary: '',
    inputText: '清晨薄雾中的山谷',
    prompt: 'misty valley at dawn',
    fields: { ratio: '16:9' },
    outputs: [],
    hasIrStage: true,
    artifactUrl: (p: string) => p,
  }
  assert.equal(hasStageArtifact('input', ctx), true)
  assert.equal(stageSummaryHint('input', ctx), '1 份输入素材')
  assert.equal(stageSummaryHint('workflow', ctx), 'h3_i2v · 1 项绑定')
  const html = render(h(StageArtifactBody, { kind: 'input', ctx }))
  assert.match(html, /清晨薄雾中的山谷/)
  assert.match(html, /valley\.png/)
})
