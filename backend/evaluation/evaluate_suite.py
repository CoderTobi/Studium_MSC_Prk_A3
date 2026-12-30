"""Measures the unit test suite that is currently in ``backend/tests``.

    uv run python evaluation/evaluate_suite.py --label A

Determines the number of tests, failed tests, line and branch coverage and the mutation
score, prints them and saves them to ``evaluation/results/suite-<label>.json``. The
definitions are in the README. Everything runs in a temporary copy, so the working tree
stays untouched and nothing is carried over from an earlier suite.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

EVALUATION_DIR = Path(__file__).resolve().parent
BACKEND_DIR = EVALUATION_DIR.parent
RESULTS_DIR = EVALUATION_DIR / "results"

# Only testable with a Firestore emulator, so it counts neither for coverage nor mutation.
EXCLUDED_SOURCES = ["*/repository.py"]

COVERAGE_CONFIG = f"""\
[run]
source_pkgs = shopping_list
branch = true
omit = {",".join(EXCLUDED_SOURCES)}
"""

MUTMUT_CONFIG = f"""
[tool.mutmut]
source_paths = ["src/"]
do_not_mutate = {json.dumps(EXCLUDED_SOURCES)}
"""


class EvaluationError(Exception):
    """The suite could not be measured, so there is no meaningful result."""


def prepare_workdir(workdir: Path) -> None:
    ignore = shutil.ignore_patterns("__pycache__")
    for name in ("src", "tests"):
        shutil.copytree(BACKEND_DIR / name, workdir / name, ignore=ignore)
    pyproject = (BACKEND_DIR / "pyproject.toml").read_text(encoding="utf-8")
    (workdir / "pyproject.toml").write_text(pyproject + MUTMUT_CONFIG, encoding="utf-8")
    (workdir / "eval.coveragerc").write_text(COVERAGE_CONFIG, encoding="utf-8")


def build_env(workdir: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "FIRESTORE_EMULATOR_HOST"}
    # The package is installed in editable mode; the copy must win over the original src/.
    env["PYTHONPATH"] = os.pathsep.join([str(workdir / "src"), str(EVALUATION_DIR)])
    env["PYTEST_PLUGINS"] = "pytest_plugin"
    return env | extra


def percent(part: int, total: int) -> float | None:
    return round(100 * part / total, 2) if total else None


def measure_tests(workdir: Path, outcomes_file: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Runs the suite once; returns the test counts and the coverage."""
    coverage_file = workdir / "coverage.json"
    command = [sys.executable, "-m", "pytest", "-q", "--rootdir=.", "--tb=short"]
    command += ["--continue-on-collection-errors", "--cov", "--cov-config=eval.coveragerc"]
    command += ["--cov-report=", f"--cov-report=json:{coverage_file}"]
    env = build_env(workdir, EVAL_OUTCOMES_FILE=str(outcomes_file))
    exit_code = subprocess.run(command, cwd=workdir, env=env).returncode
    # 0 = all passed, 1 = some failed (a result, not a problem of the measurement).
    if exit_code not in (0, 1) or not outcomes_file.exists():
        raise EvaluationError(f"pytest could not run the suite (exit code {exit_code})")
    if not coverage_file.exists():
        raise EvaluationError("no coverage data, the suite does not import shopping_list")

    data = json.loads(outcomes_file.read_text(encoding="utf-8"))
    if not data["collected"]:
        raise EvaluationError("pytest found no tests that can be run")
    counts = Counter(data["outcomes"].values())
    tests = {
        "total": len(data["collected"]),
        "passed": counts["passed"],
        "failed": counts["failed"],
        "errors": counts["error"],
        "skipped": counts["skipped"],
        "xfailed": counts["xfailed"],
        "modules_not_collected": data["collection_errors"],
        "modules_skipped": data["skipped_modules"],
        "failed_tests": sorted(i for i, o in data["outcomes"].items() if o in ("failed", "error")),
    }

    totals = json.loads(coverage_file.read_text(encoding="utf-8"))["totals"]
    coverage = {
        "line_percent": percent(totals["covered_lines"], totals["num_statements"]),
        "lines_covered": totals["covered_lines"],
        "lines_total": totals["num_statements"],
        "branch_percent": percent(totals["covered_branches"], totals["num_branches"]),
        "branches_covered": totals["covered_branches"],
        "branches_total": totals["num_branches"],
    }
    return tests, coverage


def measure_mutation(workdir: Path, outcomes_file: Path) -> dict[str, Any]:
    env = build_env(workdir, EVAL_EXCLUDE_FILE=str(outcomes_file))
    mutmut = [sys.executable, "-m", "mutmut"]
    started = time.monotonic()
    if code := subprocess.run([*mutmut, "run"], cwd=workdir, env=env).returncode:
        raise EvaluationError(f"mutmut failed (exit code {code}), see its output above")
    duration = time.monotonic() - started
    subprocess.run([*mutmut, "export-cicd-stats"], cwd=workdir, env=env, check=True)

    stats_file = workdir / "mutants" / "mutmut-cicd-stats.json"
    if not stats_file.exists():
        raise EvaluationError("mutmut created no mutants")
    stats = json.loads(stats_file.read_text(encoding="utf-8"))
    total = stats["total"]
    detected = stats["killed"] + stats["timeout"]
    decided = detected + stats["survived"] + stats["no_tests"]
    if decided != total:
        raise EvaluationError(f"{total - decided} of {total} mutants have no clear result: {stats}")
    return {
        "score_percent": percent(detected, total),
        "mutants_total": total,
        "killed": stats["killed"],
        "timeout": stats["timeout"],
        "survived": stats["survived"],
        "no_tests": stats["no_tests"],
        "duration_seconds": round(duration),
    }


def hash_python_files(directory: Path) -> str:
    """Independent of line endings, so it is the same on every checkout."""
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*.py")):
        digest.update(path.relative_to(directory).as_posix().encode() + b"\0")
        digest.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()[:16]


def git_commit() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=BACKEND_DIR, capture_output=True, text=True
        )
    except FileNotFoundError:
        return None
    return result.stdout.strip() or None


def print_summary(result: dict[str, Any]) -> None:
    tests, coverage, mutation = result["tests"], result["coverage"], result["mutation"]
    rows = [
        ("Tests", tests["total"]),
        ("  passed", tests["passed"]),
        ("  failed", tests["failed"]),
        ("  errors (setup/teardown)", tests["errors"]),
        ("  skipped", tests["skipped"]),
        ("  expected failures (xfail)", tests["xfailed"]),
        ("Test modules not collectable", len(tests["modules_not_collected"])),
        (
            "Line coverage",
            f"{coverage['line_percent']} % ({coverage['lines_covered']}/{coverage['lines_total']})",
        ),
        (
            "Branch coverage",
            f"{coverage['branch_percent']} % "
            f"({coverage['branches_covered']}/{coverage['branches_total']})",
        ),
    ]
    if mutation:
        detected = mutation["killed"] + mutation["timeout"]
        rows += [
            (
                "Mutation score",
                f"{mutation['score_percent']} % ({detected}/{mutation['mutants_total']})",
            ),
            ("  killed", mutation["killed"]),
            ("  timeout", mutation["timeout"]),
            ("  survived", mutation["survived"]),
            ("  not covered by any test", mutation["no_tests"]),
        ]
    print(f"\n=== Test suite {result['label']} ===")
    for name, value in rows:
        print(f"{name:<30}{value}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Measures the test suite in backend/tests.")
    parser.add_argument("--label", required=True, help="name of the suite, e.g. A or B")
    parser.add_argument(
        "--skip-mutation",
        action="store_true",
        help="only the fast metrics; prints them without saving a result file",
    )
    parser.add_argument(
        "--keep-workdir",
        action="store_true",
        help="keep the temporary copy, e.g. to look at the mutants with 'mutmut browse'",
    )
    args = parser.parse_args()
    if not re.fullmatch(r"[\w.-]+", args.label):
        parser.error("--label may only contain letters, digits, '_', '.' and '-'")
    return args


def main() -> int:
    args = parse_args()
    workdir = Path(tempfile.mkdtemp(prefix="evaluate-suite-")).resolve()
    try:
        prepare_workdir(workdir)
        outcomes_file = workdir / "outcomes.json"
        # Hash the copy: that is what gets measured, even if the tree changes meanwhile.
        result: dict[str, Any] = {
            "label": args.label,
            "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "git_commit": git_commit(),
            "src_hash": hash_python_files(workdir / "src"),
            "tests_hash": hash_python_files(workdir / "tests"),
            "python": sys.version.split()[0],
            "tools": {name: version(name) for name in ("pytest", "coverage", "mutmut")},
            "excluded_sources": EXCLUDED_SOURCES,
        }
        result["tests"], result["coverage"] = measure_tests(workdir, outcomes_file)
        result["mutation"] = None
        if not args.skip_mutation:
            result["mutation"] = measure_mutation(workdir, outcomes_file)
        print_summary(result)
        if not args.skip_mutation:
            RESULTS_DIR.mkdir(exist_ok=True)
            target = RESULTS_DIR / f"suite-{args.label}.json"
            target.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            print(f"\nSaved to {target}")
    except EvaluationError as error:
        print(f"\nERROR: {error}. No result was saved.", file=sys.stderr)
        return 1
    finally:
        if args.keep_workdir:
            print(f"Working copy: {workdir}")
        else:
            shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
