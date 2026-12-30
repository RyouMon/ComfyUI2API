import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'
import { regularVideo } from '../../support/models.ts'

test('test_should_show_model_options_when_model_is_selected', async () => {
  const { GenerationControls } = await load('features/generation/GenerationControls.tsx')
  const { configDefaults } = await load('lib/generation-input.ts')
  const html = render(h(GenerationControls, { models: [regularVideo], config: configDefaults(regularVideo) }))
  assert.match(html, /MiniMax H3|选择模型|生成模型/)
})
