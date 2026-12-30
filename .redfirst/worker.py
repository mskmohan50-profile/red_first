"""Untrusted-side pytest adapter. No policy decisions or stdout protocol."""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "python"))
import pytest

records = {}
invalid = False


class Recorder:
    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):
        global invalid
        report = (yield).get_result()
        key = item.nodeid.split("::", 1)[-1]
        if call.when != "call":
            if not report.passed:
                records[key] = "inconclusive"
            return
        if key in records:
            invalid = True
        result = "inconclusive"
        if not hasattr(report, "wasxfail") and not any(item.iter_markers("xfail")):
            if report.passed:
                result = "pass"
            elif report.failed and call.excinfo:
                result = "exception:" + call.excinfo.type.__name__
                if isinstance(call.excinfo.value, AssertionError):
                    result = "assertion"
        records[key] = result


sys.path.insert(0, os.getcwd())
code = pytest.main(
    [
        "-c",
        "../.rf/empty.ini",
        "--noconftest",
        "--rootdir=.",
        "-p",
        "no:cacheprovider",
        "-q",
        "-s",
        "--tb=no",
        "--",
        "./" + sys.argv[1],
    ],
    plugins=[Recorder()],
)
if not invalid and code in (0, 1):
    Path("../.rf/report").write_text(json.dumps(records))
sys.exit(int(code))
