#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2"]
# ///
"""Tests for claude-context-probe's session F (the subagent session): the dispatch prompt it asks
for, and the reason each way the session can come back empty gives, judged on fixture streams.

Run: python3 tests/apply-suites.py run suite-claude-context-probe-subagent

The prompt is an order in four parts and the real dispatch hook accepts it. The probe runs against a
fake `claude`: for the session that carries `--agents` (session F) it prints a fixture stream of
stream-json lines, the shape the probe reads from `out-f`; every other session prints nothing. No
real `claude` runs. A fixture's `{ROOT_CW}` is replaced by the repository-root codeword the fake
reads from the CLAUDE.md in its working directory, so a subagent can report the positive control."""
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from source_dir import source_path  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PROBE = ROOT / source_path("private_dot_local/bin/executable_claude-context-probe")
HOOK = ROOT / source_path("private_dot_local/bin/executable_claude-dispatch-hook")
FORMS = ROOT / source_path("dot_config/handing-over-work/forms.json")

FAKE = '''#!/usr/bin/env python3
import os, re, sys
if sys.argv[1:] == ["--version"]:
    print("9.9.9 (Claude Code)")
    sys.exit(0)
sys.stdin.read()
if "--agents" in sys.argv:
    def word(path, label):
        if not os.path.exists(path):
            return ""
        m = re.search(r"CCPROBE-" + label + r"-[0-9]+", open(path).read())
        return m.group(0) if m else ""
    text = open(os.environ["FAKE_F_STREAM"]).read()
    text = text.replace("{ROOT_CW}", word("CLAUDE.md", "REPOROOT"))
    text = text.replace("{LOCAL_CW}", word("CLAUDE.local.md", "LOCALMD"))
    sys.stdout.write(text)
sys.exit(0)
'''


def load_probe():
    loader = importlib.machinery.SourceFileLoader("ccprobe", str(PROBE))
    spec = importlib.util.spec_from_loader("ccprobe", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def dispatch_prompt() -> str:
    """The text the probe tells the main session to copy exactly into the Agent call."""
    ask = load_probe().ASK_SUB
    m = re.search(r'copied exactly: "(.*)" Then reply', ask, re.S)
    assert m, "ASK_SUB no longer quotes a prompt"
    return m.group(1)


AGENT_ID = "toolu_AGENT1"
HOOK_ERROR = ("PreToolUse:Agent hook error: This dispatch's prompt does not say what will be true when "
              "the work is done: it has no \"Done when\". Write the prompt as an order with 4 parts, in "
              "this order: Why, Done when, Limits, Entry.")
LAUNCH_NOTICE = ("Async agent launched successfully. The agent is working in the background. You will be "
                 "notified when it completes; its report will arrive later as a message of its own.")


def jl(obj) -> str:
    return json.dumps(obj, separators=(",", ":"))


def agent_call(prompt: str, cid: str = AGENT_ID) -> str:
    return jl({"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
        {"type": "tool_use", "id": cid, "name": "Agent",
         "input": {"subagent_type": "ccprobe-sub", "model": "haiku", "run_in_background": False,
                   "prompt": prompt}}]}})


def result(content, is_error=None, cid: str = AGENT_ID) -> str:
    block = {"type": "tool_result", "tool_use_id": cid, "content": content}
    if is_error is not None:
        block["is_error"] = is_error
    return jl({"type": "user", "parent_tool_use_id": None, "message": {"content": [block]}})


def sub_text(text: str, cid: str = AGENT_ID) -> str:
    return jl({"type": "assistant", "parent_tool_use_id": cid,
               "message": {"content": [{"type": "text", "text": text}]}})


def end() -> str:
    return jl({"type": "result", "subtype": "success", "is_error": False, "result": ""})


def run_probe(tmp: Path, lines: "list[str]") -> str:
    (tmp / "claude").write_text(FAKE)
    (tmp / "claude").chmod(0o755)
    (tmp / "managed.json").write_text("{}")
    (tmp / "f.stream").write_text("".join(l + "\n" for l in lines))
    env = dict(os.environ, CLAUDE_CONTEXT_PROBE_CLAUDE=str(tmp / "claude"),
               CLAUDE_CONTEXT_PROBE_MANAGED_SETTINGS=str(tmp / "managed.json"),
               FAKE_F_STREAM=str(tmp / "f.stream"), TMPDIR=str(tmp))
    p = subprocess.run([str(PROBE)], env=env, capture_output=True, text=True, timeout=120)
    return p.stdout


def section(out: str) -> str:
    m = re.search(r"^Subagents.*?(?:\n\n|\Z)", out, re.S | re.M)
    assert m, out
    return m.group(0)


def summary(out: str) -> str:
    m = re.search(r"^sessions: .*$", out, re.M)
    assert m, out
    return m.group(0)


@pytest.fixture
def tmp(tmp_path):
    return tmp_path


# ---- point 1: the dispatch prompt --------------------------------------------------------------
def test_prompt_is_an_order_in_four_parts_in_order():
    p = dispatch_prompt()
    pos = [p.find(h) for h in ("Why", "Done when", "Limits", "Entry")]
    assert all(i >= 0 for i in pos), pos
    assert pos == sorted(pos), pos


def test_prompt_has_no_codeword_and_names_no_machine():
    """A fixed rule, so the result does not depend on the machine the suite runs on: no codeword, and
    only words the order needs. It names no host, path, address, URL or user."""
    p = dispatch_prompt()
    assert not re.search(r"CCPROBE-[A-Z]*-[0-9]+", p)
    assert not re.search(r"[/\\@:]{1}/|://|@|\b\d{1,3}(\.\d{1,3}){3}\b|\.(local|lan|home|internal|arpa)\b", p)
    words = set(re.findall(r"[A-Za-z][A-Za-z-]*", p.replace("CCPROBE-", "")))
    allowed = {"Why", "a", "check", "needs", "to", "know", "which", "context", "files", "subagent", "loads",
               "Done", "when", "you", "have", "replied", "with", "every", "token", "in", "your", "that",
               "contains", "the", "text", "one", "per", "line", "nothing", "else", "or", "NONE", "if",
               "there", "are", "none", "Limits", "Use", "no", "tools", "Entry", "own", "as", "it", "stands",
               "now"}
    assert words <= allowed, sorted(words - allowed)


def test_prompt_still_asks_the_same_question():
    p = dispatch_prompt()
    assert "every token in your context that contains the text CCPROBE- , one per line" in p
    assert "NONE" in p
    assert "Use no tools" in p


@pytest.mark.skipif(shutil.which("jq") is None,
                    reason="no jq: the hook fails open, so point 1 (the real hook accepts the dispatch "
                           "prompt) is NOT checked here")
def test_real_hook_accepts_the_dispatch_the_probe_asks_for():
    env = dict(os.environ, HANDING_OVER_WORK_FORMS=str(FORMS))

    def hook(prompt: str) -> str:
        inp = jl({"tool_name": "Agent", "tool_input": {
            "subagent_type": "ccprobe-sub", "model": "haiku", "run_in_background": False, "prompt": prompt}})
        return subprocess.run(["bash", str(HOOK), "require-model", "--order"], input=inp, env=env,
                              capture_output=True, text=True).stdout
    # the control: the hook does refuse a prompt with no "Done when", so an empty answer means accepted
    assert "deny" in hook("List every token in your context that contains the text CCPROBE- .")
    assert hook(dispatch_prompt()) == ""


# ---- point 2: a refused dispatch ----------------------------------------------------------------
def refused_stream():
    return [agent_call(dispatch_prompt()), result(HOOK_ERROR, True), end()]


def test_refused_dispatch_has_its_own_reason(tmp):
    out = run_probe(tmp, refused_stream())
    sec = section(out)
    assert sec.count("INCONCLUSIVE (the dispatch was refused)") == 2, sec
    assert "subagent=INCONCLUSIVE (the dispatch was refused)" in summary(out)


def test_refused_dispatch_prints_none_of_the_refusal(tmp):
    out = run_probe(tmp, refused_stream())
    assert "Done when" not in out and "hook error" not in out


def test_hook_refusal_without_is_error_is_also_refused(tmp):
    out = run_probe(tmp, [agent_call(dispatch_prompt()), result(HOOK_ERROR), end()])
    assert "INCONCLUSIVE (the dispatch was refused)" in section(out)


# ---- point 3: no line of the subagent -----------------------------------------------------------
NO_LINE = "INCONCLUSIVE (no line of the subagent came back)"


def test_launch_notice_alone_is_no_line_of_the_subagent(tmp):
    out = run_probe(tmp, [agent_call(dispatch_prompt()), result(LAUNCH_NOTICE, False), end()])
    assert section(out).count(NO_LINE) == 2, section(out)
    assert "subagent=" + NO_LINE in summary(out)


def test_no_subagent_lines_and_no_result_is_no_line(tmp):
    out = run_probe(tmp, [agent_call(dispatch_prompt()), end()])
    assert section(out).count(NO_LINE) == 2, section(out)


def test_launch_notice_then_answer_on_a_later_line_counts(tmp):
    out = run_probe(tmp, [agent_call(dispatch_prompt()), result(LAUNCH_NOTICE, False),
                          sub_text("{ROOT_CW}"), end()])
    assert NO_LINE not in out and "subagent=OK" in summary(out)


def test_answer_in_the_tool_result_counts(tmp):
    out = run_probe(tmp, [agent_call(dispatch_prompt()), result("{ROOT_CW}", False), end()])
    assert "subagent=OK" in summary(out)
    assert re.search(r"positive control\)\s+loaded", section(out)), section(out)


# ---- an answer is never misread as a notice or a refusal ----------------------------------------
@pytest.mark.parametrize("text", [
    "I started by looking at my context; no message was sent.\nCCPROBE-REPOROOT-1\nCCPROBE-LOCALMD-1",
    "CCPROBE-REPOROOT-1 (launched later)",
    "CCPROBE-REPOROOT-1\nCCPROBE-HOOKPreToolUse-1",
    "CCPROBE-REPOROOT-1 hook error",
])
def test_result_with_a_codeword_is_an_answer(tmp, text):
    out = run_probe(tmp, [agent_call(dispatch_prompt()), result(text.replace("CCPROBE-REPOROOT-1", "{ROOT_CW}"), False), end()])
    assert "subagent=OK" in summary(out), summary(out)


# ---- a refusal does not hide a subagent that ran --------------------------------------------------
def test_error_result_with_subagent_lines_is_judged_from_the_lines(tmp):
    out = run_probe(tmp, [agent_call(dispatch_prompt()), sub_text("{ROOT_CW}"),
                          result("the call failed", True), end()])
    assert "subagent=OK" in summary(out), summary(out)


# ---- every Agent call is read ---------------------------------------------------------------------
def test_second_call_answers_after_a_refused_first(tmp):
    out = run_probe(tmp, [agent_call(dispatch_prompt(), "toolu_A"), result(HOOK_ERROR, True, "toolu_A"),
                          agent_call(dispatch_prompt(), "toolu_B"), result("{ROOT_CW}", False, "toolu_B"),
                          end()])
    assert "subagent=OK" in summary(out), summary(out)


def test_codeword_in_the_second_calls_prompt_is_caught(tmp):
    leaked = dispatch_prompt() + " {LOCAL_CW}"
    out = run_probe(tmp, [agent_call(dispatch_prompt(), "toolu_A"), result(HOOK_ERROR, True, "toolu_A"),
                          agent_call(leaked, "toolu_B"), result("{ROOT_CW}", False, "toolu_B"), end()])
    assert "subagent=INCONCLUSIVE (the dispatch prompt carried a codeword)" in summary(out), summary(out)


# ---- shapes the first version kept still count -----------------------------------------------------
def test_task_notification_line_counts(tmp):
    note = jl({"type": "system", "subtype": "task_notification", "tool_use_id": AGENT_ID,
               "summary": "{ROOT_CW}"})
    out = run_probe(tmp, [agent_call(dispatch_prompt()), result(LAUNCH_NOTICE, False), note, end()])
    assert "subagent=OK" in summary(out), summary(out)


def test_line_that_is_not_json_counts(tmp):
    raw = 'not json "tool_use_id":"%s" {ROOT_CW}' % AGENT_ID
    out = run_probe(tmp, [agent_call(dispatch_prompt()), raw, end()])
    assert "subagent=OK" in summary(out), summary(out)


@pytest.mark.parametrize("empty", ["", []])
def test_empty_result_is_no_line(tmp, empty):
    out = run_probe(tmp, [agent_call(dispatch_prompt()), result(empty, False), end()])
    assert "subagent=" + NO_LINE in summary(out), summary(out)


# ---- point 4: answered without the positive control ---------------------------------------------
NO_CONTROL = "INCONCLUSIVE (the subagent did not report the repository-root codeword)"


def test_answer_without_the_positive_control_has_its_own_reason(tmp):
    out = run_probe(tmp, [agent_call(dispatch_prompt()), result("NONE", False), end()])
    assert section(out).count(NO_CONTROL) == 2, section(out)
    assert "subagent=" + NO_CONTROL in summary(out)


def test_subagent_line_without_the_positive_control_has_its_own_reason(tmp):
    out = run_probe(tmp, [agent_call(dispatch_prompt()), sub_text("NONE"), result("NONE", False), end()])
    assert NO_CONTROL in section(out)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
