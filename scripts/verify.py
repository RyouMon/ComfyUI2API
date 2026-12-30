"""Fast local architecture check and full repository verification used by CI."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.quality.graph import scan
from scripts.quality.layout import check_layout
from scripts.quality.mirrors import check_tests
from scripts.quality.ratchet import check, measure
from scripts.quality.report import file_warnings, metric_summary

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base", default="HEAD", help="Git revision that limits checked-in allowances"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--architecture-only",
        action="store_true",
        help="skip tests and production build",
    )
    mode.add_argument(
        "--metrics",
        action="store_true",
        help="show function statistics and check architecture only",
    )
    mode.add_argument(
        "--tighten", action="store_true", help="record improvements only, then exit"
    )
    args = parser.parse_args()
    try:
        graph, functions = scan(ROOT)
        for message in file_warnings(ROOT, graph):
            print(message)
        if args.metrics:
            print(*metric_summary(functions), sep="\n")
        errors = check_layout(ROOT) + check_tests(ROOT)
        if not errors or not args.tighten:
            errors.extend(
                check(
                    ROOT,
                    measure(graph, functions),
                    base=args.base,
                    tighten=args.tighten,
                )
            )
    except (OSError, ValueError, SyntaxError, subprocess.CalledProcessError) as error:
        print(f"Architecture scan failed: {error}", file=sys.stderr)
        return 1
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("Architecture check passed.", flush=True)
    if args.architecture_only or args.metrics or args.tighten:
        return 0

    npm = shutil.which("npm.cmd" if sys.platform == "win32" else "npm")
    if not npm:
        parser.error("npm not found")
    for command, cwd in (
        ([sys.executable, "-m", "ruff", "check", "src", "scripts", "tests"], ROOT),
        ([sys.executable, "-m", "pytest", "-q", "-ra", "--verify-collection"], ROOT),
        ([npm, "test"], ROOT / "frontend"),
        ([npm, "run", "build"], ROOT / "frontend"),
    ):
        result = subprocess.run(command, cwd=cwd, check=False)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
