"""Unit test verifying that Semgrep rules successfully detect architectural violations."""

from __future__ import annotations

import json
import os
import shutil
import subprocess


def test_semgrep_detects_violations() -> None:
    """Run Semgrep against violating fixtures and assert rules find the violations."""
    # Ensure semgrep is installed in the test environment
    semgrep_path = shutil.which("semgrep")
    if not semgrep_path:
        # Fallback/skip if semgrep command is not on the PATH (e.g. running in minimal environment)
        # However, it should be installed via pip in the dev dependencies
        import sys
        semgrep_path = os.path.join(os.path.dirname(sys.executable), "semgrep")
        if not os.path.exists(semgrep_path) and not os.path.exists(semgrep_path + ".exe"):
            import pytest
            pytest.skip("semgrep CLI is not available in this test runner environment")

    # Run semgrep on the fixtures folder using our config
    cmd = [
        "semgrep",
        "--config=.semgrep/",
        "tests_fixtures/",
        "--json",
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )

    # Output might be on stdout
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError as e:
        # Debug helper
        print("STDOUT:", result.stdout)
        print("STDERR:", result.stderr)
        raise AssertionError("Semgrep did not return valid JSON output") from e

    results = report.get("results", [])

    # Find finding IDs
    finding_ids = [finding["check_id"] for finding in results]

    has_gateway_bypass = any("gateway-bypass" in fid for fid in finding_ids)
    has_no_business_logic = any(
        "no-business-logic-outside-policy-rules" in fid for fid in finding_ids
    )

    assert has_gateway_bypass, (
        f"Semgrep failed to catch gateway bypass. Findings found: {finding_ids}"
    )
    assert has_no_business_logic, (
        f"Semgrep failed to catch business logic violation. Findings found: {finding_ids}"
    )
