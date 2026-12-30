import {test} from 'node:test'
import assert from 'node:assert/strict'
import {scan} from '../support/scan.ts'

test('test_should_resolve_local_edges_when_imports_are_lazy', t => {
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

test('test_should_reject_missing_target_when_import_is_local', t => {
  const result = scan(t, {
    'src/app.ts': "import './missing'\nexport type { T } from '@/bad'\nvoid import('./lazy')",
  })
  assert.equal(result.status, 1)
  assert.equal(result.stdout, '')
  assert.match(result.stderr, /frontend\/src\/app\.ts:1:8: .*"\.\/missing"/)
  assert.match(result.stderr, /app\.ts:2:\d+: .*"@\/bad"/)
  assert.match(result.stderr, /app\.ts:3:\d+: .*"\.\/lazy"/)
})

test('test_should_reject_partial_graph_when_sources_are_invalid', t => {
  const result = scan(t, {
    'src/page.ts': "import '../tests/helper'\nconst x = ;",
    'tests/helper.ts': 'export {}',
  })
  assert.equal(result.status, 1)
  assert.equal(result.stdout, '')
  assert.match(result.stderr, /page\.ts:1:\d+: .*outside frontend\/src/)
  assert.match(result.stderr, /page\.ts:2:\d+:/)
})
