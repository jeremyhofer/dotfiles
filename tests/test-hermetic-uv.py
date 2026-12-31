#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for the base's own gates running uv offline, and for the step that fills uv's cache.

Run: python3 tests/apply-suites.py run suite-hermetic-uv
 or: uv run --script tests/test-hermetic-uv.py [-k <pattern>]

What is held: tests/apply-suites.py's Nx environment, which every run of the suites goes through
(the apply, the commit gate, the landing gate), gives every suite UV_OFFLINE=1 unless the caller set
UV_OFFLINE, whatever its value. tests/seed-uv-cache.py, the one step that may reach a registry, lists
exactly the `uv run --script` files under tests/ and home/private_dot_local/bin/ (by the first line),
syncs each through uv offline first and, only where the cache lacks a package, again with UV_OFFLINE
removed from its environment, names every file that failed and exits 1 after trying them all. That each mode of apply-suites.py hands Nx this environment, and that a
uv-script suite failing on a cache miss gets a line naming the seed command, is held end to end in
tests/test-apply-suites.py.

No test reaches the network: uv is a stand-in that records how it was called.
"""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from source_dir import source_path  # noqa: E402

SEED = HERE / "seed-uv-cache.py"
UVSH = "#!/usr/bin/env -S uv run --script\n"

@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


class Rig:
    """A stand-in uv first on PATH."""

    def __init__(self, root: Path):
        self.root = root
        self.bin = root / "bin"
        self.bin.mkdir()
        self.uvlog = root / "uv.log"
        # `uv sync [--offline] --script FILE`: records its arguments and UV_OFFLINE. Fails for a file
        # marked `# syncfail`, and, with --offline, for one marked `# uncached` (as real uv does
        # for a package its cache lacks).
        uv = self.bin / "uv"
        uv.write_text(f"""#!/bin/sh
for f; do :; done
echo "$* UV_OFFLINE=${{UV_OFFLINE-unset}}" >> {self.uvlog}
grep -q '^# syncfail' "$f" && {{ echo "sync failed for $f" >&2; exit 1; }}
case " $* " in *" --offline "*)
  grep -q '^# uncached' "$f" && {{ echo "not in the cache: $f" >&2; exit 1; }};;
esac
exit 0
""")
        uv.chmod(0o755)

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items() if k != "UV_OFFLINE"}
        env["PATH"] = f"{self.bin}{os.pathsep}{env['PATH']}"
        env["TMPDIR"] = str(self.root)
        env.update(extra)
        return env


# --- the default ----------------------------------------------------------------------------------

def test_apply_suites_gives_nx_offline_uv_unless_the_caller_chose():
    spec = importlib.util.spec_from_file_location("apply_suites", HERE / "apply-suites.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.nx_env({"PATH": "/bin"})["UV_OFFLINE"] == "1"
    assert mod.nx_env({"PATH": "/bin", "UV_OFFLINE": "0"})["UV_OFFLINE"] == "0"
    assert mod.nx_env({"PATH": "/bin", "UV_OFFLINE": "false"})["UV_OFFLINE"] == "false"


# --- the seed step --------------------------------------------------------------------------------

def seed_root(tmp_path):
    root = tmp_path / "src"
    (root / "tests").mkdir(parents=True)
    (root / source_path("private_dot_local/bin")).mkdir(parents=True)
    return root


def seed(rig, root, *args, **extra):
    return subprocess.run([sys.executable, str(SEED), "--root", str(root), *args],
                          env=rig.env(**extra), capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=60)


def test_seed_lists_exactly_the_uv_script_files(rig, tmp_path):
    root = seed_root(tmp_path)
    (root / "tests" / "test-a.py").write_text(UVSH + "# /// script\n# ///\n")
    (root / "tests" / "test-b.sh").write_text("#!/bin/sh\n# uv run --script is only text here\n")
    (root / "tests" / "helper.py").write_text("#!/usr/bin/env python3\nprint(1)\n")
    (root / source_path("private_dot_local/bin") / "executable_tool").write_text(UVSH)
    (root / source_path("private_dot_local/bin") / "executable_plain").write_text("#!/usr/bin/env python3\n")
    r = seed(rig, root, "--list")
    assert r.returncode == 0, r.stderr
    assert sorted(r.stdout.splitlines()) == [source_path("private_dot_local/bin/executable_tool"), "tests/test-a.py"]
    # Plant one more uv-script file: listed. Plant a non-uv script: not listed.
    (root / "tests" / "test-new.py").write_text(UVSH)
    (root / "tests" / "other.py").write_text("#!/usr/bin/env python3\n")
    again = seed(rig, root, "--list").stdout.splitlines()
    assert "tests/test-new.py" in again and "tests/other.py" not in again


def calls_for(rig, path):
    return [c for c in rig.uvlog.read_text().splitlines() if c.split()[-2] == str(path)]


def test_seed_syncs_an_uncached_file_with_the_network_allowed(rig, tmp_path):
    root = seed_root(tmp_path)
    a = root / "tests" / "test-a.py"
    tool = root / source_path("private_dot_local/bin") / "executable_tool"
    a.write_text(UVSH + "# uncached\n")
    tool.write_text(UVSH + "# uncached\n")
    r = seed(rig, root, UV_OFFLINE="1")
    assert r.returncode == 0, r.stderr
    for f in (a, tool):
        assert calls_for(rig, f) == [f"sync --offline --script {f} UV_OFFLINE=unset",
                                     f"sync --script {f} UV_OFFLINE=unset"], rig.uvlog.read_text()


def test_seed_leaves_the_network_alone_for_a_file_the_cache_already_holds(rig, tmp_path):
    # A sandboxed session has no registry: each networked sync there retries for about 10 s, so a
    # seed that always reached the network cost minutes even with every package cached.
    root = seed_root(tmp_path)
    a = root / "tests" / "test-a.py"
    b = root / "tests" / "test-b.py"
    a.write_text(UVSH)
    b.write_text(UVSH + "# uncached\n")
    r = seed(rig, root)
    assert r.returncode == 0, r.stderr
    assert calls_for(rig, a) == [f"sync --offline --script {a} UV_OFFLINE=unset"]
    assert len(calls_for(rig, b)) == 2
    assert "1 already cached, 1 seeded" in r.stderr


def test_seed_tries_every_file_and_names_the_failures(rig, tmp_path):
    root = seed_root(tmp_path)
    (root / "tests" / "test-a.py").write_text(UVSH + "# syncfail\n")
    (root / "tests" / "test-b.py").write_text(UVSH)
    r = seed(rig, root)
    assert r.returncode == 1
    assert "test-a.py" in r.stderr
    assert len(calls_for(rig, root / "tests" / "test-a.py")) == 2   # offline, then the network
    assert len(calls_for(rig, root / "tests" / "test-b.py")) == 1   # still tried


def test_seed_without_uv_is_a_usage_error(rig, tmp_path):
    root = seed_root(tmp_path)
    (root / "tests" / "test-a.py").write_text(UVSH)
    (rig.bin / "uv").unlink()
    # The seed step loads source_dir. Without the last name it reads the bytecode that a run by hand left in tests/.
    env = {"PATH": str(rig.bin), "HOME": str(tmp_path),
           **{k: os.environ[k] for k in ("PYTHONPYCACHEPREFIX",) if k in os.environ}}
    r = subprocess.run([sys.executable, str(SEED), "--root", str(root)], env=env,
                       capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    assert r.returncode == 2 and "uv is not installed" in r.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
