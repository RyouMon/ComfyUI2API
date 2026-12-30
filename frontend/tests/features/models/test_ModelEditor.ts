import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_show_import_help_when_no_models_exist', async () => {
  const { ModelEditor } = await load('features/models/ModelEditor.tsx')
  const html = render(h(ModelEditor, { data: { videoModels: [] }, navigation: {} }))
  assert.match(html, /还没有模型/)
})
