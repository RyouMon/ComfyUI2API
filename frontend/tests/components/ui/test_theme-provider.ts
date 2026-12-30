import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render, stub } from '../../support/view.ts'

test('test_should_ignore_unknown_theme_when_storage_is_stale', async (t) => {
  const { ThemeProvider, useTheme } = await load('components/ui/theme-provider.tsx')
  stub(t, 'localStorage', { getItem: () => 'sepia' })
  function ReadTheme() {
    return h('span', {}, useTheme().theme)
  }
  assert.equal(render(h(ThemeProvider, {}, h(ReadTheme))), '<span>system</span>')
})
