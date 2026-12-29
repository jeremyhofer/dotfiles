#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Tests for the Vale rules of the writing standard: the config and styles the base deploys to
`~/.config/writing-standard/`, and the script that generates the American-spelling rule.

Run: python3 tests/apply-suites.py run suite-writing-standard-vale
 or: uv run --script tests/test-writing-standard-vale.py

Each check prints `ok ...` or `bad ...`; the suite exits 1 on any `bad`.

1. `vale test --coverage` passes on the styles directory: every case in every rule holds, and every
   rule produces an alert in at least one case. The output names Vale's version.
2. End to end, through the shipped config (`--config`, as a caller passes it): a file with one
   planted violation per rule yields exactly the expected alerts, rule and line, and a clean file
   yields none. `vale test` reads the rule files alone and does not prove the config loads each one;
   this check does. It also fails when a rule file has no planted violation here.
3. Vale exits 0 on the violating file, and every alert is a warning, so no rule is at `error`.
4. The generated rule `UsSpelling.yml` is in step with its list. The part this repository owns (the
   tool's extra dictionary and default allow-list) is compared always. The part that quotes
   codespell's dictionary is compared by regenerating and diffing, only when the installed
   codespell has the version recorded in the rule's header: two machines can carry different
   codespell versions, so a different version prints one line and does not fail.
5. Where `vale` is not installed, one `SKIP:` line names it and checks 1 to 3 and 6 are skipped. Where
   `codespell` is not installed, one `SKIP:` line names it and the regenerate half of check 4 is
   skipped. The other halves run.
6. Quotations, through the shipped config: `vale test` ignores the config's `TokenIgnores`, so a
   file of planted paragraphs shows what it hides and what it must not. Text in paired quotation
   marks is not reported, and the same text without them is. A lone mark, an inch mark and an
   unpaired curly mark hide nothing. A long sentence around a short quotation is still reported.

HERMETIC. Vale runs with `--no-global`, in a scratch directory, with HOME and the XDG directories
there and every `VALE_*` variable removed, so it reads no config or style of the user's own.
"""
import difflib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from source_dir import source_path  # noqa: E402

sys.dont_write_bytecode = True  # loading the generator must not leave a __pycache__ in tools/

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / source_path("dot_config") / "writing-standard"
CONFIG = CONFIG_DIR / "vale.ini"
STYLE = "Writing"
STYLE_DIR = CONFIG_DIR / "styles" / STYLE
GENERATED = STYLE_DIR / "UsSpelling.yml"
GENERATOR = ROOT / "tools" / "vale" / "gen-us-spelling.py"

passed = 0
failed = 0


def ok(msg):
    global passed
    passed += 1
    print(f"ok {msg}")


def bad(msg):
    global failed
    failed += 1
    print(f"bad {msg}")


def check(cond, msg, detail=""):
    if cond:
        ok(msg)
    else:
        bad(f"{msg}{(' -- ' + detail) if detail else ''}")


def load_generator():
    spec = importlib.util.spec_from_file_location("gen_us_spelling", GENERATOR)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def hermetic_env(scratch):
    env = {k: v for k, v in os.environ.items() if not k.startswith("VALE_")}
    home = scratch / "home"
    for sub in ("config", "data", "cache", "state"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"),
               XDG_DATA_HOME=str(home / "data"), XDG_CACHE_HOME=str(home / "cache"),
               XDG_STATE_HOME=str(home / "state"), NO_COLOR="1")
    return env


def vale(env, cwd, *args):
    return subprocess.run(["vale", "--no-global", *args], cwd=cwd, env=env,
                          capture_output=True, text=True)


def alerts(env, cwd, path):
    """(exit status, [(line, check, severity)], raw output) of linting PATH with the shipped config."""
    p = vale(env, cwd, "--config", str(CONFIG), "--output=JSON", str(path))
    try:
        data = json.loads(p.stdout) if p.stdout.strip() else {}
    except ValueError:
        return p.returncode, None, p.stdout + p.stderr
    found = [(a["Line"], a["Check"], a["Severity"]) for lst in data.values() for a in lst]
    return p.returncode, sorted(found), p.stdout + p.stderr


def words(n, first=0):
    """N distinct plain words, so no rule reads them as anything but a word."""
    pool = ("alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike "
            "november oscar papa quebec romeo sierra tango uniform victor whiskey xray yankee "
            "zulu").split()
    return " ".join(pool[(first + i) % len(pool)] for i in range(n))


def violating_file():
    """The text with one planted violation per rule, and the (line, check) alerts it must give."""
    lines = []
    want = []

    def para(text, check=None):
        lines.append(text)
        if check:
            want.append((len(lines), f"{STYLE}.{check}"))
        lines.append("")

    para("# Planted violations")
    para(f"Read {words(25)} and then {words(1)}.", "SentenceLength")  # 28 words
    para(f"1. Run {words(20)}.", "StepLength")  # 21 words: over the limit of 20, under 25
    para("One. Two. Three. Four. Five. Six. Seven.", "ParagraphLength")
    para("Run the check as needed before the push.", "BannedPhrases")
    para("Use pens, pencils, etc. today.", "Etc")
    para("Run several checks after the build.", "VagueWords")
    para("Run the check really fast.", "FillerWords")
    para("The commit should carry a signature.", "Modal")
    para("The colour of the label is wrong.", "UsSpelling")
    para("The job was cancelled after the build.")  # allow-listed: no alert
    return "\n".join(lines), sorted(want)


CLEAN = f"""# A clean file

Run the check after the build. Sign every commit. The tool reports the result.

1. Pull the branch.
2. Read {words(19)}.
3. Run `wt remove --no-hooks --foreground` on the branch.

- {words(24)} done.
- The job was cancelled after the build.

{words(25)}.

One. Two. Three. Four. Five. Six.

{words(12)} — {words(6)} -- {words(5)} -> {"alpha"} => {"bravo"}.

> {words(30)}.
>
> One. Two. Three. Four. Five. Six. Seven.

4. Run the apply.

   - {words(21)}.

```text
Run it as needed, several times, and so on. The colour should be fine.
```
"""


def parse_rule(path):
    """(header version, {british: american}) of the generated rule, read as plain text."""
    version = None
    swap = {}
    in_swap = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# codespell-version: "):
            version = line.split(": ", 1)[1].strip()
        elif line == "swap:":
            in_swap = True
        elif in_swap and line.startswith("  ") and ": '" in line:
            key, value = line.strip().split(": ", 1)
            swap[key] = value[1:-1].replace("''", "'")
        elif in_swap:
            in_swap = False
    return version, swap


def main():
    scratch = Path(tempfile.mkdtemp(prefix="writing-standard-vale."))
    try:
        env = hermetic_env(scratch)
        run_vale_checks(env, scratch)
        run_spelling_checks()
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    print(f"passed {passed}, failed {failed}")
    return 1 if failed else 0


def run_vale_checks(env, scratch):
    if shutil.which("vale") is None:
        print("SKIP: vale not installed (checks 1 to 3 skipped)")
        return
    version = vale(env, scratch, "--version")
    print(f"vale: {version.stdout.strip() or version.stderr.strip()}")

    # 1. the cases kept in the rule files, and a rule that never fires
    p = vale(env, scratch, "test", "--coverage", str(STYLE_DIR))
    check(p.returncode == 0, "vale test --coverage passes on the styles directory",
          (p.stdout + p.stderr).strip())

    # 2. end to end through the shipped config
    text, want = violating_file()
    rules = sorted(f"{STYLE}.{f.stem}" for f in STYLE_DIR.glob("*.yml"))
    planted = sorted({c for _, c in want})
    check(planted == rules, "every rule file has a planted violation in the end-to-end file",
          f"rules without one: {sorted(set(rules) - set(planted))}; "
          f"planted for a rule with no file: {sorted(set(planted) - set(rules))}")
    bad_file = scratch / "violating.md"
    bad_file.write_text(text, encoding="utf-8")
    rc, found, raw = alerts(env, scratch, bad_file)
    if found is None:
        bad(f"vale printed no JSON for the violating file: {raw}")
        return
    got = sorted((line, name) for line, name, _ in found)
    for line, name in want:
        check((line, name) in got, f"the shipped config reports {name} at line {line}")
    extra = [g for g in got if g not in want]
    check(not extra, "the violating file yields no other alert", f"unexpected: {extra}")
    check(len(got) == len(set(got)), "no alert is reported twice at one place", f"{got}")
    clean_file = scratch / "clean.md"
    clean_file.write_text(CLEAN, encoding="utf-8")
    rc_clean, found_clean, raw_clean = alerts(env, scratch, clean_file)
    check(rc_clean == 0 and found_clean == [], "a clean file yields no alert", raw_clean.strip())

    # 3. nothing refuses
    check(rc == 0, "vale exits 0 on the violating file", f"exit {rc}")
    levels = sorted({sev for _, _, sev in found})
    check(levels == ["warning"], "every alert on the violating file is a warning",
          f"levels seen: {levels}")

    # 6. what TokenIgnores hides, and what it must not
    run_quotation_checks(env, scratch)


def quotation_cases():
    """(name, paragraph text, rule expected at the paragraph's first line or None)."""
    long_text = words(30)
    return [
        ("a long quotation in a short sentence", f'She said "{long_text}" today.', None),
        ("the same words without the marks", f"She said {long_text} today.", "SentenceLength"),
        ("a long curly quotation in a short sentence",
         f"She said \u201c{long_text}\u201d today.", None),
        ("the same words around curly marks that do not pair",
         f"She said \u201c{long_text} today.", "SentenceLength"),
        ("a banned phrase inside a quotation", 'The note says "run it as needed" in full.', None),
        ("the same banned phrase outside it", "The note says run it as needed in full.",
         "BannedPhrases"),
        ("a long quotation wrapped over two lines",
         f'She said "{words(15)}\n{words(15)}" today.', None),
        ("a long sentence with a lone quotation mark",
         f'She said "{long_text} and left.', "SentenceLength"),
        ("a long sentence with one inch mark", f'A 6" pipe then {long_text} and left.',
         "SentenceLength"),
        ("a long sentence with two inch marks",
         f'A 5" pipe and a 6" pipe then {long_text} and left.', "SentenceLength"),
        ("a long sentence with a lone mark and an inch mark",
         f'She said "{words(5)} and left. A 6" pipe then {long_text} and left.',
         "SentenceLength"),
        ("a lone opening mark and an inch mark that follows",
         f'She said "{words(3)} then 6" pipe {words(20)} end.', "SentenceLength"),
        ("an inch mark and a stray closing mark that follows",
         f'A 5"-pipe and then {words(20)} the end" mark.', "SentenceLength"),
        ("a long sentence that contains a short quotation",
         f'{long_text} and then "{words(3)}" was said.', "SentenceLength"),
        ("a long sentence with a short quotation, 25 own words",
         f'{words(25)} "{words(3)}".', "SentenceLength"),
        ("a short sentence with a short quotation, 24 own words",
         f'{words(24)} "{words(3)}".', None),
    ]


def run_quotation_checks(env, scratch):
    lines = []
    want = {}
    for name, text, rule in quotation_cases():
        want[len(lines) + 1] = (name, f"{STYLE}.{rule}" if rule else None)
        lines.extend(text.split("\n"))
        lines.append("")
    path = scratch / "quotations.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    rc, found, raw = alerts(env, scratch, path)
    if found is None:
        bad(f"vale printed no JSON for the quotation file: {raw}")
        return
    for line, (name, rule) in want.items():
        got = sorted(c for ln, c, _ in found if ln == line)
        if rule is None:
            check(got == [], f"quotations: {name} is not reported", f"line {line}: {got}")
        else:
            check(got == [rule], f"quotations: {name} is reported as {rule}", f"line {line}: {got}")
    stray = [f for f in found if f[0] not in want]
    check(not stray, "quotations: no alert falls outside a planted paragraph", f"{stray}")


def run_spelling_checks():
    gen = load_generator()
    version, swap = parse_rule(GENERATED)
    check(version is not None and len(swap) > 100,
          "the generated rule has a codespell version line and its swap table",
          f"version {version!r}, {len(swap)} entries")
    tool = gen.load_tool()
    extra = gen.parse_dictionary(tool.EXTRA_DICTIONARY, "EXTRA_DICTIONARY")
    allow = sorted({w.lower() for w in tool.DEFAULT_ALLOW})
    missing = [k for k, v in extra.items() if k not in allow and swap.get(k) != v]
    check(not missing, "every extra-dictionary entry that is not allow-listed is in the rule",
          f"missing or different: {missing}")
    present = [w for w in allow if w in swap]
    check(not present, "no allow-listed form is in the rule", f"present: {present}")
    check(bool(extra) and bool(allow), "the extra dictionary and the allow-list are not empty")

    if shutil.which("codespell") is None:
        print("SKIP: codespell not installed (check 4's regenerate half skipped)")
        return
    installed, _ = gen.codespell_facts()
    if installed != version:
        print(f"note: codespell {installed} is installed and the rule was generated from "
              f"codespell {version}; the regenerate half of check 4 is not run")
        return
    try:
        fresh = gen.build()
    except gen.Fail as e:
        bad(f"the generator cannot regenerate the rule from the tool and codespell {installed}: {e}")
        return
    current = GENERATED.read_text(encoding="utf-8")
    delta = "".join(list(difflib.unified_diff(current.splitlines(True), fresh.splitlines(True),
                                              "UsSpelling.yml", "regenerated", n=0))[:12])
    check(fresh == current, f"the generated rule equals a regeneration from codespell {installed}",
          f"run {gen.COMMAND}; first differences:\n{delta}")


if __name__ == "__main__":
    sys.exit(main())
