import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, stub } from '../../support/view.ts'

test('test_should_select_only_matching_live_jobs_when_filtering_active', async (t) => {
  const { filterLogs } = await load('features/logs/use-log-data.ts')
  const logs = [
    { id: 'job1', status: 'queued', task: { status: 'completed' } },
    { id: 'job2', status: 'queued' },
    { id: 'other', status: 'queued' },
  ]
  const setSelectedIds = t.mock.fn()
  const result = filterLogs({ search: ' JOB ', filter: 'active', logs, selectedIds: [], setSelectedIds })
  result.toggleAll()
  assert.deepEqual(setSelectedIds.mock.calls[0].arguments, [['job2']])
})

test('test_should_advance_offset_and_guard_concurrent_preloads_when_appending_logs', async (t) => {
  const { loadLogPage } = await load('features/logs/use-log-data.ts')
  const urls: string[] = []
  stub(t, 'fetch', async (input: string) => {
    urls.push(input)
    const offset = Number(new URL(input, 'http://localhost').searchParams.get('offset'))
    const count = offset === 0 ? 50 : 2
    const data = Array.from({ length: count }, (_, index) => ({ id: `req-${offset + index}`, status: 'completed' }))
    return new Response(JSON.stringify({ data }), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  let rows: any[] = []
  let hasMore = false
  let loading = false
  let loadingMore = false
  const pagination = { current: { requested: false, offset: 0, seq: 0, loading: false, loadingMore: false } }
  const list = loadLogPage({
    pagination,
    setLoading: (next: boolean) => {
      loading = next
    },
    setLoadingMore: (next: boolean) => {
      loadingMore = next
    },
    setError: () => {},
    setLogs: (updater: any) => {
      rows = typeof updater === 'function' ? updater(rows) : updater
    },
    setHasMore: (next: boolean) => {
      hasMore = next
    },
    setSelectedIds: () => {},
  })
  await list(false)
  assert.equal(rows.length, 50)
  assert.equal(hasMore, true)
  await Promise.all([list(true), list(true)])
  assert.deepEqual(urls, ['/admin/requests?limit=50&offset=0', '/admin/requests?limit=50&offset=50'])
  assert.equal(rows.length, 52)
  assert.equal(hasMore, false)
  assert.equal(loading, false)
  assert.equal(loadingMore, false)
})
