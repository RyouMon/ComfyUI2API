import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_offer_creation_when_list_is_empty', async () => {
  const { ProviderPanel } = await load('features/providers/ProviderPanel.tsx')
  const html = render(h(ProviderPanel, { items: [], navigation: {} }))
  assert.match(html, /新增提供商/)
})
