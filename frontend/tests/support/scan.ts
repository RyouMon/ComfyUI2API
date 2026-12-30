import { spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { type TestContext } from 'node:test'
import { fileURLToPath } from 'node:url'

const script = fileURLToPath(new URL('../../scripts/architecture.mjs', import.meta.url))

export function scan(t: TestContext, files: Record<string, string>) {
  const frontend = mkdtempSync(join(tmpdir(), 'comfyui2api-architecture-'))
  t.after(() => rmSync(frontend, { recursive: true, force: true }))
  writeFileSync(
    join(frontend, 'tsconfig.app.json'),
    JSON.stringify({
      compilerOptions: {
        module: 'ESNext',
        moduleResolution: 'Bundler',
        jsx: 'react-jsx',
        baseUrl: '.',
        paths: { '@/*': ['src/*'] },
      },
      include: ['src'],
    }),
  )
  for (const [name, contents] of Object.entries(files)) {
    const file = join(frontend, name)
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, contents)
  }
  return spawnSync(process.execPath, [script, frontend], { encoding: 'utf8', cwd: frontend })
}
