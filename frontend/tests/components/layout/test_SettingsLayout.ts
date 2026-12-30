import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_offer_reset_when_filter_matches_nothing', async () => {
  const { EmptyList } = await load('components/layout/SettingsLayout.tsx')
  const html = render(h(EmptyList, { filtered: true, onReset: () => {} }, 'No entries'))
  assert.match(html, /清除|清空|重置/)
})
