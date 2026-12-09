"""📊 Print a pass-rate table per prompt × check after the tests (the comparison view).

pytest calls these hook functions by name: we collect every test outcome,
then print a summary at the end of the run.
"""

import re
from collections import defaultdict

_outcomes: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))


def pytest_runtest_logreport(report):
    # Only the "call" phase (or a skip during setup) counts as the test result.
    if report.when != "call" and not (report.when == "setup" and report.skipped):
        return
    m = re.match(r".*::test_(d\d)_\w+\[(.+)\|.+\]$", report.nodeid)
    if m:
        check, stem = m.group(1).upper(), m.group(2)
        _outcomes[stem][check].append(report.outcome)


def pytest_terminal_summary(terminalreporter):
    if not _outcomes:
        return
    checks = sorted({c for per_prompt in _outcomes.values() for c in per_prompt})
    tr = terminalreporter
    tr.section("📊 Pass rate per prompt (passed / scored, skips not counted)")
    width = max(len(s) for s in _outcomes) + 2
    tr.write_line("prompt__model".ljust(width) + "".join(c.rjust(8) for c in checks))
    for stem, per_check in sorted(_outcomes.items()):
        cells = []
        for c in checks:
            results = per_check.get(c, [])
            scored = [r for r in results if r != "skipped"]
            passed = scored.count("passed")
            cells.append((f"{passed}/{len(scored)}" if scored else "-").rjust(8))
        tr.write_line(stem.ljust(width) + "".join(cells))
