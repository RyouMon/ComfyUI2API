"""Deterministic function metrics for Python source, without importing the code."""

from __future__ import annotations

import ast
import io
import tokenize
from collections import Counter

_SCOPES = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_LOOPS = (ast.For, ast.AsyncFor, ast.While)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
_TRY = (ast.Try, getattr(ast, "TryStar", ast.Try))  # except* starts in Python 3.11.
_TRIVIA = {
    tokenize.ENCODING,
    tokenize.ENDMARKER,
    tokenize.INDENT,
    tokenize.DEDENT,
    tokenize.COMMENT,
    tokenize.NL,
}


def _source_lines(source: bytes) -> tuple[set[int], set[int], set[int]]:
    """Index physical code lines, decorator statements and real elif keywords."""
    code, decorators, elifs = set(), set(), set()
    first = True
    decorator = False
    for token in tokenize.tokenize(io.BytesIO(source).readline):
        if token.type == tokenize.NEWLINE:
            first = True
            continue
        if token.type in _TRIVIA:
            continue
        if first:
            decorator = token.type == tokenize.OP and token.string == "@"
            first = False
        if token.type == tokenize.NAME and token.string == "elif":
            elifs.add(token.start[0])
        # A docstring can span several lines. Its literal '#' is not a comment.
        for row, part in enumerate(token.string.split("\n"), token.start[0]):
            if part.strip():
                code.add(row)
                if decorator:
                    decorators.add(row)
    return code, decorators, elifs


def _child_scopes(parent: ast.AST):
    """Return only the nearest nested definitions, including anonymous callbacks."""
    for child in ast.iter_child_nodes(parent):
        if isinstance(child, _SCOPES):
            yield child
        else:
            yield from _child_scopes(child)


def _functions(parent: ast.AST, prefix: str):
    counts = Counter()
    for node in sorted(_child_scopes(parent), key=lambda n: (n.lineno, n.col_offset)):
        name = "<lambda>" if isinstance(node, ast.Lambda) else node.name
        counts[name] += 1
        key = prefix + name
        if counts[name] > 1:
            key += f"#{counts[name]}"
        if not isinstance(node, ast.ClassDef):
            yield key, node
        yield from _functions(node, key + ".")


def _irrefutable(pattern: ast.pattern) -> bool:
    """An unguarded wildcard or name capture is a default case."""
    if isinstance(pattern, ast.MatchAs):
        return pattern.pattern is None or _irrefutable(pattern.pattern)
    if isinstance(pattern, ast.MatchOr):
        return any(_irrefutable(sub) for sub in pattern.patterns)
    return False


class _Complexity:
    def __init__(self, elifs: set[int]):
        self.elifs = elifs
        self.cognitive = 0
        self.cyclomatic = 1
        self.nesting = 0

    def _enter(self, depth: int, *, decisions: int = 1, flat: bool = False) -> int:
        self.cyclomatic += decisions
        self.cognitive += 1 if flat else 1 + depth
        self.nesting = max(self.nesting, depth + 1)
        return depth + 1

    def block(self, nodes, depth: int) -> None:
        for node in nodes:
            self.visit(node, depth)

    def _otherwise(self, nodes, depth: int) -> None:
        if not nodes:
            return
        # The AST represents elif as a nested If in the preceding orelse.
        if isinstance(nodes[0], ast.If) and nodes[0].lineno in self.elifs:
            self.visit(nodes[0], depth)
        else:
            self.block(nodes, self._enter(depth, decisions=0, flat=True))

    def _operators(self, node: ast.BoolOp, depth: int):
        """Read a contiguous boolean expression in infix order, across parentheses."""
        for index, operand in enumerate(node.values):
            if index:
                yield type(node.op)
            if isinstance(operand, ast.BoolOp):
                yield from self._operators(operand, depth)
            else:
                self.visit(operand, depth)

    def _comprehension(self, node, depth: int) -> None:
        # Follow the equivalent sequence of nested for and if statements.
        for generator in node.generators:
            self.visit(generator.iter, depth)
            depth = self._enter(depth)
            self.visit(generator.target, depth)
            for condition in generator.ifs:
                self.visit(condition, depth)
                depth = self._enter(depth)
        if isinstance(node, ast.DictComp):
            self.visit(node.key, depth)
            self.visit(node.value, depth)
        else:
            self.visit(node.elt, depth)

    def visit(self, node: ast.AST, depth: int) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            # Python evaluates defaults when the enclosing scope defines the function.
            self.block(node.args.defaults, depth)
            self.block(
                (value for value in node.args.kw_defaults if value is not None), depth
            )
            return
        if isinstance(node, ast.ClassDef):
            return
        if isinstance(node, ast.If):
            self.visit(node.test, depth)
            self.block(node.body, self._enter(depth, flat=node.lineno in self.elifs))
            self._otherwise(node.orelse, depth)
        elif isinstance(node, _LOOPS):
            if isinstance(node, ast.While):
                self.visit(node.test, depth)
            else:
                self.visit(node.target, depth)
                self.visit(node.iter, depth)
            self.block(node.body, self._enter(depth))
            self._otherwise(node.orelse, depth)
        elif isinstance(node, ast.IfExp):
            self.visit(node.test, depth)
            self.block((node.body, node.orelse), self._enter(depth))
        elif isinstance(node, _TRY):
            self.block(node.body, depth)
            self.block(node.handlers, depth)
            self._otherwise(node.orelse, depth)
            self.block(node.finalbody, depth)
        elif isinstance(node, ast.ExceptHandler):
            if node.type:
                self.visit(node.type, depth)
            self.block(node.body, self._enter(depth))
        elif isinstance(node, ast.Match):
            self.visit(node.subject, depth)
            decisions = sum(
                case.guard is not None or not _irrefutable(case.pattern)
                for case in node.cases
            )
            self.block(node.cases, self._enter(depth, decisions=decisions))
        elif isinstance(node, _COMPREHENSIONS):
            self._comprehension(node, depth)
        elif isinstance(node, ast.BoolOp):
            previous = None
            for operator in self._operators(node, depth):
                self.cyclomatic += 1
                if operator is not previous:
                    self.cognitive += 1
                previous = operator
        else:
            self.block(ast.iter_child_nodes(node), depth)


def measure_functions(
    path: str, source: bytes, tree: ast.Module
) -> dict[str, dict[str, int]]:
    """Count nested definitions in a function's size, but score each body separately."""
    code, decorators, elifs = _source_lines(source)
    ordinary = code - decorators
    result = {}
    for key, node in _functions(tree, path + "::"):
        # A lambda inside a decorator still has its own body to measure.
        eligible = code if node.lineno in decorators else ordinary
        lines = sum(
            line in eligible for line in range(node.lineno, node.end_lineno + 1)
        )
        score = _Complexity(elifs)
        if isinstance(node, ast.Lambda):
            score.visit(node.body, 0)
        else:
            score.block(node.body, 0)
        result[key] = {
            "functionLines": lines,
            "cognitiveComplexity": score.cognitive,
            "cyclomaticComplexity": score.cyclomatic,
            "nestingDepth": score.nesting,
        }
    return result
