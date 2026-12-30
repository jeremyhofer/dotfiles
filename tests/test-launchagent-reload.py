#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Every base LaunchAgent has a reload path: an apply that changes its plist reloads it.

Run: python3 tests/apply-suites.py run suite-launchagent-reload
 or: uv run --script tests/test-launchagent-reload.py [-k <pattern>]

launchd keeps running the definition it read when an agent was loaded, so a plist the apply
rewrites changes nothing until the agent is booted out and bootstrapped again. Four apply scripts do
that: run_onchange_after_load-disk-audit-agent.sh.tmpl,
run_onchange_after_load-machine-snapshot-agent.sh.tmpl and
run_onchange_after_load-nightly-audit-agent.sh.tmpl (the agents the base loads itself), and
run_onchange_after_reload-launchagents.sh.tmpl (the agents a machine's owner loads once). chezmoi
re-runs a run_onchange script only when its rendered text changes, so each must carry the hash of
the plist it reloads, and of the plist as RENDERED: a hash of the template source misses a change
of data alone, such as switching miseActive on, which is the change that first left an agent stale.

What is held, per agent under home/private_Library/LaunchAgents: exactly one loader script hashes its
plist with includeTemplate and names its Label outside a comment. And, rendered for macOS by
chezmoi, each loader's text changes when miseActive changes and is empty on Linux.
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from source_copy import chezmoi_source  # noqa: E402  (a placeholder-free copy for chezmoi's --source)
from source_dir import source_path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
AGENT_DIR = ROOT / source_path("private_Library") / "LaunchAgents"
LOADERS = [ROOT / source_path("run_onchange_after_load-disk-audit-agent.sh.tmpl"),
           ROOT / source_path("run_onchange_after_load-machine-snapshot-agent.sh.tmpl"),
           ROOT / source_path("run_onchange_after_load-nightly-audit-agent.sh.tmpl"),
           ROOT / source_path("run_onchange_after_reload-launchagents.sh.tmpl")]
CHEZMOI = shutil.which("chezmoi")


def agents():
    found = sorted(AGENT_DIR.glob("*.plist.tmpl"))
    assert found, "no LaunchAgents found, so these checks would see nothing"
    return found


def label_of(source: Path) -> str:
    m = re.search(r"<key>Label</key>\s*<string>([^<]+)</string>", source.read_text())
    assert m, "%s has no literal Label" % source.name
    return m.group(1)


def code_lines(text: str) -> str:
    """The script's lines that are not comments: a label named only in a comment reloads nothing."""
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))


def covers(loader: Path, agent: Path) -> bool:
    text = loader.read_text()
    hashed = re.search(r'includeTemplate\s+"private_Library/LaunchAgents/%s"\s+\.\s*\|\s*sha256sum'
                       % re.escape(agent.name), text)
    return bool(hashed) and label_of(agent) in code_lines(text)


@pytest.mark.parametrize("agent", agents(), ids=lambda p: p.name)
def test_every_agent_has_exactly_one_reload_path(agent):
    by = [loader.name for loader in LOADERS if covers(loader, agent)]
    assert len(by) == 1, (
        "%s (%s) must be reloaded by exactly one loader, which hashes its rendered plist "
        "(includeTemplate ... . | sha256sum) and names its label outside a comment; found %s"
        % (agent.name, label_of(agent), by or "none"))


# --- rendered by chezmoi ---------------------------------------------------------------------------

needs_chezmoi = pytest.mark.skipif(CHEZMOI is None, reason="chezmoi not installed")
FLAGS = {"on": "    miseActive = true\n", "off": "    miseActive = false\n"}


def render(tmp: Path, source: Path, os_name: str, flag: str) -> str:
    cfg = tmp / ("c-%s.toml" % flag)
    cfg.write_text('[data]\n    domain = "personal"\n    overlayRepo = ""\n    dpi = "120"\n'
                   + FLAGS[flag])
    out = subprocess.run([CHEZMOI, "--config", str(cfg), "--source", str(chezmoi_source(ROOT, __file__)),
                          "--refresh-externals=never", "--persistent-state", str(tmp / "s.db"),
                          "--override-data", '{"chezmoi":{"os":"%s"}}' % os_name,
                          "execute-template"],
                         input=source.read_text(), capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return out.stdout


@needs_chezmoi
@pytest.mark.parametrize("loader", LOADERS, ids=lambda p: p.name)
def test_a_loader_reruns_when_only_the_data_changes(tmp_path, loader):
    on, off = render(tmp_path, loader, "darwin", "on"), render(tmp_path, loader, "darwin", "off")
    assert on.startswith("#!/bin/sh"), on[:200]
    # Chosen by the label alone, not by covers(): a loader hashing the unrendered source must fail
    # here rather than select no agent and skip.
    code = code_lines(loader.read_text())
    mise_agents = [a for a in agents() if label_of(a) in code and "miseActive" in a.read_text()]
    if mise_agents:
        assert on != off, "%s renders the same with miseActive on and off" % loader.name
    else:
        pytest.skip("%s reloads no agent whose plist depends on miseActive" % loader.name)


@needs_chezmoi
@pytest.mark.parametrize("loader", LOADERS, ids=lambda p: p.name)
def test_a_loader_is_empty_on_linux(tmp_path, loader):
    assert render(tmp_path, loader, "linux", "on").strip() == ""


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
