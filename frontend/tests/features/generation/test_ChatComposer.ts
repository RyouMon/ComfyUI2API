import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'
import { regularVideo } from '../../support/models.ts'
import { ChatProvider } from '../../support/chat-provider.ts'

test('test_should_disable_generation_when_prompt_is_empty', async () => {
  const { ChatComposer } = await load('features/generation/ChatComposer.tsx')
  const { configDefaults } = await load('lib/generation-input.ts')
  const composer = h(ChatComposer, {
    models: [regularVideo],
    config: configDefaults(regularVideo),
    inputRef: { current: null },
    maxMediaBytes: 1024,
  })
  const html = render(h(ChatProvider, {}, composer))
  assert.match(html, /aria-label="生成"[^>]*disabled|disabled[^>]*aria-label="生成"/)
})
