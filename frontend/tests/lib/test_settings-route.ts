import assert from 'node:assert/strict'
import test from 'node:test'
import { readRoute, routeHash } from '../../src/lib/settings-route.ts'

test('test_should_resolve_legacy_hashes_when_opening_settings', () => {
  for (const page of ['overview', 'models', 'upscale', 'instances', 'providers', 'guides', 'logs', 'security', 'developer', 'chat']) {
    assert.deepEqual(readRoute('#' + page), { page })
  }
  assert.deepEqual(readRoute(''), { page: 'chat' })
  assert.deepEqual(readRoute('#not-a-page'), { page: 'chat' })
})

test('test_should_round_trip_reserved_ids_when_editing', () => {
  for (const page of ['models', 'upscale', 'providers', 'instances', 'guides'] as const) {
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

test('test_should_fall_back_when_task_hash_is_malformed', () => {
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

test('test_should_reopen_video_upscale_drafts_when_reloading_settings', () => {
  const route = { page: 'upscale' as const, editor: { mode: 'draft' as const, id: '__new__draft/1' } }
  assert.deepEqual(readRoute(routeHash(route)), route)
})

test('test_should_open_execution_settings_when_following_a_tela_upscale_link', () => {
  const route = { page: 'models', editor: { mode: 'edit', id: 'h3/fast', tab: 'workflows' } } as const
  assert.equal(routeHash(route), '#models/edit/h3%2Ffast?tab=workflows')
  assert.deepEqual(readRoute(routeHash(route)), route)
})
