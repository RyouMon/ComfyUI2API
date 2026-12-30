import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_display_status_when_rendering_a_badge', async () => {
  const { Badge } = await load('components/ui/badge.tsx')
  const html = render(h(Badge, { variant: 'outline' }, 'Ready'))
  assert.match(html, />Ready</)
})
