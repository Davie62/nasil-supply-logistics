"""Run the full OSV audit. Allow one time-limited, unused Pillow feature only."""
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPIRES = datetime.fromisoformat("2027-01-09T22:00:00+03:00")
ADVISORY = "CVE-2026-137940"
ALIAS = "GHSA-rr9w-vmjp-9cg9"


def uses_feature(source):
    # Include ordinary, aliased, native and literal dynamic imports.
    return bool(re.search(r"\b(?:image" r"math|_imaging" r"math)\b|from\s+PIL\s+import\s+\*", source, re.I))


def check_sources():
    paths = subprocess.check_output(["git", "ls-files", "-z", "--", "*.py", "*.pyi"], cwd=ROOT)
    if not paths:
        raise RuntimeError("No Python sources found")
    return any(uses_feature((ROOT / path.decode()).read_text(encoding="utf-8-sig"))
               for path in paths.split(b"\0") if path)


def evaluate(report, status, now, feature_used):
    deps = report["dependencies"]
    if not deps or status not in (0, 1) or not any(d["name"].lower() == "pillow" for d in deps):
        raise RuntimeError("Incomplete dependency audit")
    failed = False
    findings = 0
    for dep in deps:
        if dep.get("skip_reason"):
            raise RuntimeError("Dependency skipped by auditor")
        for vuln in dep["vulns"]:
            findings += 1
            ids = {vuln["id"], *vuln.get("aliases", [])}
            fixes = vuln["fix_versions"]
            if (dep["name"].lower() == "pillow" and dep["version"] == "13.0.0"
                    and vuln["id"] in {ADVISORY, ALIAS} and not ids - {ADVISORY, ALIAS}
                    and fixes == [] and now < EXPIRES and not feature_used):
                print(f"::warning::Pillow 13.0.0 {ADVISORY} remains unresolved. "
                      f"Temporary unused-feature exception expires {EXPIRES.isoformat()}.")
            else:
                failed = True
                print(dep["name"], dep["version"], vuln["id"], "fixes:", fixes or "none")
    if bool(status) != bool(findings):
        raise RuntimeError("Audit output and exit code disagree")
    print(f"Audited {len(deps)} packages, {findings} findings.")
    return int(failed)


def main():
    result = subprocess.run(
        [sys.executable, "-m", "pip_audit", "--vulnerability-service", "osv", "--timeout", "60",
         "--strict", "--format", "json", "--progress-spinner", "off"],
        stdout=subprocess.PIPE, check=False,
    )
    return evaluate(json.loads(result.stdout), result.returncode, datetime.now(timezone.utc), check_sources())


if __name__ == "__main__":
    sys.exit(main())
