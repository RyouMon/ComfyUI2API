import { test } from 'node:test'
import assert from 'node:assert/strict'
import { exportSkill, importSkill, newSkill, safeSkillPath, skillMetadata } from '../src/lib/skill-package.ts'

test('skill ZIP roundtrip preserves files, modes, binary assets and source', async () => {
  const skill = newSkill()
  skill.files.push({ path: 'references/example.md', content: '参考资料', include_in_context: true, modes: ['Ref2VA'] })
  skill.files.push({ path: 'assets/sample.bin', content: 'AAEC', encoding: 'base64', include_in_context: false })
  skill.source = { url: 'https://example.com/source' }
  const result = exportSkill(skill)
  const imported = await importSkill([new File([result.blob], result.filename)])
  assert.equal(imported.files.length, 3)
  assert.deepEqual(imported.files.find(f => f.path === 'references/example.md')?.modes, ['Ref2VA'])
  assert.equal(imported.files.find(f => f.path === 'assets/sample.bin')?.content, 'AAEC')
  assert.equal(imported.source.url, skill.source.url)
  assert.notEqual(imported.id, skill.id)
})

test('unsafe file names and malformed SKILL metadata are rejected', () => {
  for (const path of ['../outside', '/absolute', 'a\\b', 'CON', 'a/./b', 'a:stream']) assert.throws(() => safeSkillPath(path))
  assert.throws(() => skillMetadata('# Missing frontmatter'))
  assert.throws(() => skillMetadata('---\nname: BAD Name\ndescription: bad\n---\n'))
})

test('import requires the skill root to match its metadata and one SKILL.md', async () => {
  const doc = newSkill().files[0].content
  const file = new File([doc], 'SKILL.md')
  Object.defineProperty(file, 'webkitRelativePath', { value: 'wrong-name/SKILL.md' })
  await assert.rejects(importSkill([file]), /文件夹名称/)
  await assert.rejects(importSkill([new File(['reference only'], 'example.md')]), /SKILL.md/)
})
