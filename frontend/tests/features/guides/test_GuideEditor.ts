import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_offer_creation_when_list_is_empty', async () => {
  const { GuideEditor } = await load('features/guides/GuideEditor.tsx')
  const html = render(h(GuideEditor, { items: [], navigation: {} }))
  assert.match(html, /新增模型指南/)
})
