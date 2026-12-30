import sys
from types import SimpleNamespace

from scripts import verify


def test_should_stop_before_tightening_when_mirror_is_missing(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["verify.py", "--tighten"])
    monkeypatch.setattr(verify, "scan", lambda _: ({}, {}))
    monkeypatch.setattr(verify, "check_layout", lambda _: [])
    monkeypatch.setattr(verify, "check_tests", lambda _: ["TEST003 missing"])
    monkeypatch.setattr(
        verify,
        "check",
        lambda *args, **opts: (_ for _ in ()).throw(AssertionError("rewrote baseline")),
    )
    assert verify.main() == 1


def test_should_stop_before_build_when_full_collection_fails(monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "argv", ["verify.py"])
    monkeypatch.setattr(verify, "scan", lambda _: ({}, {}))
    monkeypatch.setattr(verify, "check_layout", lambda _: [])
    monkeypatch.setattr(verify, "check_tests", lambda _: [])
    monkeypatch.setattr(verify, "check", lambda *a, **kw: [])
    monkeypatch.setattr(verify.shutil, "which", lambda _: "npm")

    def run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=4 if "pytest" in command else 0)

    monkeypatch.setattr(verify.subprocess, "run", run)
    assert verify.main() == 4
    assert len(calls) == 2
    assert calls[0][2:] == ["ruff", "check", "src", "scripts", "tests"]
    assert "--verify-collection" in calls[1]
