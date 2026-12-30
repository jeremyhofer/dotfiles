#!/usr/bin/env python3
"""Write the Vale rule `UsSpelling` from the word list `us-spelling-lint` enforces.

Run, from the repository root:

    python3 tools/vale/gen-us-spelling.py             write the rule into the styles directory
    python3 tools/vale/gen-us-spelling.py --output -  print it instead
    python3 tools/vale/gen-us-spelling.py --output FILE

WHAT IT BUILDS. One Vale `substitution` rule: each British spelling is a key, its American form
the value. The list is the one `us-spelling-lint` passes to codespell:

    codespell's builtin `en-GB_to_en-US` dictionary
    + the tool's EXTRA_DICTIONARY (forms the builtin lacks; an extra entry wins over the builtin's)
    - the tool's DEFAULT_ALLOW (forms American English also uses, such as `cancelled`).

The tool's two constants are read by loading the deployed tool's source as a module, never copied
here, so a change to either reaches the rule at the next run. The tool's command line is not used.

WHERE CODESPELL'S DICTIONARY IS. It is a data file inside the `codespell_lib` package. On macOS
under Homebrew, `codespell` lives in its own virtualenv, and the system Python cannot import
`codespell_lib`. So the script resolves `codespell` on PATH, reads the interpreter named in its
first line, and asks that interpreter where `codespell_lib` is.

THE HEADER of the output says the file is generated, names this command, and records the version of
codespell the dictionary came from (`codespell --version`). The output is sorted and has one fixed
shape, so the same inputs give the same bytes.

Exit: 0 written, 2 an error (codespell missing, no dictionary found, an entry the rule cannot hold).
"""
from __future__ import annotations  # Python 3.9 runs this: no bare `X | Y` annotations otherwise

import argparse
import importlib.machinery
import importlib.util
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
TOOL = ROOT / "home" / "private_dot_local" / "bin" / "executable_us-spelling-lint"
RULE = ROOT / "home" / "dot_config" / "writing-standard" / "styles" / "Writing" / "UsSpelling.yml"
COMMAND = "python3 tools/vale/gen-us-spelling.py"
DICTIONARY = "dictionary_en-GB_to_en-US.txt"
VERSION_MARK = "# codespell-version: "
WORD = re.compile(r"^[a-z]+$")

# Proof cases the generated rule carries. The generator checks that each is true of the list it
# built, so a rule never ships a case that cannot pass. BRITISH is one entry of the builtin
# dictionary; EXTRA is one entry of the tool's extra dictionary.
PROOF_BRITISH = ("colour", "color")
PROOF_EXTRA = ("whilst", "while")


class Fail(Exception):
    """An error that ends the run with exit 2."""


def load_tool(path: Path = TOOL):
    """The deployed tool's source as a module. It has no `.py` suffix, so it loads by loader.
    Bytecode is not written, so no `__pycache__` lands beside the tool in the source tree."""
    loader = importlib.machinery.SourceFileLoader("us_spelling_lint_source", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    old = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = old
    return mod


def interpreter_of(script: Path) -> str:
    """The interpreter named by a script's first line: `#!/path/python`, or `#!/usr/bin/env
    [-S] [VAR=x] python3`, where the name after env is looked up on PATH."""
    try:
        first = script.read_bytes().split(b"\n", 1)[0].decode(errors="replace")
    except OSError as e:
        raise Fail(f"cannot read {script}: {e.strerror}")
    if not first.startswith("#!"):
        raise Fail(f"{script} has no shebang line, so its interpreter is unknown")
    words = shlex.split(first[2:].strip())
    if not words:
        raise Fail(f"{script} has an empty shebang line")
    if os.path.basename(words[0]) == "env":
        rest = [w for w in words[1:] if not w.startswith("-") and "=" not in w]
        if not rest:
            raise Fail(f"{script}: `env` names no program")
        found = shutil.which(rest[0])
        if found is None:
            raise Fail(f"{script}: the interpreter {rest[0]!r} is not on PATH")
        return found
    return words[0]


def codespell_facts() -> tuple[str, Path]:
    """(version, path of codespell's builtin en-GB_to_en-US dictionary) of the codespell on PATH."""
    cs = shutil.which("codespell")
    if cs is None:
        raise Fail("codespell is not installed or not on PATH: its dictionary is the rule's source")
    try:
        ver = subprocess.run([cs, "--version"], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as e:
        raise Fail(f"`{cs} --version` failed: {e}")
    version = ver.stdout.strip().split("\n")[0].strip()
    if not version:
        raise Fail(f"`{cs} --version` printed nothing")
    py = interpreter_of(Path(cs).resolve())
    probe = "import os, codespell_lib; print(os.path.dirname(codespell_lib.__file__))"
    got = subprocess.run([py, "-I", "-c", probe], capture_output=True, text=True)
    if got.returncode != 0:
        raise Fail(f"{py} (the interpreter of {cs}) cannot import codespell_lib: "
                   f"{got.stderr.strip().splitlines()[-1] if got.stderr.strip() else 'no message'}")
    path = Path(got.stdout.strip()) / "data" / DICTIONARY
    if not path.is_file():
        raise Fail(f"codespell {version} has no {path}")
    return version, path


def parse_dictionary(text: str, where: str) -> dict[str, str]:
    """`word->replacement` lines to a dict. A line the rule cannot hold is an error: the rule's
    keys are plain lowercase words, so an apostrophe or a hyphen would need a decision first."""
    out: dict[str, str] = {}
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        key, sep, value = line.partition("->")
        key, value = key.strip(), value.strip()
        if not sep or not value or not WORD.match(key) or "," in value or "\n" in value:
            raise Fail(f"{where}:{n}: an entry the rule cannot hold: {line!r}")
        out[key] = value
    return out


def combine(builtin: dict[str, str], extra: dict[str, str], allow: list[str]) -> dict[str, str]:
    merged = dict(builtin)
    merged.update(extra)
    for word in allow:
        merged.pop(word.lower(), None)
    return merged


def quote(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def render(version: str, builtin_text: str, extra_text: str, allow: list[str]) -> str:
    """The text of the rule file. A pure function of its arguments."""
    builtin = parse_dictionary(builtin_text, DICTIONARY)
    extra = parse_dictionary(extra_text, "EXTRA_DICTIONARY")
    merged = combine(builtin, extra, allow)
    for (british, american), source in ((PROOF_BRITISH, builtin), (PROOF_EXTRA, extra)):
        if merged.get(british) != american or source.get(british) != american:
            raise Fail(f"the proof case {british!r} -> {american!r} is not in the list: "
                       f"change PROOF_* in {COMMAND.split()[-1]}")
    allowed = sorted({w.lower() for w in allow})
    allowed_in_source = [w for w in allowed if w in builtin or w in extra]
    if not allowed_in_source:
        raise Fail("no allow-listed form is in either dictionary, so the allow case would prove "
                   "nothing")
    keep = allowed_in_source[0]
    lines = [
        f"# Generated by {COMMAND.split()[-1]}. Do not edit this file.",
        f"# Regenerate it from the repository root: {COMMAND}",
        f"{VERSION_MARK}{version}",
        "#",
        "# Source list, the same one the commit hook `us-spelling-lint` enforces: codespell's builtin",
        "# `en-GB_to_en-US` dictionary, plus the tool's extra dictionary (an extra entry wins over a",
        "# builtin one), minus the tool's default allow-list, which holds forms American English",
        "# also uses. Change the list in that tool, then regenerate.",
        "#",
        "# Checks the repository's American-spelling rule: a British spelling is reported with the",
        "# American form. Vale matches a word case-blind and also inside a hyphenated word.",
        "extends: substitution",
        'message: "Use the American spelling \'%s\' instead of \'%s\'."',
        "level: warning",
        "ignorecase: true",
        "swap:",
    ]
    lines += [f"  {k}: {quote(v)}" for k, v in sorted(merged.items())]
    b, a = PROOF_BRITISH
    x, y = PROOF_EXTRA
    lines += [
        "tests:",
        f"  - name: flags {b}",
        f"    input: The {b} is wrong.",
        "    want: |",
        f"      1:5:Writing.UsSpelling:Use the American spelling '{a}' instead of '{b}'.",
        f"  - name: flags {x}, a form the tool adds to codespell's dictionary",
        f"    input: Wait {x} it runs.",
        "    want: |",
        f"      1:6:Writing.UsSpelling:Use the American spelling '{y}' instead of '{x}'.",
        f"  - name: flags a British spelling in capitals",
        f"    input: The {b.upper()} is wrong.",
        "    want: |",
        f"      1:5:Writing.UsSpelling:Use the American spelling '{a}' instead of '{b.upper()}'.",
        f"  - name: flags a British spelling after a line break",
        "    input: |",
        "      The second line",
        f"      holds the {b} here.",
        "    want: |",
        f"      2:11:Writing.UsSpelling:Use the American spelling '{a}' instead of '{b}'.",
        f"  - name: passes {keep}, which is on the allow-list",
        f"    input: The job was {keep}.",
        "    want: ''",
        f"  - name: passes the American form {a}",
        f"    input: The {a} is right.",
        "    want: ''",
        "",
    ]
    return "\n".join(lines)


def build() -> str:
    """The rule text from the codespell on PATH and the tool's source."""
    tool = load_tool()
    version, path = codespell_facts()
    return render(version, path.read_text(encoding="utf-8"), tool.EXTRA_DICTIONARY,
                  list(tool.DEFAULT_ALLOW))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--output", default=str(RULE),
                    help="file to write; `-` prints it (default: the rule in the styles directory)")
    args = ap.parse_args(argv)
    try:
        text = build()
    except Fail as e:
        print(f"gen-us-spelling: {e}", file=sys.stderr)
        return 2
    if args.output == "-":
        sys.stdout.write(text)
    else:
        Path(args.output).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
