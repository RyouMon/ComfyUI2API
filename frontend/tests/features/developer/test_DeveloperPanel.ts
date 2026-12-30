import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render, stub } from '../../support/view.ts'

test('test_should_use_current_origin_when_showing_endpoint', async (t) => {
  const { DeveloperPanel } = await load('features/developer/DeveloperPanel.tsx')
  stub(t, 'window', { location: { origin: 'https://gateway.test' } })
  const html = render(h(DeveloperPanel, {}))
  assert.ok(html.includes('https://gateway.test'))
})
