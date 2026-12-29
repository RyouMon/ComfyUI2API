import assert from 'node:assert/strict'
import test from 'node:test'
import { readRoute, routeHash } from '../src/lib/settings-route.ts'

test('the original settings hashes still open their lists and chat is the default', () => {
  for (const page of ['overview', 'models', 'instances', 'providers', 'guides', 'logs', 'security', 'developer', 'chat']) {
    assert.deepEqual(readRoute('#' + page), { page })
  }
  assert.deepEqual(readRoute(''), { page: 'chat' })
  assert.deepEqual(readRoute('#not-a-page'), { page: 'chat' })
})

test('create, edit and local draft links preserve IDs including reserved words and special characters', () => {
  for (const page of ['models', 'providers', 'instances', 'guides'] as const) {
    assert.deepEqual(readRoute('#' + page + '/new'), { page, editor: { mode: 'new', id: '' } })
    for (const id of ['new', 'draft', '模型 #2/50%?x']) {
      const route = { page, editor: { mode: 'edit' as const, id } }
      assert.deepEqual(readRoute(routeHash(route)), route)
    }
  }
  for (const mode of ['new', 'draft'] as const) {
    const route = { page: 'models' as const, editor: { mode, id: '__new__1234' } }
    assert.deepEqual(readRoute(routeHash(route)), route)
  }
})

test('task and request links round-trip and malformed hashes return to the current section', () => {
  for (const taskId of ['task-1', 'request:123', 'a/b #模型']) {
    const route = { page: 'logs' as const, taskId }
    assert.deepEqual(readRoute(routeHash(route)), route)
  }
  for (const hash of ['#models/edit/', '#models/edit/%E0%A4', '#models/draft/', '#models/other']) {
    assert.deepEqual(readRoute(hash), { page: 'models' })
  }
  assert.deepEqual(readRoute('#guides/draft/id'), { page: 'guides' })
  assert.deepEqual(readRoute('#logs/%'), { page: 'logs' })
})
