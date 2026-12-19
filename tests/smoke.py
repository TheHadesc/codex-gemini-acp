"""Opt-in live smoke test. Requires a signed-in Antigravity CLI."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile


ASK = Path(__file__).resolve().parents[1] / "gemini-acp/scripts/ask.py"


def run(*args):
    return subprocess.run(
        [sys.executable, str(ASK), *args, "--timeout", "60"],
        capture_output=True, encoding="utf-8",
    )


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    quotas = subprocess.run([sys.executable, str(ASK), "--usage"],
                            capture_output=True, encoding="utf-8", check=True)
    groups = json.loads(quotas.stdout)["groups"]
    assert groups and all(group["buckets"] for group in groups)
    assert all({"weekly", "5h"} <= {bucket["window"] for bucket in group["buckets"]}
               for group in groups)
    snapshot = root / "snapshot"
    snapshot.mkdir()
    source = snapshot / "calc.py"
    original = "def multiply(a, b):\n    return a + b\n"
    source.write_text(original, encoding="utf-8")
    report = root / "review.json"
    result = run("sonnet", "--review", "--workspace", str(snapshot),
                 "--report", str(report),
                 f"Use read_file directly on {source}. Review multiply for bugs.")
    assert result.returncode == 0, result.stderr
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["stop_reason"] == "end_turn"
    assert data["worker_summary"]["findings"]
    assert source.read_text(encoding="utf-8") == original

    cancel = root / "cancel"
    report = root / "cancel.json"
    with subprocess.Popen(
        [sys.executable, str(ASK), "neon", "--cancel-file", str(cancel),
         "--report", str(report), "Write a 3000 word essay.", "--timeout", "60"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
    ) as process:
        first = process.stderr.readline()
        assert first.startswith("gemini-4-neon-medium "), first
        session = first.split()[-1]
        cancel.touch()
        process.communicate(timeout=65)
    data = json.loads(report.read_text(encoding="utf-8"))
    assert process.returncode != 0 and data["stop_reason"] == "cancelled", data
    assert data["cancellation_requested"]

    report = root / "resume.json"
    result = run("neon", "--recover", str(root / "cancel.json"), "--report", str(report),
                 "Ignore the essay. Reply only STEERED.")
    assert result.returncode == 0, result.stderr
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["session_id"] == session and data["reply"].strip() == "STEERED", data

print("Quota, review, cancellation, report recovery and JSON reports passed.")
