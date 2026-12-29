#!/usr/bin/env python3
"""A stand-in for `bwrap` and `sandbox-exec`, for the suites of `fleet-repo update` where neither starts,
such as inside a sandbox. It CONTAINS NOTHING: it runs the command it was given, in bwrap's `--chdir`
folder. With CONTAIN_LOG set, it adds one JSON line per call: its arguments, each `--bind-fd` as
(destination, the folder the descriptor holds), the folder the command starts in, its PATH and SHELL, and the
names of the variables it has that make a shell read a file.

install(folder) puts it into FOLDER under the tool's name. real_fails() says why the real one cannot start."""
import json
import os
import subprocess
import sys

TOOL = "sandbox-exec" if sys.platform == "darwin" else "bwrap"


def real_fails():
    """Why the real containment tool cannot start here, or "" when it can."""
    args = ["-p", "(version 1)(allow default)"] if sys.platform == "darwin" else ["--ro-bind", "/", "/", "--"]
    try:
        p = subprocess.run([TOOL] + args + ["true"], capture_output=True, text=True, timeout=60)
    except OSError as e:
        return "%s: %s" % (TOOL, e.strerror)
    return "" if p.returncode == 0 else (p.stderr.strip().split("\n")[0] or "exit %d" % p.returncode)


def install(folder):
    with open(__file__) as src:
        text = src.read().replace("#!/usr/bin/env python3", "#!" + sys.executable, 1)
    path = os.path.join(folder, TOOL)
    with open(path, "w") as fh:
        fh.write(text)
    os.chmod(path, 0o755)


def main(argv):
    rest, binds = list(argv), []
    if os.path.basename(sys.argv[0]) == "sandbox-exec":
        while rest and rest[0] in ("-p", "-D", "-f"):
            del rest[:2]
    else:
        at = rest.index("--")
        for i, word in enumerate(rest[:at]):
            if word == "--bind-fd":
                binds.append((rest[i + 2], os.readlink("/proc/self/fd/%s" % rest[i + 1])))
            if word == "--chdir":
                os.chdir(rest[i + 1])
        rest = rest[at + 1:]
    log = os.environ.get("CONTAIN_LOG")
    if log:
        with open(log, "a") as fh:
            fh.write(json.dumps({"argv": argv, "command": rest, "binds": binds, "cwd": os.getcwd(),
                                 "path": os.environ.get("PATH"), "shell": os.environ.get("SHELL"),
                                 "startup": [n for n in ("ZDOTDIR", "ENV", "BASH_ENV") if n in os.environ]}) + "\n")
    sys.stdout.flush()
    os.execvp(rest[0], rest)


if __name__ == "__main__":
    main(sys.argv[1:])
