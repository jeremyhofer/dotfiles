#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for run_onchange_after_start-user-timers.sh.tmpl, which loads and starts the base's daily
systemd user timers after an apply.

The template is rendered by chezmoi (as test-launchagent-reload.py does) and the result run with a
stub `systemctl` first on PATH, which records each call and answers `is-enabled` from a list the test
sets. A structural test holds the script to the tree: every timer the base enables by a link in
timers.target.wants must be named in it, so a new daily timer cannot be deployed without being
loaded."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCRIPT = ROOT / source_path("run_onchange_after_start-user-timers.sh.tmpl")
WANTS = ROOT / source_path("dot_config") / "systemd" / "user" / "timers.target.wants"
CHEZMOI = shutil.which("chezmoi")
needs_chezmoi = pytest.mark.skipif(CHEZMOI is None, reason="chezmoi not installed")

STUB = f"""#!{sys.executable}
import os, sys
open(os.environ["STUB_LOG"], "a").write(" ".join(sys.argv[1:]) + "\\n")
args = sys.argv[1:]
if "daemon-reload" in args:
    sys.exit(int(os.environ.get("STUB_RELOAD_RC", "0")))
if "is-enabled" in args:
    sys.exit(0 if args[-1] in os.environ.get("STUB_ENABLED", "").split() else 1)
sys.exit(0)
"""


def render(tmp: Path, os_name: str) -> str:
    cfg = tmp / "c.toml"
    cfg.write_text('[data]\n    domain = "personal"\n    overlayRepo = ""\n    dpi = "120"\n')
    out = subprocess.run([CHEZMOI, "--config", str(cfg), "--source", str(chezmoi_source(ROOT, __file__)),
                          "--refresh-externals=never", "--persistent-state", str(tmp / "s.db"),
                          "--override-data", '{"chezmoi":{"os":"%s"}}' % os_name,
                          "execute-template"],
                         input=SCRIPT.read_text(), capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return out.stdout


def run(tmp: Path, enabled: str, reload_rc: int = 0):
    script = tmp / "start.sh"
    script.write_text(render(tmp, "linux"))
    bindir = tmp / "bin"
    bindir.mkdir(exist_ok=True)
    stub = bindir / "systemctl"
    stub.write_text(STUB)
    stub.chmod(0o755)
    log = tmp / "calls.log"
    if log.exists():
        log.unlink()
    env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", STUB_LOG=str(log),
               STUB_ENABLED=enabled, STUB_RELOAD_RC=str(reload_rc))
    r = subprocess.run(["sh", str(script)], capture_output=True, text=True, env=env)
    calls = log.read_text().splitlines() if log.exists() else []
    return r, calls


@needs_chezmoi
def test_it_renders_nothing_on_macos(tmp_path):
    assert render(tmp_path, "darwin").strip() == ""


@needs_chezmoi
def test_it_reloads_then_starts_only_the_enabled_timers(tmp_path):
    r, calls = run(tmp_path, "disk-audit.timer")
    assert r.returncode == 0, r.stderr
    reload = calls.index("--user daemon-reload")
    starts = [c for c in calls if c.startswith("--user start")]
    assert starts == ["--user start disk-audit.timer"]
    assert calls.index(starts[0]) > reload


@needs_chezmoi
def test_a_retired_timer_is_stopped_before_the_reload_and_reset_after_it(tmp_path):
    # Reloading first fails a loaded timer whose unit to trigger is gone ("Unit to trigger
    # vanished"), and a stop then leaves it loaded as a failed unit (measured 2026-12-07 20:17).
    # Stopped first, it is unloaded by the reload; reset-failed clears one an earlier apply failed.
    r, calls = run(tmp_path, "")
    assert r.returncode == 0, r.stderr
    reload = calls.index("--user daemon-reload")
    assert calls.index("--user stop scratch-expiring.timer") < reload
    assert calls.index("--user reset-failed scratch-expiring.timer") > reload
    assert not [c for c in calls if c.startswith("--user start scratch-expiring")]


@needs_chezmoi
def test_an_unreachable_manager_starts_nothing_and_does_not_fail_the_apply(tmp_path):
    r, calls = run(tmp_path, "disk-audit.timer", reload_rc=1)
    assert r.returncode == 0
    assert "not reachable" in r.stdout
    assert calls[-1] == "--user daemon-reload"
    assert not [c for c in calls if c.startswith(("--user start", "--user reset-failed"))]


def test_every_timer_the_base_links_is_named_in_the_script():
    text = SCRIPT.read_text()
    loop = re.search(r"^for timer in (.*); do$", text, re.M)
    assert loop, "the script's timer loop was not found"
    named = set(loop.group(1).split())
    linked = {p.name.removeprefix("symlink_") for p in WANTS.iterdir()}
    assert linked <= named, f"linked but not started by the script: {sorted(linked - named)}"
    for timer in named:
        unit = timer.removesuffix(".timer")
        assert f'include "dot_config/systemd/user/{unit}.timer"' in text, f"{unit}: no hash line"


def test_every_retired_timer_is_unlinked_and_removed_by_chezmoiremove():
    text = SCRIPT.read_text()
    loops = re.findall(r"^for retired in (.*); do$", text, re.M)
    assert len(loops) == 2, "the script's two retired-timer loops (stop, reset-failed) were not found"
    stopped, reset = (set(names.split()) for names in loops)
    assert stopped == reset, f"stopped but not reset, or reset but not stopped: {sorted(stopped ^ reset)}"
    retired = stopped
    linked = {p.name.removeprefix("symlink_") for p in WANTS.iterdir()}
    assert not retired & linked, f"retired but still linked: {sorted(retired & linked)}"
    removed = (ROOT / source_path(".chezmoiremove")).read_text().splitlines()
    for timer in retired:
        for target in (f".config/systemd/user/{timer}",
                       f".config/systemd/user/timers.target.wants/{timer}"):
            assert target in removed, f".chezmoiremove does not remove {target}"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
