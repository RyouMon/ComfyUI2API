import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load } from '../../support/view.ts'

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
