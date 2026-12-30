import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_keep_busy_state_when_loading', async () => {
  const { Skeleton } = await load('components/ui/skeleton.tsx')
  const html = render(h(Skeleton, { 'aria-busy': true }))
  assert.match(html, /aria-busy="true"/)
})
