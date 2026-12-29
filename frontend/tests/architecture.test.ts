import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { test, type TestContext } from 'node:test'
import { fileURLToPath } from 'node:url'

const script = fileURLToPath(new URL('../scripts/architecture.mjs', import.meta.url))

function scan(t: TestContext, files: Record<string, string>) {
  const frontend = mkdtempSync(join(tmpdir(), 'comfyui2api-architecture-'))
  t.after(() => rmSync(frontend, { recursive: true, force: true }))
  writeFileSync(join(frontend, 'tsconfig.app.json'), JSON.stringify({
    compilerOptions: {
      module: 'ESNext', moduleResolution: 'Bundler', jsx: 'react-jsx',
      baseUrl: '.', paths: { '@/*': ['src/*'] },
    },
    include: ['src'],
  }))
  for (const [name, contents] of Object.entries(files)) {
    const file = join(frontend, name)
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, contents)
  }
  return spawnSync(process.execPath, [script, frontend], { encoding: 'utf8', cwd: frontend })
}

test('source graph resolves TS, JS and lazy imports and keeps sorted, unique local edges', t => {
  const result = scan(t, {
    'src/page/index.tsx': `
      import type { Model } from '@/model'
      import '../lib/setup.js'
      import { init } from '@/lib/setup'
      import 'react'
      import './view.css'
      export * from '../barrel'
      export type { Item } from '../types.ts'
      type Props = import('./props').Props
      const lazy = () => import(/* webpackChunkName: 'view' */ '@/view')
      const helper = require(\`../helper.cjs\`)
      const text = "import './not-a-file'"
      // require('../missing')
      export default () => <div>{text}</div>
    `,
    'src/view.jsx': 'export const render = () => <p/>',
    'src/types.ts': 'export type Item = string',
    'src/page/view.css': '',
    'src/page/props.d.ts': 'export interface Props {}',
    'src/model.ts': 'export interface Model {}',
    'src/lib/setup.ts': 'export const init = 1',
    'src/helper.cjs': 'require("./helper.cjs")',
    'src/barrel.js': 'export { render } from "./view.jsx"',
    'src/root.mts': 'import "./page"',
    'src/worker.cts': 'import helper = require("./helper.cjs")',
    'src/unused.mjs': '',
    'tests/ignored.ts': 'import "../missing"',
  })
  assert.equal(result.status, 0, result.stderr)
  assert.equal(result.stderr, '')
  const { graph } = JSON.parse(result.stdout)
  assert.deepEqual(Object.keys(graph), Object.keys(graph).sort())
  assert.deepEqual(graph, {
    'frontend/src/barrel.js': ['frontend/src/view.jsx'],
    'frontend/src/helper.cjs': ['frontend/src/helper.cjs'],
    'frontend/src/lib/setup.ts': [],
    'frontend/src/model.ts': [],
    'frontend/src/page/index.tsx': [
      'frontend/src/barrel.js', 'frontend/src/helper.cjs', 'frontend/src/lib/setup.ts',
      'frontend/src/model.ts', 'frontend/src/page/props.d.ts', 'frontend/src/types.ts',
      'frontend/src/view.jsx',
    ],
    'frontend/src/page/props.d.ts': [],
    'frontend/src/root.mts': ['frontend/src/page/index.tsx'],
    'frontend/src/types.ts': [],
    'frontend/src/unused.mjs': [],
    'frontend/src/view.jsx': [],
    'frontend/src/worker.cts': ['frontend/src/helper.cjs'],
  })
})

function metrics(functionLines: number, cognitiveComplexity = 0, cyclomaticComplexity = 1, nestingDepth = 0) {
  return { functionLines, cognitiveComplexity, cyclomaticComplexity, nestingDepth }
}

test('qualified names distinguish repeated callbacks, skip signatures and retain class members', t => {
  const result = scan(t, {
    'src/Foo.tsx': `
      type Callback = () => void
      declare function external(): number
      function foo(x: number): number
      /** leading comments are outside the function */
      function foo(x: number) {
        // not a code line

        return x
      }
      const compute = function () {
        return 1
      }
      const view = () =>
        <div />
      const handler = function named() {}
      const obj = { run() { return 42 } }
      class Store {
        constructor() {}
        async load() {
          return 1
        }
        get name() { return 'store' }
        reset = () => {}
      }
      items.map(x => {
        return x
      })
      items.map(x => x)
      const Widget = React.forwardRef(() => <button onClick={() => {}} />)
    `.replaceAll('\n', '\r\n'),
    'src/other.js': 'function foo() {}',
  })
  assert.equal(result.status, 0, result.stderr)
  assert.deepEqual(JSON.parse(result.stdout).functions, {
    'frontend/src/Foo.tsx::foo': metrics(3),
    'frontend/src/Foo.tsx::compute': metrics(3),
    'frontend/src/Foo.tsx::view': metrics(2),
    'frontend/src/Foo.tsx::named': metrics(1),
    'frontend/src/Foo.tsx::obj.run': metrics(1),
    'frontend/src/Foo.tsx::Store.constructor': metrics(1),
    'frontend/src/Foo.tsx::Store.load': metrics(3),
    'frontend/src/Foo.tsx::Store.name': metrics(1),
    'frontend/src/Foo.tsx::Store.reset': metrics(1),
    'frontend/src/Foo.tsx::<map>': metrics(3),
    'frontend/src/Foo.tsx::<map>#2': metrics(1),
    'frontend/src/Foo.tsx::Widget.<forwardRef>': metrics(1),
    'frontend/src/Foo.tsx::Widget.<forwardRef>.onClick': metrics(1),
    'frontend/src/other.js::foo': metrics(1),
  })
})

test('named callbacks retain their scope when anonymous siblings are inserted', t => {
  const result = scan(t, {
    'src/chat.ts': `
      function bridge() {
        useEffect(() => {})
        useEffect(() => {})
        useEffect(function subscribe() {
          const run = x => x ? 1 : 0
        })
      }
    `,
  })
  assert.equal(result.status, 0, result.stderr)
  const { functions } = JSON.parse(result.stdout)
  assert.deepEqual(functions['frontend/src/chat.ts::bridge.subscribe.run'], metrics(1, 1, 2, 1))
})

test('code lines retain literals, JSX content and structural lines and exclude trivia', t => {
  const result = scan(t, {
    'src/Page.tsx': `
      const Page = () => {
        // ignored
        /* a block comment
           spanning lines */
        /** documentation */
        const text = \`
          // a line in a template string

          /* still a string */
        \`
        return (
          <div>
            {/* pure JSX comment */}
            {/* multiple
                lines */}
            // visible text
            {text}
            <b title="/* a string */">visible</b>
          </div>
        )
      }
    `,
  })
  assert.equal(result.status, 0, result.stderr)
  assert.deepEqual(JSON.parse(result.stdout).functions, { 'frontend/src/Page.tsx::Page': metrics(13) })
})

test('inner code contributes lines to its parent but has its own complexity and nesting', t => {
  const result = scan(t, {
    'src/box.ts': `
      class Box {
        method(x) {
          function inner(flag) {
            if (flag) return 1
            return 0
          }
          return inner(x)
        }
      }
    `,
  })
  assert.equal(result.status, 0, result.stderr)
  assert.deepEqual(JSON.parse(result.stdout).functions, {
    'frontend/src/box.ts::Box.method': metrics(7),
    'frontend/src/box.ts::Box.method.inner': metrics(4, 1, 2, 1),
  })
})

test('control flow weights nested branches, flat else chains, each case and catch', t => {
  const result = scan(t, {
    'src/flow.js': `
      function flow(flag, list) {
        for (const x of list) {
          if (x) keep(x)
          else if (flag) skip()
          else continue
        }
        try {
          switch (flag) {
            case 1: result = x ? 1 : 0; break;
            case 2: break;
            default: throw Error()
          }
        } catch (error) {
          while (flag) { flag-- }
        } finally { cleanup() }
      }
    `,
  })
  assert.equal(result.status, 0, result.stderr)
  assert.deepEqual(JSON.parse(result.stdout).functions, { 'frontend/src/flow.js::flow': metrics(16, 11, 9, 2) })
})

test('short-circuit runs follow infix order and each operator adds a decision', t => {
  const result = scan(t, {
    'src/ops.ts': `
      const mixed = () => a || b && c || d
      const joined = () => (a && b) && c && d
      const nested = () => a ? b ? 1 : 2 : 0
      function fallback(a, b, c) {
        a &&= b
        b ||= c
        c ??= a
        return (a ?? b) ?? c
      }
    `,
  })
  assert.equal(result.status, 0, result.stderr)
  assert.deepEqual(JSON.parse(result.stdout).functions, {
    'frontend/src/ops.ts::mixed': metrics(1, 3, 4),
    'frontend/src/ops.ts::joined': metrics(1, 1, 4),
    'frontend/src/ops.ts::nested': metrics(1, 3, 3, 2),
    'frontend/src/ops.ts::fallback': metrics(6, 4, 6),
  })
})

test('missing local imports fail with file, location and specifier instead of a partial graph', t => {
  const result = scan(t, {
    'src/app.ts': "import './missing'\nexport type { T } from '@/bad'\nvoid import('./lazy')",
  })
  assert.equal(result.status, 1)
  assert.equal(result.stdout, '')
  assert.match(result.stderr, /frontend\/src\/app\.ts:1:8: .*"\.\/missing"/)
  assert.match(result.stderr, /app\.ts:2:\d+: .*"@\/bad"/)
  assert.match(result.stderr, /app\.ts:3:\d+: .*"\.\/lazy"/)
})

test('syntax errors and references outside src cannot silently reduce the graph', t => {
  const result = scan(t, {
    'src/page.ts': "import '../tests/helper'\nconst x = ;",
    'tests/helper.ts': 'export {}',
  })
  assert.equal(result.status, 1)
  assert.equal(result.stdout, '')
  assert.match(result.stderr, /page\.ts:1:\d+: .*outside frontend\/src/)
  assert.match(result.stderr, /page\.ts:2:\d+:/)
})
