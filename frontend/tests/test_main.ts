import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, stub } from './support/view.ts'
import client from 'react-dom/client'
import { StrictMode } from 'react'

test('test_should_mount_with_strict_mode_when_root_exists', async (t) => {
  const root = { id: 'root' }
  const renderApp = t.mock.fn()
  t.mock.method(client, 'createRoot', (node) => {
    assert.equal(node, root)
    return { render: renderApp }
  })
  stub(t, 'document', { getElementById: (id: string) => (id === 'root' ? root : null) })
  await load('main.tsx')
  assert.equal(renderApp.mock.calls[0].arguments[0].type, StrictMode)
})
