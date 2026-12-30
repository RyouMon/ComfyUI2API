import assert from 'node:assert/strict'
import { test, type TestContext } from 'node:test'
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { tmpdir } from 'node:os'
import { audit } from '../../scripts/test-rules.mjs'

function scan(t: TestContext, files: Record<string, string>) {
  const root = mkdtempSync(join(tmpdir(), 'comfyui2api-tests-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  for (const dir of ['src', 'scripts', 'tests']) mkdirSync(join(root, dir))
  for (const [name, body] of Object.entries(files)) {
    const file = join(root, name)
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, body)
  }
  return audit(root)
}

const valid = "test('test_should_save_when_valid',()=>assert.ok(save()))"

test('test_should_allow_optional_subject_when_test_mirrors_source', (t) => {
  const { errors, cases } = scan(t, {
    'src/pages/Editor.tsx': '',
    'tests/pages/test_Editor.ts': valid + '\n' + valid.replace('test_should', 'test_editor_should'),
  })
  assert.deepEqual(errors, [])
  assert.equal([...cases.values()][0].size, 2)
})

test('test_should_report_both_paths_when_test_is_misplaced', (t) => {
  const { errors } = scan(t, { 'src/pages/Editor.tsx': '', 'tests/test_Editor.ts': valid })
  assert.match(errors.join('\n'), /TEST003.*tests\/pages\/test_Editor.ts/)
  assert.match(errors.join('\n'), /TEST004.*tests\/test_Editor.ts/)
})

test('test_should_reject_bypasses_when_a_case_is_conditional_or_skipped', (t) => {
  const { errors } = scan(t, {
    'src/a.ts': '',
    'tests/test_a.ts': [
      valid,
      valid,
      valid.replace('test(', 'test.skip('),
      'if (false) ' + valid,
      "test('test_should_when_missing',()=>assert.ok(true))",
      "test('test_should_check_when_empty',()=>{})",
      "import { helper } from './test_b.ts'",
    ].join('\n'),
  })
  for (const code of ['TEST002', 'TEST005', 'TEST006', 'TEST007', 'TEST008']) {
    assert.ok(
      errors.some((e: string) => e.startsWith(code)),
      code,
    )
  }
})
