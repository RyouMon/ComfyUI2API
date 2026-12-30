import pytest

from scripts.quality.mirrors import check_tests, targets
from tests.support.quality import write

CASE = "def test_should_resolve_when_ready(): assert resolve()\n"


def test_should_map_duplicate_basenames_when_layers_are_distinct(tmp_path):
    for folder in ["api", "mcp"]:
        write(tmp_path, f"src/comfyui2api/{folder}/router.py", "")
        write(tmp_path, f"tests/{folder}/test_router.py", CASE)
    write(tmp_path, "scripts/a.py", "")
    write(tmp_path, "tests/scripts/test_a.py", CASE)
    write(tmp_path, "tests/support/fakes/client.py", "def build(): return 1")
    assert len(targets(tmp_path)) == 3
    assert not check_tests(tmp_path)


def test_should_report_both_directions_when_modules_and_tests_drift(tmp_path):
    write(tmp_path, "src/comfyui2api/api/users.py", "")
    write(tmp_path, "tests/test_users.py", CASE)
    write(tmp_path, "tests/api/users_test.py", CASE)
    write(tmp_path, "tests/support/fake.py", CASE)
    assert {e.split()[0] for e in check_tests(tmp_path)} == {
        "TEST001",
        "TEST003",
        "TEST004",
    }


@pytest.mark.parametrize(
    "statement",
    [
        "import tests.api.test_jobs as jobs",
        "from tests.api import test_jobs",
        "from . import test_jobs",
        "from ..test_jobs import helper",
        "from test_jobs import helper",
    ],
)
def test_should_reject_cross_imports_when_reusing_test_modules(tmp_path, statement):
    write(tmp_path, "tests/support/fakes.py", statement)
    assert check_tests(tmp_path)[0].startswith("TEST006")


def test_should_require_real_cases_when_test_file_is_empty(tmp_path):
    write(tmp_path, "src/comfyui2api/main.py", "")
    write(tmp_path, "tests/test_main.py", "def helper(): pass")
    assert check_tests(tmp_path)[0].startswith("TEST008")
