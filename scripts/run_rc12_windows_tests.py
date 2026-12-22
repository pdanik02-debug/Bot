"""Run the Qt workspace suite in a fresh QApplication after the other Windows tests."""
import faulthandler
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

workspace_only = sys.argv[1:] == ["workspace"]
faulthandler.dump_traceback_later(105 if workspace_only else 510, exit=True)


def cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from cases(item)
        else:
            yield item


tests = unittest.defaultTestLoader.discover("tests")
selected = unittest.TestSuite(test for test in cases(tests)
                              if (test.__class__.__module__ == "test_workspace") == workspace_only)
if selected.countTestCases() == 0:
    raise SystemExit("No tests discovered.")
result = unittest.TextTestRunner(verbosity=2).run(selected)
raise SystemExit(0 if result.wasSuccessful() else 1)
