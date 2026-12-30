from scripts.quality.layout import APP, VENDORED, check_layout, frozen_source
from tests.support.quality import write
from tests.support.settings import ROOT


def test_should_reject_extra_packages_and_eager_imports_when_scanning_src(tmp_path):
    write(tmp_path, "src/other/__init__.py", "")
    write(tmp_path, APP / "__init__.py", "from .main import app")
    write(tmp_path, APP / "api/main.py", "")
    write(tmp_path, APP / "__main__.py", "start_workers()")
    codes = {e.split()[0] for e in check_layout(tmp_path)}
    assert codes == {"ARCH005", "ARCH006", "ARCH007", "ARCH008"}


def test_should_require_exact_path_and_bytes_when_exempting_upstream_code():
    path = VENDORED / "pe_markdown.py"
    source = (ROOT / path).read_bytes()
    assert frozen_source(path, source)
    assert not frozen_source(path, source + b"# changes")
    assert not frozen_source(VENDORED / "other.py", source)
    assert not frozen_source(APP / "services/pe_markdown.py", source)
    assert check_layout(ROOT) == []
