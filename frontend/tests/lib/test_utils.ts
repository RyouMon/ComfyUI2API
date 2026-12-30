import assert from 'node:assert/strict'
import { test } from 'node:test'
import { cn } from '../../src/lib/utils.ts'

test('test_should_keep_last_utility_when_classes_conflict', () => {
  assert.equal(cn('p-2', false, { hidden: true }, 'p-4'), 'hidden p-4')
})
