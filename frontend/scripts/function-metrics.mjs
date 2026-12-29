import ts from 'typescript'

// getChildren supplies punctuation and uses the parser's actual token boundaries
// for JSX, regular expressions and template strings. A line-spanning token may
// contain blank lines. Exclude them without discarding literal comment markers.
function codeLines(source) {
  const starts = source.getLineStarts()
  const counts = new Uint32Array(starts.length + 1)
  const lineAt = pos => source.getLineAndCharacterOfPosition(pos).line
  function mark(node) {
    if (ts.isJSDoc(node) || (ts.isJsxExpression(node) && !node.expression)) return
    if (!ts.isToken(node)) {
      for (const child of node.getChildren(source)) mark(child)
      return
    }
    if (node.kind <= ts.SyntaxKind.LastTriviaToken) return
    const start = node.getStart(source)
    const end = node.getEnd()
    if (end <= start) return
    const last = lineAt(end - 1)
    for (let line = lineAt(start); line <= last; line++) {
      if (counts[line + 1]) continue
      const text = source.text.slice(Math.max(start, starts[line]), Math.min(end, starts[line + 1] ?? end))
      if (/\S/.test(text)) counts[line + 1] = 1
    }
  }
  mark(source)
  // Prefix sums include nested function code for the enclosing function as well.
  for (let i = 1; i < counts.length; i++) counts[i] += counts[i - 1]
  return node => counts[lineAt(node.getEnd() - 1) + 1] - counts[lineAt(node.getStart(source))]
}

const shortCircuit = new Set([
  ts.SyntaxKind.AmpersandAmpersandToken, ts.SyntaxKind.BarBarToken, ts.SyntaxKind.QuestionQuestionToken,
  ts.SyntaxKind.AmpersandAmpersandEqualsToken, ts.SyntaxKind.BarBarEqualsToken, ts.SyntaxKind.QuestionQuestionEqualsToken,
])

function isLogical(node) {
  return ts.isBinaryExpression(node) && shortCircuit.has(node.operatorToken.kind)
}

function controlFlow(fn) {
  let cognitiveComplexity = 0
  let cyclomaticComplexity = 1
  let nestingDepth = 0

  // Group contiguous runs in infix order, so a || b && c || d has three runs.
  function logicalChain(root, depth) {
    let previous
    function flatten(node) {
      if (ts.isParenthesizedExpression(node)) return flatten(node.expression)
      if (!isLogical(node)) return visit(node, depth)
      flatten(node.left)
      cyclomaticComplexity++
      if (node.operatorToken.kind !== previous) cognitiveComplexity++
      previous = node.operatorToken.kind
      flatten(node.right)
    }
    flatten(root)
  }

  function visit(node, depth) {
    if (ts.isFunctionLike(node)) return
    if (isLogical(node)) return logicalChain(node, depth)
    if (ts.isCaseClause(node)) cyclomaticComplexity++
    if (ts.isIfStatement(node)) {
      const chained = ts.isIfStatement(node.parent) && node.parent.elseStatement === node
      cyclomaticComplexity++
      cognitiveComplexity += chained ? 1 : depth + 1
      nestingDepth = Math.max(nestingDepth, depth + 1)
      visit(node.expression, depth)
      visit(node.thenStatement, depth + 1)
      if (node.elseStatement) {
        const elseIf = ts.isIfStatement(node.elseStatement)
        if (!elseIf) cognitiveComplexity++
        visit(node.elseStatement, elseIf ? depth : depth + 1)
      }
      return
    }
    if (ts.isIterationStatement(node, false) || ts.isConditionalExpression(node)
      || ts.isCatchClause(node) || ts.isSwitchStatement(node)) {
      if (!ts.isSwitchStatement(node)) cyclomaticComplexity++
      cognitiveComplexity += depth + 1
      nestingDepth = Math.max(nestingDepth, depth + 1)
      ts.forEachChild(node, child => {
        const body = child === node.statement || child === node.block || child === node.caseBlock
          || child === node.whenTrue || child === node.whenFalse
        visit(child, body ? depth + 1 : depth)
      })
      return
    }
    ts.forEachChild(node, child => visit(child, depth))
  }
  // Include parameter initializers. A nested function starts its own counters.
  ts.forEachChild(fn, node => visit(node, 0))
  return { cognitiveComplexity, cyclomaticComplexity, nestingDepth }
}

function scopeName(node) {
  if (ts.isConstructorDeclaration(node)) return 'constructor'
  const parent = node.parent
  const declaration = ts.getNameOfDeclaration(node)
  if (declaration) return declaration.getText()
  if (ts.isPropertyDeclaration(parent)) return parent.name.getText()
  if (ts.isJsxExpression(parent) && ts.isJsxAttribute(parent.parent)) return parent.parent.name.getText()
  if (ts.isCallExpression(parent)) {
    const { expression } = parent
    const binding = parent.parent
    const owner = ts.isVariableDeclaration(binding) && ts.isIdentifier(binding.name) ? binding.name.text + '.' : ''
    if (ts.isPropertyAccessExpression(expression)) return `${owner}<${expression.name.text}>`
    if (ts.isIdentifier(expression)) return `${owner}<${expression.text}>`
  }
  return '<anonymous>'
}

export function functionMetrics(source, path) {
  const countLines = codeLines(source)
  const result = {}
  const taken = new Set()
  function unique(base) {
    let name = base
    for (let n = 2; taken.has(name); n++) name = `${base}#${n}`
    taken.add(name)
    return name
  }
  function visit(node, scope) {
    const isFunction = ts.isFunctionLike(node) && node.body
    if (isFunction || ts.isClassLike(node)) {
      const id = unique(scope + scopeName(node))
      if (isFunction) result[id] = { functionLines: countLines(node), ...controlFlow(node) }
      scope = id + '.'
    } else if (ts.isObjectLiteralExpression(node) &&
      (ts.isVariableDeclaration(node.parent) || ts.isPropertyAssignment(node.parent))) {
      scope += node.parent.name.getText() + '.'
    }
    ts.forEachChild(node, child => visit(child, scope))
  }
  visit(source, `${path}::`)
  return result
}
