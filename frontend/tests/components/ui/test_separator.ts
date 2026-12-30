import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_preserve_orientation_when_vertical', async () => {
  const { Separator } = await load('components/ui/separator.tsx')
  const html = render(h(Separator, { orientation: 'vertical', decorative: false }))
  assert.match(html, /aria-orientation="vertical"/)
})
