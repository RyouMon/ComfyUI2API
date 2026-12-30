import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'
import { ChatProvider } from '../../support/chat-provider.ts'

test('test_should_offer_preview_when_showing_image_output', async () => {
  const { ChatMedia } = await load('features/generation/ChatMedia.tsx')
  const media = h(ChatMedia, { source: { kind: 'image', url: '/files/image.png', name: 'image.png' } })
  const html = render(h(ChatProvider, {}, media))
  assert.match(html, /查看原图/)
})
