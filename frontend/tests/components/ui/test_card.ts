import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_render_description_when_supplied', async () => {
  const { Card, CardDescription } = await load('components/ui/card.tsx')
  const html = render(h(Card, {}, h(CardDescription, {}, 'Server settings')))
  assert.match(html, />Server settings</)
})
