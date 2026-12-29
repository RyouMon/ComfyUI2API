"""Executable examples for the local Python metric conventions."""
import ast
from textwrap import dedent

from scripts.quality.python_metrics import measure_functions


def scan(source: str):
    data = dedent(source).encode()
    return measure_functions("src/demo.py", data, ast.parse(data))


def metrics(lines, cognitive, cyclomatic, depth):
    return {
        "functionLines": lines,
        "cognitiveComplexity": cognitive,
        "cyclomaticComplexity": cyclomatic,
        "nestingDepth": depth,
    }


def test_physical_code_lines_include_signatures_structure_and_docstrings():
    source = '''
        @decorate(
            123,
        )
        async def load(
            items,
        ):
            """One

            # part of the docstring
            """
            # full-line comment
            return (
                items @ items  # matrix product
            )
    '''
    expected = {"src/demo.py::load": metrics(9, 0, 1, 0)}
    assert scan(source) == expected
    assert scan(dedent(source).replace("\n", "\r\n")) == expected


def test_qualified_scopes_count_nested_source_but_not_child_decisions():
    assert scan("""
        class Runner:
            async def run(self):
                @wrapped
                def inner(x):
                    if x:
                        return 1
                def inner(x): return 2
                return (lambda x: 1 if x else 0), (lambda: False)
            def run(self):
                def inner(): pass
    """) == {
        "src/demo.py::Runner.run": metrics(6, 0, 1, 0),
        "src/demo.py::Runner.run.inner": metrics(3, 1, 2, 1),
        "src/demo.py::Runner.run.inner#2": metrics(1, 0, 1, 0),
        "src/demo.py::Runner.run.<lambda>": metrics(1, 1, 2, 1),
        "src/demo.py::Runner.run.<lambda>#2": metrics(1, 0, 1, 0),
        "src/demo.py::Runner.run#2": metrics(2, 0, 1, 0),
        "src/demo.py::Runner.run#2.inner": metrics(1, 0, 1, 0),
    }


def test_elif_is_flat_but_an_if_inside_else_is_nested():
    assert scan("""
        def choose(xs):
            for x in xs:
                if x == 1:
                    continue
                elif x == 2:
                    break
                else:
                    if x < 0:
                        return x
            else:
                return 0
    """) == {"src/demo.py::choose": metrics(11, 1 + 2 + 1 + 1 + 3 + 1, 5, 3)}


def test_boolean_sequences_count_runs_and_individual_decisions():
    assert scan("""
        def check(a, b, c, d):
            return a and (b and c) and d
        def mixed(a, b, c, d):
            return a and (b or c) and d
    """) == {
        "src/demo.py::check": metrics(2, 1, 4, 0),
        "src/demo.py::mixed": metrics(2, 3, 4, 0),
    }


def test_nested_defaults_run_in_the_enclosing_function_but_the_body_does_not():
    assert scan("""
        def outer(x, flag):
            async def nested(a=x or 1, *, b=x if flag else 0, c):
                return a and b
            return lambda v=x or 0: nested(v)
    """) == {
        "src/demo.py::outer": metrics(4, 3, 4, 1),
        "src/demo.py::outer.nested": metrics(2, 1, 2, 0),
        "src/demo.py::outer.<lambda>": metrics(1, 0, 1, 0),
    }


def test_comprehensions_follow_equivalent_nested_loops_and_filters():
    assert scan("""
        async def pairs(rows):
            return {
                x: y if y > 0 else 0
                async for x in rows if x and x.ready
                for y in x if y is not None
            }
    """) == {"src/demo.py::pairs": metrics(6, 1 + 2 + 1 + 3 + 4 + 5, 7, 5)}


def test_handlers_and_match_cases_have_separate_decision_and_nesting_rules():
    assert scan("""
        async def parse(items):
            try:
                async for item in items:
                    match item:
                        case 0: return 0
                        case other if other and other.valid: return other
                        case _: continue
            except ValueError:
                while items:
                    items.pop()
            except TypeError:
                pass
            finally:
                close()
    """) == {"src/demo.py::parse": metrics(14, 1 + 2 + 1 + 1 + 2 + 1, 8, 2)}
