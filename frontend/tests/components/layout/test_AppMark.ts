import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_name_icon_when_used_as_image', async () => {
  const { AppMark } = await load('components/layout/AppMark.tsx')
  const html = render(h(AppMark))
  assert.match(html, /role="img" aria-label="ComfyUI2API/)
})
