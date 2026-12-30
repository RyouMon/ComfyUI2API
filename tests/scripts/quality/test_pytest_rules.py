import ast

import pytest

from scripts.quality.pytest_rules import collection_errors, inspect_names, valid_name
from tests.support.quality import write


@pytest.mark.parametrize(
    "name",
    [
        "test_should_save_when_new",
        "test_client_should_replay_task_when_key_matches",
        "test_v1_should_return_409_when_stale",
    ],
)
def test_should_allow_optional_subject_when_both_clauses_are_present(name):
    assert valid_name(name)


@pytest.mark.parametrize(
    "name",
    [
        "test_bad",
        "test_x_should_when_new",
        "test_should_work_when_",
        "test_should_save__when_new",
        "test_should_save_when_when_new",
        "test_Abc_should_work_when_valid",
        "test_when_new_should_save",
        "test_x_should_work_when_new_should",
    ],
)
def test_should_reject_ambiguous_names_when_clauses_are_invalid(name):
    assert not valid_name(name)


def test_should_flag_shadowing_and_empty_cases_when_scanning_unittest_methods():
    tree = ast.parse("""
class Example(TestCase):
    async def test_should_save_when_valid(self): ...
    def test_should_save_when_valid(self): assert True
    def test_broken(self): pass
""")
    names, issues = inspect_names("test_sample.py", tree)
    assert "Example::test_should_save_when_valid" in names
    assert {e.split()[0] for e in issues} == {"TEST005", "TEST007", "TEST008"}


def test_should_require_collection_when_a_class_is_undiscovered(tmp_path):
    path = "tests/test_demo.py"
    name = "test_should_load_when_available"
    write(
        tmp_path, path, f"class Example:\n    def {name}(self): assert self.enabled\n"
    )
    uid = f"{path}::Example::{name}"
    assert not collection_errors(tmp_path, [uid + "[a]", uid + "[b]"])
    assert collection_errors(tmp_path, []) == [f"TEST009 {uid} not collected"]
    assert "unexpected collection" in collection_errors(tmp_path, [uid, "hidden"])[0]
