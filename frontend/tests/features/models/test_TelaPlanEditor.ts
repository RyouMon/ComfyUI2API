import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_show_reference_override_when_using_tela_video', async () => {
  const { TelaPlanEditor } = await load('features/models/TelaPlanEditor.tsx')
  const { newModel } = await load('features/models/model-defaults.ts')
  const model = newModel([{ kind: 'tela', enabled: true, id: 'node' }])
  const markup = render(h(TelaPlanEditor, { plan: model.plans[0], image: false, modes: ['text', 'reference'] }))
  assert.match(markup, /默认权重/)
  assert.match(markup, /参考素材权重/)
  assert.match(markup, /视频负面提示词/)
  assert.doesNotMatch(markup, /首帧权重/)
})
