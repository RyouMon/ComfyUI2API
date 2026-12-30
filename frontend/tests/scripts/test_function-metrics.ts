import {test} from 'node:test'
import assert from 'node:assert/strict'
import {scan} from '../support/scan.ts'

function metrics(functionLines: number, cognitiveComplexity = 0, cyclomaticComplexity = 1, nestingDepth = 0) {
  return { functionLines, cognitiveComplexity, cyclomaticComplexity, nestingDepth }
}

test('test_should_separate_callbacks_when_names_repeat', t => {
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

test('test_should_retain_scope_when_inserting_siblings', t => {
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

test('test_should_count_effective_lines_when_jsx_contains_trivia', t => {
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

test('test_should_separate_complexity_when_functions_are_nested', t => {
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

test('test_should_weight_branches_when_control_flow_is_nested', t => {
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

test('test_should_count_decisions_when_logical_operators_mix', t => {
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
