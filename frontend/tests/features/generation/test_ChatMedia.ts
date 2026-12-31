import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'
import { ChatProvider } from '../../support/chat-provider.ts'

test('test_should_offer_preview_when_showing_image_output', async () => {
  const { ChatMedia } = await load('features/generation/ChatMedia.tsx')
  const media = h(ChatMedia, { source: { kind: 'image', url: '/files/image.png', name: 'image.png' } })
  const html = render(h(ChatProvider, {}, media))
  assert.match(html, /查看原图/)
  assert.match(html, /decoding="async"/)
  assert.match(html, /loading="lazy"/)
})

test('test_should_reserve_original_proportions_when_a_result_has_not_loaded', async () => {
  const { ChatMedia } = await load('features/generation/ChatMedia.tsx')
  const source = { kind: 'image', url: '/v1/tasks/test/outputs/output-1', name: 'image.png', width: 3840, height: 2160 }
  const html = render(h(ChatProvider, {}, h(ChatMedia, { source })))
  assert.match(html, /width="3840" height="2160"/)
  assert.doesNotMatch(html, /src="\/v1\/tasks\/test\/outputs\/output-1"/)
})
