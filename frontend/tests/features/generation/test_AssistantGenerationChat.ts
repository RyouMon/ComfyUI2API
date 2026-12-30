import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'
import { regularVideo } from '../../support/models.ts'

test('test_should_offer_settings_when_all_models_are_disabled', async () => {
  const { AssistantGenerationChat } = await load('features/generation/AssistantGenerationChat.tsx')
  const html = render(h(AssistantGenerationChat, { models: [{ ...regularVideo, enabled: false }], maxMediaBytes: 1024 }))
  assert.match(html, /还没有可用的生成模型/)
  assert.match(html, /打开设置/)
})
