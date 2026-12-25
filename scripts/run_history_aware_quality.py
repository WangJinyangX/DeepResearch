"""Run the unchanged full quality suite with exact historical evidence isolated.

Current source and current review bindings are checked against the actual
Git checkout first. Only original historical proof records are materialized in
an ephemeral proof-only view of the same current Git source. No runtime build,
live business, model evaluation, or artifact promotion occurs in that view.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.check_codeql_results import reviewed_findings  # noqa: E402
from scripts.historical_evidence import project_history  # noqa: E402
from scripts.historical_evidence_view import historical_proof_view  # noqa: E402

CURRENT_REVIEW = ROOT / "deployment/security/codeql-reviewed-findings-20261225-source-maintenance-current.json"
ORIGINAL_PYTEST_ARGS = ("-q", "--tb=line")

# The current D source is copied from exact Git objects and fully checked.
# Historical-proof material must not be used as a Docker build context or
# transmitted as part of a test run. A real forbidden operation fails the test
# rather than being suppressed, skipped, or interpreted as success.
RUNNER = r"""
import ipaddress
import shlex
from pathlib import Path
import sys
import types

root = Path(sys.argv[1]).resolve()
# The proof view may contain bytes from a retired historical compiled cache.
# -X pycache_prefix isolates all cache lookup; -B disallows writing bytecode.
if (not sys.pycache_prefix or Path(sys.pycache_prefix).resolve().is_relative_to(root)):
    raise RuntimeError("Historical proof tests must isolate Python compiled-cache lookup")
sys.path[:0] = [str(root), str(root / "tests")]
package = types.ModuleType("scripts")
package.__path__ = [str(root / "scripts")]
sys.modules["scripts"] = package
from scripts import check_codeql_results, check_artifact_source_reuse
if not (Path(check_codeql_results.__file__).resolve().is_relative_to(root)
        and Path(check_artifact_source_reuse.__file__).resolve().is_relative_to(root)):
    raise RuntimeError("Quality tests must import the verified current source")

def audit(event, args):
    if event == "subprocess.Popen":
        command = args[1]
        # On Windows Popen's audit executable can be None and command can
        # be its quoted native command line. Do not lose the actual first
        # command token when applying the already required exclusions.
        if isinstance(command, str):
            try:
                command = shlex.split(command, posix=False)
            except ValueError as exc:
                raise RuntimeError("Unparseable subprocess command in the historical proof view") from exc
        if not isinstance(command, (list, tuple)) or not command:
            raise RuntimeError("Unknown subprocess command in the historical proof view")
        tokens = [str(value).strip('"').lower() for value in command]
        executable = Path(str(args[0] or tokens[0]).strip('"').replace("\\", "/")).name.lower()
        if not executable:
            raise RuntimeError("Unknown subprocess executable in the historical proof view")
        if executable in {"docker", "docker.exe", "podman", "podman.exe", "buildctl", "buildctl.exe"}:
            # Allow only the actual project's read-only Docker Compose JSON
            # configuration rendering forms. Tokens merely containing the
            # words compose/config cannot establish a read-only subcommand.
            compose_values = {"--env-file", "--project-directory", "-f", "-p", "--profile"}
            command_name = Path(tokens[0].replace("\\", "/")).name.lower()
            valid = executable in {"docker", "docker.exe"} and command_name in {"docker", "docker.exe"} and tokens[1:2] == ["compose"]
            i = 2
            while valid and i < len(tokens) and tokens[i] != "config":
                if (tokens[i] not in compose_values or i + 1 >= len(tokens)
                        or not tokens[i + 1] or tokens[i + 1].startswith("-")):
                    valid = False
                    break
                i += 2
            if not valid or tokens[i:] != ["config", "--format", "json"]:
                raise RuntimeError("An actual runtime/build operation is forbidden in the historical proof view")
        elif executable in {"curl", "curl.exe", "wget", "wget.exe"}:
            raise RuntimeError("External transfer is forbidden in the historical proof view")
    elif event == "socket.connect" and len(args) > 1:
        address = args[1]
        if isinstance(address, tuple) and isinstance(address[0], str):
            try:
                local = ipaddress.ip_address(address[0]).is_loopback
            except ValueError:
                local = address[0].lower() == "localhost"
            if not local:
                raise RuntimeError("External network is forbidden in the historical proof view")

sys.addaudithook(audit)
import pytest
from scripts.current_historical_profiles import quality_test_proof_context
with quality_test_proof_context(Path(sys.argv[2]), root, Path(sys.argv[3])):
    raise SystemExit(pytest.main(list(sys.argv[4:])))
"""

# Only progress, test identifiers and numeric suite outcomes escape the
# historical proof view. An original failure retains its exact exit code
# and failing test identifier, but not raw historical review contents.
PROGRESS = re.compile(r"^[.FEesxXwW ]+(?:\[\s*\d+%\])?$")
TEST_RESULT = re.compile(r"^(FAILED|ERROR|SKIPPED|XFAIL|XPASS)\s+(tests/[^\s]+(?:::[^\s]+)*)")
OUTCOME = re.compile(
    r"^(?:=+\s*)?(?:\d+\s+(?:passed|failed|errors?|skipped|xfailed|xpassed|"
    r"warnings?|deselected|subtests passed|subtests failed)(?:,\s*)?)+"
    r"(?:\s+in\s+\d+(?:\.\d+)?s(?:\s+\([^)]*\))?)?(?:\s*=+)?$"
)


def public_test_status(raw):
    line = raw.decode("utf-8", errors="replace").strip()
    if PROGRESS.fullmatch(line) or OUTCOME.fullmatch(line):
        return line
    match = TEST_RESULT.match(line)
    if match:
        test_id = match.group(2)
        # Parameter IDs may themselves contain evidence values; retain only
        # the stable module/test identifier before any parameter suffix.
        return f"{match.group(1)} {test_id.split('[', 1)[0]}"
    return None


def run_quality():
    history = project_history(ROOT)
    # This is a current-source proof check, not the current CodeQL SARIF gate.
    # Real source-analysis and bootstrap scans remain separate required jobs.
    if reviewed_findings([], CURRENT_REVIEW, ROOT, history=history) != ([], []):
        raise ValueError("Current exact source/evidence review bindings differ")
    expected = {path: entry.original_sha256 for path, entry in history.entries.items() if entry.historical}
    with historical_proof_view(history, expected) as proof:
        print(
            f"Verified current source files: {proof.verified_current_source_files}; "
            f"exact original historical proofs: {len(proof.recovered_historical_proofs)}",
            flush=True,
        )
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        # Keep the same installed, frozen project dependencies and the entire
        # original pytest discovery scope. No filters, retries or skips.
        # Test-created historical fixtures are also scoped to an independently
        # owned temporary directory that is removed after the test run.
        with tempfile.TemporaryDirectory(prefix="deepresearch-quality-test-only-") as temp:
            basetemp = Path(temp) / "pytest"
            _root = Path(temp).resolve()
            if _root.is_relative_to(ROOT) or _root.is_relative_to(proof.root):
                raise ValueError("Quality-test temporary directory must be outside actual source and proof view")
            process = subprocess.Popen(
                [sys.executable, "-I", "-B", "-X", f"pycache_prefix={_root / 'cache'}",
                 "-c", RUNNER, str(proof.root), str(ROOT), str(_root),
                 *ORIGINAL_PYTEST_ARGS, "--basetemp", str(basetemp)],
                cwd=proof.root,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            try:
                for raw in process.stdout:
                    status = public_test_status(raw)
                    if status:
                        print(status, flush=True)
                result = process.wait()
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                process.stdout.close()
    print(f"Original full pytest exit code: {result}", flush=True)
    return result


if __name__ == "__main__":
    raise SystemExit(run_quality())
