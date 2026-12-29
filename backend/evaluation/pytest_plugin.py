"""pytest plugin used by ``evaluate_suite.py`` (loaded through ``PYTEST_PLUGINS``).

- ``EVAL_OUTCOMES_FILE``: write the outcome of every test and every module that could not
  be collected to this JSON file.
- ``EVAL_EXCLUDE_FILE``: such a JSON file; leave out the tests that failed and the modules
  that could not be collected. Matches exact test IDs, whereas ``--deselect`` matches
  prefixes (``test_a`` would also remove ``test_ab``).
"""

import json
import os
from pathlib import Path

import pytest

# A test reports once per phase (setup, call, teardown); the worst outcome counts.
SEVERITY = ["passed", "xfailed", "skipped", "failed", "error"]


class OutcomeRecorder:
    def __init__(self, target: Path) -> None:
        self.target = target
        self.collected: list[str] = []
        self.outcomes: dict[str, str] = {}
        self.collection_errors: list[str] = []
        self.skipped_modules: list[str] = []

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        if report.failed:
            self.collection_errors.append(report.nodeid)
        elif report.skipped:
            self.skipped_modules.append(report.nodeid)

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        self.collected = [item.nodeid for item in session.items]

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if hasattr(report, "wasxfail"):
            outcome = "xfailed" if report.skipped else "passed"
        elif report.failed and report.when != "call":
            outcome = "error"
        else:
            outcome = report.outcome
        previous = self.outcomes.get(report.nodeid, "passed")
        self.outcomes[report.nodeid] = max(previous, outcome, key=SEVERITY.index)

    def pytest_sessionfinish(self) -> None:
        data = {
            "collected": self.collected,
            "outcomes": self.outcomes,
            "collection_errors": self.collection_errors,
            "skipped_modules": self.skipped_modules,
        }
        self.target.write_text(json.dumps(data), encoding="utf-8")


class FailedTestExcluder:
    def __init__(self, source: Path) -> None:
        data = json.loads(source.read_text(encoding="utf-8"))
        self.tests = {i for i, o in data["outcomes"].items() if o in ("failed", "error")}
        # The ID of a module is its path; "tests/test_a.py::TestX" is a class in it.
        self.modules = {i.partition("::")[0] for i in data["collection_errors"]}

    def pytest_ignore_collect(self, collection_path: Path, config: pytest.Config) -> bool | None:
        if not collection_path.is_relative_to(config.rootpath):
            return None
        path = collection_path.relative_to(config.rootpath).as_posix()
        return True if path in self.modules else None

    def pytest_collection_modifyitems(
        self, config: pytest.Config, items: list[pytest.Item]
    ) -> None:
        excluded = [item for item in items if item.nodeid in self.tests]
        if excluded:
            items[:] = [item for item in items if item.nodeid not in self.tests]
            config.hook.pytest_deselected(items=excluded)


def pytest_configure(config: pytest.Config) -> None:
    if target := os.environ.get("EVAL_OUTCOMES_FILE"):
        config.pluginmanager.register(OutcomeRecorder(Path(target)))
    if source := os.environ.get("EVAL_EXCLUDE_FILE"):
        config.pluginmanager.register(FailedTestExcluder(Path(source)))
