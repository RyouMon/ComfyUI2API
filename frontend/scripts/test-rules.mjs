import { readFileSync, readdirSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { run } from 'node:test'
import ts from 'typescript'

const frontend = fileURLToPath(new URL('../', import.meta.url))
const extension = /\.(?:[cm]?[jt]sx?)$/
function validName(title) {
  if (!/^test_[a-z0-9]+(?:_[a-z0-9]+)*$/.test(title)) return false
  const words = title.split('_')
  const should = words.indexOf('should')
  const when = words.indexOf('when')
  return (
    should > 0 &&
    should === words.lastIndexOf('should') &&
    when === words.lastIndexOf('when') &&
    should + 1 < when &&
    when < words.length - 1
  )
}

function files(root, directory) {
  return readdirSync(path.join(root, directory), { recursive: true, withFileTypes: true })
    .filter((item) => item.isFile() && extension.test(item.name))
    .map((item) => path.relative(root, path.join(item.parentPath, item.name)).split(path.sep).join('/'))
    .sort()
}

function mirrors(root, errors) {
  const pairs = new Map()
  for (const source of [...files(root, 'src'), ...files(root, 'scripts')]) {
    const relative = source.replace(/^src\//, '')
    const mirror = path.posix.join('tests', path.posix.dirname(relative), 'test_' + path.posix.basename(relative).replace(extension, '.ts'))
    if (pairs.has(mirror)) errors.push('TEST004 ambiguous source for ' + mirror)
    pairs.set(mirror, source)
  }
  return pairs
}

function checkDefinition(node, file, known, errors) {
  const [title, callback] = node.arguments
  if (!title || !ts.isStringLiteral(title) || !validName(title.text)) {
    errors.push('TEST002 ' + file + ' expected test_[subject_]should_action_when_condition')
    return
  }
  if (known.has(title.text)) errors.push('TEST005 ' + file + ' duplicate ' + title.text)
  if (
    !callback ||
    !(ts.isArrowFunction(callback) || ts.isFunctionExpression(callback)) ||
    (ts.isBlock(callback.body)
      ? !callback.body.statements.some(
          (statement) => !ts.isEmptyStatement(statement) && (!ts.isExpressionStatement(statement) || !constant(statement.expression)),
        )
      : constant(callback.body))
  )
    errors.push('TEST008 ' + file + ' missing test body')
  known.add(title.text)
}

function constant(node) {
  return (
    ts.isLiteralExpression(node) || [ts.SyntaxKind.TrueKeyword, ts.SyntaxKind.FalseKeyword, ts.SyntaxKind.NullKeyword].includes(node.kind)
  )
}

function inspect(root, file, errors) {
  const source = ts.createSourceFile(file, readFileSync(path.join(root, file), 'utf8'), ts.ScriptTarget.Latest, true)
  const names = new Set()
  for (const issue of source.parseDiagnostics)
    errors.push('TEST002 ' + file + ' ' + ts.flattenDiagnosticMessageText(issue.messageText, ' '))
  function visit(node) {
    if (ts.isImportDeclaration(node) && /(^|\/)test_[^/]+$/.test(node.moduleSpecifier.text)) {
      errors.push('TEST006 ' + file + ' move shared fixtures to tests/support')
    }
    if (ts.isCallExpression(node)) {
      const callee = node.expression.getText(source)
      if (callee === 'test' && ts.isExpressionStatement(node.parent) && node.parent.parent === source)
        checkDefinition(node, file, names, errors)
      else if (/^test(?:\.|$)/.test(callee)) errors.push('TEST007 ' + file + ' tests must be unconditional top-level calls')
    }
    ts.forEachChild(node, visit)
  }
  visit(source)
  return names
}

export function audit(root) {
  const errors = []
  const expected = mirrors(root, errors)
  const cases = new Map()
  for (const file of files(root, 'tests')) {
    const names = inspect(root, file, errors)
    if (file.startsWith('tests/support/') && !path.basename(file).startsWith('test_') && !names.size) continue
    if (!expected.delete(file)) errors.push('TEST004 orphan or misplaced test ' + file)
    if (!names.size) errors.push('TEST008 no test cases in ' + file)
    cases.set(path.resolve(root, file), names)
  }
  for (const [test, source] of expected) errors.push('TEST003 ' + source + ' missing ' + test)
  return { errors, cases }
}

async function verify(cases) {
  const pending = new Set()
  for (const [file, names] of cases) for (const title of names) pending.add(file + '::' + title)
  let passed = 0,
    failed = 0
  const suite = run({ files: [...cases.keys()], isolation: 'none', concurrency: false })
  for await (const { type, data } of suite) {
    if (type !== 'test:pass' && type !== 'test:fail') continue
    const key = path.resolve(data.file ?? '.') + '::' + data.name
    if (!pending.delete(key) || data.skip || data.todo || type === 'test:fail') {
      console.error(key, data.details?.error?.cause ?? data.details?.error ?? 'unexpected or skipped test')
      failed++
    } else passed++
  }
  for (const key of pending) console.error('TEST009 not collected: ' + key)
  console.log('Frontend tests passed ' + passed + ', failed ' + failed + ', missing ' + pending.size)
  if (failed || pending.size) process.exitCode = 1
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const { errors, cases } = audit(frontend)
  if (errors.length) {
    console.error(errors.join('\n'))
    process.exitCode = 1
  } else if (!process.argv.includes('--check')) {
    // Tests import audit from this module. Finish evaluating it before they run.
    verify(cases).catch((error) => {
      console.error(error)
      process.exitCode = 1
    })
  }
}
