// Emit a source graph (including type-only and lazy dependencies) and function metrics.
import path from 'node:path'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'
import { functionMetrics } from './function-metrics.mjs'

const extensions = ['.ts', '.tsx', '.mts', '.cts', '.js', '.jsx', '.mjs', '.cjs']
const local = /^(?:@\/|\.{1,2}(?:\/|$))/
const asset = /\.(?:css|scss|sass|less|svg|png|webp|jpe?g|gif|ico|json|woff2?|ttf|wasm)$/i

function diagnosticText(diagnostic) {
  return ts.flattenDiagnosticMessageText(diagnostic.messageText, '\n')
}

function compilerOptions(frontend) {
  const config = ts.getParsedCommandLineOfConfigFile(
    path.join(frontend, 'tsconfig.app.json'),
    { allowJs: true },
    {
      ...ts.sys,
      onUnRecoverableConfigFileDiagnostic(diagnostic) {
        throw new Error(diagnosticText(diagnostic))
      },
    },
  )
  if (config.errors.length) throw new Error(config.errors.map(diagnosticText).join('\n'))
  return config.options
}

function moduleSpecifier(node) {
  if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) return node.moduleSpecifier
  if (ts.isExternalModuleReference(node)) return node.expression // import x = require(...)
  if (ts.isImportTypeNode(node) && ts.isLiteralTypeNode(node.argument)) return node.argument.literal
  if (ts.isCallExpression(node)) {
    const callee = node.expression
    if (callee.kind === ts.SyntaxKind.ImportKeyword || (ts.isIdentifier(callee) && callee.text === 'require')) {
      return node.arguments[0]
    }
  }
}

function scanFrontend(frontend) {
  const options = compilerOptions(frontend)
  const src = path.join(frontend, 'src')
  const relative = file => path.relative(frontend, file).split(path.sep).join('/')
  const names = ts.sys.readDirectory(src, extensions, ['**/node_modules/**'], ['**/*']).map(relative).sort()
  const sources = new Set(names)
  const graph = {}
  const functions = {}
  const errors = []

  for (const name of names) {
    const key = `frontend/${name}`
    const file = path.join(frontend, name)
    // Parent links let TypeScript infer the assigned names of function expressions.
    const source = ts.createSourceFile(file, readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true)
    const dependencies = new Set()
    function report(offset, message) {
      const { line, character } = source.getLineAndCharacterOfPosition(offset)
      errors.push(`${key}:${line + 1}:${character + 1}: ${message}`)
    }
    for (const diagnostic of source.parseDiagnostics) {
      report(diagnostic.start ?? 0, diagnosticText(diagnostic))
    }
    function record(literal) {
      // Vite may append query strings to a source or asset import.
      const specifier = literal.text.split(/[?#]/, 1)[0]
      if (!local.test(specifier) || asset.test(specifier)) return
      const { resolvedModule } = ts.resolveModuleName(specifier, file, options, ts.sys)
      if (!resolvedModule) {
        report(literal.getStart(source), `unresolved local module "${literal.text}"`)
        return
      }
      const target = relative(resolvedModule.resolvedFileName)
      if (sources.has(target)) dependencies.add(`frontend/${target}`)
      else report(literal.getStart(source), `module "${literal.text}" is outside frontend/src`)
    }
    function visit(node) {
      const literal = moduleSpecifier(node)
      if (literal && ts.isStringLiteralLike(literal)) record(literal)
      ts.forEachChild(node, visit)
    }
    visit(source)
    if (!source.parseDiagnostics.length) Object.assign(functions, functionMetrics(source, key))
    graph[key] = [...dependencies].sort()
  }
  if (errors.length) throw new Error(errors.join('\n'))
  return { graph, functions }
}

try {
  const frontend = process.argv[2] ? path.resolve(process.argv[2]) : fileURLToPath(new URL('../', import.meta.url))
  process.stdout.write(JSON.stringify(scanFrontend(frontend)) + '\n')
} catch (error) {
  console.error(error.message)
  process.exitCode = 1
}
