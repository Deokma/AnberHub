"""Run each Link v2 test module in a fresh process for Qt lifecycle isolation."""
from pathlib import Path
import subprocess
import sys


def main():
    directory = Path(__file__).resolve().parent
    failed = []
    for path in sorted(directory.glob("test_*.py")):
        module = "link_v2." + path.stem
        print(f"Testing {module}", flush=True)
        result = subprocess.run(
            [sys.executable, "-m", "unittest", module],
            cwd=directory.parent,
            check=False,
        )
        if result.returncode:
            failed.append(module)
    if failed:
        print("Failed: " + ", ".join(failed), file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
