"""pytest plugin for CI: a skipped test fails the run, so a safety check can never quietly stop running.

Use from the project folder: python -m pytest -p infra.no_skips
"""

skipped = []


def pytest_runtest_logreport(report):
    if report.skipped:
        skipped.append(report)


def pytest_collectreport(report):
    if report.skipped:
        skipped.append(report)


def pytest_sessionfinish(session):
    if skipped and session.exitstatus in (0, 5):  # passed, or nothing left to run
        session.exitstatus = 1


def pytest_terminal_summary(terminalreporter):
    for report in skipped:
        reason = report.longrepr[2] if isinstance(report.longrepr, tuple) else report.longrepr
        terminalreporter.write_line(f"Skipped, not allowed in CI: {report.nodeid}: {reason}", red=True)
