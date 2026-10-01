"""All the tests, aware of where they run.

On GitHub (CI: GITHUB_ACTIONS or CI is set) everything is installed and the tests run as root, so nothing may be
skipped there: a skipped test is a failure, listed with its reason. Anywhere else (the publisher's machine, a
laptop, the Pi) a test whose library, root or display is missing is skipped, and the skips are listed at the end.

    python3 tests/run_tests.py            (from the project's folder; sudo -E for the installer's tests)
"""
import os
import sys
import unittest
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
IN_CI = bool(os.environ.get("GITHUB_ACTIONS") or os.environ.get("CI"))


def main():
    suite = unittest.defaultTestLoader.discover(str(HERE), top_level_dir=str(HERE))
    result = unittest.TextTestRunner(verbosity=2 if IN_CI else 1).run(suite)
    reasons = Counter(why for _, why in result.skipped)
    if reasons:
        print(f"\nSkipped: {len(result.skipped)}")
        for why, n in reasons.most_common():
            print(f"  {n:4}  {why}")
    if IN_CI and result.skipped:
        print("\nCI: nothing may be skipped here. Each skip above is a missing library, root or service in the workflow.")
        for test, why in result.skipped:
            print(f"  SKIPPED IN CI: {test.id()}: {why}")
        return 1
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
