#!/usr/bin/env -S uv run --script
# run-all: serial
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""A timing bound for `sandbox-grants check`: a glob that matches tens of thousands of entries on the disk
finishes within a stated time, because the walk stops at a cap and the pattern then counts as reaching every
kept-out path under its literal prefix. Serial, since it asserts on wall-clock time.

Run: python3 tests/apply-suites.py run test-sandbox-grants-wide-glob.py"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
TOOL = REPO / source_path("private_dot_local") / "bin" / "executable_sandbox-grants"
BOUND = 15  # seconds; the capped walk takes well under one on a laptop, the uncapped one about a minute


def test_a_glob_with_forty_thousand_matches_finishes_within_the_bound_and_says_it_was_too_wide(tmp_path):
    home = tmp_path / "home"
    (home / ".local/state/a").mkdir(parents=True)
    for i in range(200):
        d = home / "d" / ("p%03d" % i)
        d.mkdir(parents=True)
        for j in range(200):
            (d / ("f%03d" % j)).touch()
    grants = [{"tool": "a", "kind": "write", "value": "~/.local/state/a", "reason": "planted", "inSession": True},
              {"tool": "k", "kind": "write", "value": "~/d/k", "reason": "planted", "inSession": False, "keptOut": True}]
    (tmp_path / "grants.json").write_text(json.dumps(grants))
    (tmp_path / "settings.json").write_text(json.dumps({
        "sandbox": {"enabled": True, "filesystem": {"allowWrite": ["~/.local/state/a"]}},
        "permissions": {"allow": ["Edit(~/d/*/*)"]}}))
    (tmp_path / "managed").mkdir()
    (tmp_path / "mounts").write_text("")
    env = {**os.environ, "HOME": str(home), "FLEET_RECORD": str(tmp_path / "no-record.yaml"),
           "FLEET_DEVEL_ROOT": str(tmp_path), "FLEET_ROOT": str(tmp_path), "FLEET_MOUNT_TABLES": str(tmp_path / "mounts")}
    env.pop("SANDBOX_GRANTS_FILE", None)
    start = time.monotonic()
    p = subprocess.run([sys.executable, str(TOOL), "check", "--grants", str(tmp_path / "grants.json"), "--settings",
                        str(tmp_path / "settings.json"), "--managed-dir", str(tmp_path / "managed")],
                       env=env, capture_output=True, text=True, timeout=BOUND * 8)
    took = time.monotonic() - start
    assert took < BOUND, "took %.1f s, over the %d s bound" % (took, BOUND)
    assert p.returncode == 1 and "EXPOSED  ~/d/k (k)" in p.stdout, p.stdout + p.stderr
    assert "too wide to expand" in p.stdout, p.stdout


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
