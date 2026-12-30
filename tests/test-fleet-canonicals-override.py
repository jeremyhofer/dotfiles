#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["pytest==8.4.2", "pytest-xdist==3.8.0"]
# ///
"""Tests for a launch override: `request up|refresh <name> --model <tier> --effort <level> --compact-window <tokens>`
changes ONE launch (home/private_dot_local/bin/executable_fleet-canonicals-queue and executable_fleet-canonicals).

Run: python3 tests/apply-suites.py run suite-fleet-canonicals-override
 or: uv run --script tests/test-fleet-canonicals-override.py [-k <pattern>]

It reuses the fixtures of test-fleet-canonicals-requests.py (a scratch fleet record, queue, and a `claude`
stub that records its arguments), as test-fleet-canonicals-orders.py does. What an override must do:
  * only a requester in `request-override` (default director-canonical) may pass one, refused at `request`
    and again by the runner, naming the key;
  * a model, effort level or percent that is not valid is refused at `request`, by the runner, and by the
    launcher itself; `fable` is a valid override model, and an ad hoc session still refuses it;
  * the launch's argv carries the model, and its --settings JSON the effort and the percent, over the seat
    file's values; the manifest and the seat file are never written, and the next launch without flags
    uses the declared values;
  * a hand-typed `up` ignores the variables the runner sets; a `resume` takes no override;
  * the served request's audit line names each override;
  * `follow` passes the flags to the refresh it queues, and refuses a refresh with none where the seat's
    last served launch carried one, naming the flags that keep it.
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

import importlib.util

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("fcq_requests", HERE / "test-fleet-canonicals-requests.py")
fcq = importlib.util.module_from_spec(_spec)
sys.modules["fcq_requests"] = fcq
_spec.loader.exec_module(fcq)

world = fcq.world
fleet = fcq.fleet
audit_for = fcq.audit_for
TOOL = fcq.TOOL

DIRECTOR = "director-canonical"
SEAT = "gamma-canonical"
RUNNER = {"FLEET_VERB_FROM_RUNNER": "1"}
SEAT_FILE = {"effortLevel": "low", "env": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "700000", "KEEP": "me"}}


def _plant(fleet, rid, verb, name, requester=DIRECTOR, **extra):
    doc = {"id": rid, "time": int(time.time()), "verb": verb, "name": name, "reason": "test", "requester": requester}
    doc.update(extra)
    fleet.qp(rid, "request", requester).write_text(json.dumps(doc))


def _argv(fleet):
    raw = Path(str(fleet.log) + ".argv").read_bytes().split(b"\0")
    return [a.decode() for a in raw[:-1]]


def _after(argv, flag):
    return argv[argv.index(flag) + 1]


def _settings(fleet):
    return json.loads(_after(_argv(fleet), "--settings"))


@pytest.fixture
def seated(fleet):
    """The fleet with a seat settings file for gamma that sets an effort level and an auto-compact window."""
    root = fleet.T / "seat-settings"
    root.mkdir()
    (root / "gamma.json").write_text(json.dumps(SEAT_FILE))
    rec = fleet.T / "rec-seat.yaml"
    rec.write_text((fleet.S / "rec.yaml").read_text().replace(
        "    canonicalLaunchModel: opus\n    canonicalMachines: [%s]\n    leakPolicy: private\n" % fcq.HOST,
        "    canonicalLaunchModel: opus\n    canonicalLaunchSettings: gamma.json\n"
        "    canonicalMachines: [%s]\n    leakPolicy: private\n" % fcq.HOST))
    assert "gamma.json" in rec.read_text(), "the fixture record gave gamma a seat file"
    fleet.mp.setenv("FLEET_RECORD", str(rec))
    fleet.mp.setenv("FLEET_SEAT_SETTINGS_ROOT", str(root))
    fleet.seat_file = root / "gamma.json"
    fleet.record = rec
    return fleet


# ================================================================= who may ask

def test_the_director_may_pass_each_flag_and_the_request_stores_them(fleet):
    r = fleet.request("up", SEAT, "--reason", "r", "--model", "fable", "--effort", "xhigh", "--compact-window", "600000",
                      "--as", DIRECTOR)
    assert r.status == 0 and "this launch only" in r.out, r
    doc = json.loads(fleet.queued()[0].read_text())
    assert (doc["override_model"], doc["override_effort"], doc["override_compact_window"]) == ("fable", "xhigh", "600000"), doc


def test_a_requester_outside_request_override_is_refused_naming_the_key(fleet):
    r = fleet.request("up", SEAT, "--reason", "r", "--effort", "high", "--as", SEAT)
    assert r.status == 1 and "request-override" in r.out and not fleet.queued(), r
    ok = fleet.request("up", SEAT, "--reason", "r", "--as", SEAT)
    assert ok.status == 0, "(control) the same requester without a flag is queued: %s" % ok


def test_request_any_alone_does_not_grant_an_override(fleet):
    fleet.set_config("request-any = %s alpha-canonical" % DIRECTOR)
    r = fleet.request("up", SEAT, "--reason", "r", "--model", "sonnet", "--as", "alpha-canonical")
    assert r.status == 1 and "request-override" in r.out and not fleet.queued(), r


def test_the_config_can_add_a_requester(fleet):
    fleet.set_config("request-any = %s alpha-canonical\nrequest-override = %s alpha-canonical" % (DIRECTOR, DIRECTOR))
    r = fleet.request("up", SEAT, "--reason", "r", "--model", "sonnet", "--as", "alpha-canonical")
    assert r.status == 0 and len(fleet.queued()) == 1, r


def test_the_code_default_is_the_director(fleet):
    assert fleet.q.DEFAULTS["request-override"] == DIRECTOR and fleet.q.DEFAULTS["request-any"] == DIRECTOR


def test_the_runner_refuses_a_planted_override_from_outside_the_key(fleet):
    _plant(fleet, "r-ov1", "up", SEAT, requester=SEAT, override_effort="high")
    fleet.serve()
    fleet.expect("r-ov1", "refused", "override", "a planted override from a seat outside request-override")
    assert "request-override" in fleet.result("r-ov1", "detail")
    assert fleet.claude_calls() == "", "nothing was launched"


# ================================================================= the values

BAD = [
    pytest.param("--model", "gpt-5", id="model-unknown"),
    pytest.param("--model", "OPUS", id="model-case"),
    pytest.param("--effort", "max", id="effort-max"),
    pytest.param("--effort", "ultra", id="effort-unknown"),
    pytest.param("--compact-window", "0", id="window-0"),
    pytest.param("--compact-window", "99999", id="window-below-floor"),
    pytest.param("--compact-window", "1000001", id="window-above-ceiling"),
    pytest.param("--compact-window", "400000.5", id="window-fraction"),
    pytest.param("--compact-window", "abc", id="window-text"),
    pytest.param("--compact-window", "-400000", id="window-negative"),
    pytest.param("--compact-window", "60", id="window-a-percent"),
]


@pytest.mark.parametrize("flag,value", BAD)
def test_a_bad_value_is_refused_at_request(fleet, flag, value):
    r = fleet.request("up", SEAT, "--reason", "r", flag, value, "--as", DIRECTOR)
    assert r.status != 0 and not fleet.queued() and flag in r.out, r


@pytest.mark.parametrize("flag,value", BAD)
def test_a_bad_value_is_refused_by_the_runner(fleet, flag, value):
    key = "override_" + flag[2:].replace("-", "_")
    _plant(fleet, "r-ov2", "up", SEAT, **{key: value})
    fleet.serve()
    fleet.expect("r-ov2", "refused", "override", "a planted bad %s %s" % (flag, value))
    assert fleet.claude_calls() == ""


@pytest.mark.parametrize("flag,value", BAD)
def test_a_bad_value_is_refused_by_the_launcher_itself(fleet, flag, value):
    env = dict(RUNNER, **{"FLEET_VERB_OVERRIDE_" + flag[2:].upper().replace("-", "_"): value})
    r = fleet.fc("up", SEAT, env=env)
    assert r.status != 0 and "NOT applied" in r.out and fleet.claude_calls() == "", r


# ================================================================= the retired percent

def test_the_retired_percent_flag_is_refused_at_request_naming_its_replacement(fleet):
    r = fleet.request("up", SEAT, "--reason", "r", "--compact-pct", "60", "--as", DIRECTOR)
    assert r.status != 0 and not fleet.queued(), r
    assert "--compact-pct is retired" in r.out and "--compact-window" in r.out, r


def test_the_retired_percent_flag_is_refused_by_follow_before_place(fleet, monkeypatch):
    fcq._follow_setup(fleet, monkeypatch, fcq.LINE1)
    r = fcq._follow(fleet, FSEAT, "--as", DIRECTOR, "--wait", "0", "--compact-pct", "60")
    assert r.status != 0 and "--compact-pct is retired" in r.out and not fleet.queued(), r
    assert fleet.place_log.read_text() == "", "refused before place"


def test_a_queued_request_with_the_retired_key_is_refused_by_the_runner(fleet):
    _plant(fleet, "r-old", "up", SEAT, override_compact_pct="60")
    fleet.serve()
    fleet.expect("r-old", "refused", "shape", "a request queued with the retired percent key")
    assert "override_compact_pct' is retired" in fleet.result("r-old", "detail")
    assert fleet.claude_calls() == ""


def test_the_launcher_never_reads_the_retired_percent_variable(seated):
    env = dict(RUNNER, FLEET_VERB_OVERRIDE_COMPACT_PCT="60")
    r = seated.fc("up", SEAT, env=env)
    assert r.status == 0, r
    s = _settings(seated)
    assert "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE" not in s.get("env", {}), s
    assert s["env"]["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] == "700000", "the seat file's own window stands: %s" % s


def test_a_launch_never_inherits_the_retired_cap_from_its_own_environment(fleet):
    # A session started under the old settings exports the cap; a seat launched from it must not carry it.
    r = fleet.fc("up", SEAT, env={"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "50"})
    assert r.status == 0, r
    assert Path(str(fleet.log) + ".cap").read_text() == "<unset>\n", "the launch handed on the retired cap"


def test_a_seat_file_that_sets_the_retired_cap_has_it_dropped_with_a_line(seated):
    seated.seat_file.write_text(json.dumps({"env": {"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "50", "KEEP": "me"}}))
    r = seated.fc("up", SEAT)
    assert r.status == 0, r
    s = _settings(seated)
    assert "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE" not in s["env"] and s["env"]["KEEP"] == "me", s
    assert "retired context cap" in r.out and str(seated.seat_file) in r.out, r


@pytest.mark.parametrize("model", ["haiku", "sonnet", "opus", "fable", "opus[1m]", "fable[1m]"])
def test_each_tier_including_fable_is_accepted(fleet, model):
    r = fleet.request("up", SEAT, "--reason", "r", "--model", model, "--as", DIRECTOR)
    assert r.status == 0, (model, r)


@pytest.mark.parametrize("effort", ["low", "medium", "high", "xhigh"])
def test_each_effort_level_is_accepted(fleet, effort):
    assert fleet.request("up", SEAT, "--reason", "r", "--effort", effort, "--as", DIRECTOR).status == 0


@pytest.mark.parametrize("window", ["100000", "400000", "1000000"])
def test_the_window_bounds_are_accepted(fleet, window):
    assert fleet.request("up", SEAT, "--reason", "r", "--compact-window", window, "--as", DIRECTOR).status == 0


def test_a_declared_model_is_accepted(fleet):
    rec = fleet.T / "rec-odd.yaml"
    rec.write_text((fleet.S / "rec.yaml").read_text().replace("canonicalLaunchModel: opus\n", "canonicalLaunchModel: odd-model\n", 1))
    fleet.mp.setenv("FLEET_RECORD", str(rec))
    assert fleet.request("up", SEAT, "--reason", "r", "--model", "odd-model", "--as", DIRECTOR).status == 0


@pytest.mark.parametrize("verb", ["resume", "down", "init"])
def test_a_verb_that_launches_no_fresh_session_takes_no_flag(fleet, verb):
    r = fleet.request(verb, SEAT, "--reason", "r", "--effort", "high", "--as", DIRECTOR)
    assert r.status == 2 and "only on up or refresh" in r.out and not fleet.queued(), (verb, r)


def test_the_launcher_refuses_an_override_on_a_resume(fleet):
    fleet.stopped_row("ov000001", "beta-canonical"); fleet.transcript("ov000001", "ended")
    r = fleet.fc("resume", "beta-canonical", env=dict(RUNNER, FLEET_VERB_OVERRIDE_EFFORT="high"))
    assert r.status != 0 and "up or refresh" in r.out and fleet.claude_calls() == "", r


# ================================================================= the launch

def test_up_carries_each_flag_in_argv_and_settings(seated):
    f = seated
    _plant(f, "r-ov3", "up", SEAT, override_model="fable", override_effort="xhigh", override_compact_window="600000")
    f.serve()
    f.expect("r-ov3", "done", "", "an up with all three overrides is served")
    argv = _argv(f)
    assert _after(argv, "--model") == "fable" and argv.count("--model") == 1, argv
    s = _settings(f)
    assert s["effortLevel"] == "xhigh", "the seat file's low is overridden: %s" % s
    assert s["env"]["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] == "600000" and s["env"]["KEEP"] == "me", s
    assert s["env"]["CLAUDE_CODE_TMPDIR"], "the launcher's own scratch root stands: %s" % s


def test_each_flag_alone_leaves_the_others_as_declared(seated):
    f = seated
    for rid, key, val in (("r-a", "override_model", "sonnet"), ("r-b", "override_effort", "high"),
                          ("r-c", "override_compact_window", "300000")):
        _plant(f, rid, "up", SEAT, **{key: val})
        f.serve()
        f.expect(rid, "done", "", "only %s" % key)
        argv, s = _argv(f), _settings(f)
        assert _after(argv, "--model") == ("sonnet" if key == "override_model" else "opus"), (key, argv)
        assert s["effortLevel"] == ("high" if key == "override_effort" else "low"), (key, s)
        assert s["env"]["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] == ("300000" if key == "override_compact_window" else "700000"), (key, s)
        fleet_down(f)


def fleet_down(f):
    """Forget the started session so the next `up` of the same seat is served."""
    f.agents.write_text("[]")


def test_the_next_launch_without_flags_uses_the_declared_values_and_nothing_was_written(seated):
    f = seated
    before = (f.seat_file.read_text(), f.record.read_text())
    _plant(f, "r-ov4", "up", SEAT, override_model="fable", override_effort="xhigh", override_compact_window="600000")
    f.serve()
    f.expect("r-ov4", "done", "", "the overridden launch")
    assert (f.seat_file.read_text(), f.record.read_text()) == before, "the seat file and the manifest are untouched"
    fleet_down(f)
    _plant(f, "r-ov5", "up", SEAT)
    f.serve()
    f.expect("r-ov5", "done", "", "the following launch")
    argv, s = _argv(f), _settings(f)
    assert _after(argv, "--model") == "opus", argv
    assert s["effortLevel"] == "low" and s["env"]["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] == "700000", s


def test_with_no_seat_file_the_override_still_lands_in_the_settings(fleet):
    _plant(fleet, "r-ov6", "up", SEAT, override_effort="medium", override_compact_window="550000")
    fleet.serve()
    fleet.expect("r-ov6", "done", "", "an up with no seat file")
    s = _settings(fleet)
    assert s["effortLevel"] == "medium" and s["env"]["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] == "550000", s


def test_without_an_override_the_launch_has_no_effort_or_window_of_its_own(fleet):
    _plant(fleet, "r-ov7", "up", SEAT)
    fleet.serve()
    s = _settings(fleet)
    assert "effortLevel" not in s and "CLAUDE_CODE_AUTO_COMPACT_WINDOW" not in s.get("env", {}), s


def test_refresh_carries_the_override(fleet):
    fleet.live_row("ov000002", "beta-canonical", "done", "s-ov2"); fleet.transcript("s-ov2", "ended")
    _plant(fleet, "r-ov8", "refresh", "beta-canonical", override_model="sonnet", override_effort="high")
    fleet.serve()
    fleet.expect("r-ov8", "done", "", "a refresh with an override")
    argv = _argv(fleet)
    assert _after(argv, "--model") == "sonnet" and _settings(fleet)["effortLevel"] == "high", argv


def test_an_override_in_the_environment_of_a_hand_typed_up_is_ignored(fleet):
    fleet.fc("up", SEAT, env={"FLEET_VERB_OVERRIDE_MODEL": "fable", "FLEET_VERB_OVERRIDE_EFFORT": "xhigh"})
    assert _after(_argv(fleet), "--model") == "opus" and "effortLevel" not in _settings(fleet)


def test_no_launch_passes_the_fable_opt_in(fleet):
    assert "CLAUDE_FABLE_OPTIN" not in TOOL.read_text() and "CLAUDE_FABLE_OPTIN" not in fleet.q.__file__ and \
        "CLAUDE_FABLE_OPTIN" not in Path(fleet.q.__file__).read_text()


# ================================================================= ad hoc and the audit

def test_adhoc_still_refuses_fable(fleet):
    for model in ("fable", "fable[1m]", "claude-fable-5"):
        assert fleet.q.adhoc_model_problem(model), model
    assert not fleet.q.override_model_problem("fable"), "(control) the override accepts it"


def test_the_audit_line_names_each_override(fleet):
    _plant(fleet, "r-ov9", "up", SEAT, override_model="fable", override_effort="xhigh", override_compact_window="600000")
    fleet.serve()
    e = audit_for(fleet, "r-ov9")[0]
    assert (e["override_model"], e["override_effort"], e["override_compact_window"]) == ("fable", "xhigh", "600000"), e
    assert fleet.result("r-ov9", "override_effort") == "xhigh"


def test_the_audit_line_of_a_plain_request_names_none(fleet):
    _plant(fleet, "r-ov10", "up", SEAT)
    fleet.serve()
    assert not [k for k in audit_for(fleet, "r-ov10")[0] if k.startswith("override")]


def test_help_documents_the_flags_and_the_key(fleet):
    h = fleet.fc("help").out
    for word in ("--model TIER", "--effort LEVEL", "--compact-window TOKENS", "request-override", "xhigh"):
        assert word in h, word


def test_the_effort_list_cites_its_source(fleet):
    src = Path(fleet.q.__file__).read_text()
    assert "https://code.claude.com/docs/en/settings-reference.md" in src
    assert fleet.q.EFFORT_LEVELS == ("low", "medium", "high", "xhigh")


# ================================================================= follow carries an override only when told

FSEAT = "alpha-canonical"


def _launch_audit(fleet, at, verb="refresh", rid="r-1", outcome="done", **ov):
    fleet.add_audit(at=at, id=rid, verb=verb, name=FSEAT, requester=DIRECTOR, outcome=outcome, check=None, **ov)


def test_follow_passes_each_override_flag_to_the_refresh_it_queues(fleet, monkeypatch):
    fcq._follow_setup(fleet, monkeypatch, fcq.LINE1)
    r = fcq._follow(fleet, FSEAT, "--as", DIRECTOR, "--wait", "0",
                    "--model", "sonnet", "--effort", "high", "--compact-window", "600000")
    assert r.status == 0, r
    doc = fcq._queued_doc(fleet)
    assert doc["verb"] == "refresh"
    assert (doc["override_model"], doc["override_effort"], doc["override_compact_window"]) == ("sonnet", "high", "600000"), doc
    assert "override model sonnet (this launch only)" in r.out, r


def test_follow_refuses_a_refresh_with_no_override_after_a_launch_that_carried_one(fleet, monkeypatch):
    fcq._follow_setup(fleet, monkeypatch, fcq.LINE1)
    _launch_audit(fleet, 100, rid="r-old")
    _launch_audit(fleet, 200, rid="r-ov", override_model="opus[1m]", override_effort="high")
    r = fcq._follow(fleet, FSEAT, "--as", DIRECTOR, "--wait", "0")
    assert r.status == 1 and not fleet.queued(), r
    assert "--model 'opus[1m]' --effort high" in r.out and "r-ov" in r.out, r
    assert "Nothing was placed or queued" in r.out and fleet.place_log.read_text() == "", "refused before place"


def test_follow_names_a_retired_percent_the_last_launch_carried_and_does_not_carry_it(fleet, monkeypatch):
    # An audit line from before the pin: follow cannot keep --compact-pct, and says so rather than drop it unsaid.
    fcq._follow_setup(fleet, monkeypatch, fcq.LINE1)
    _launch_audit(fleet, 200, rid="r-pct", override_compact_pct="50")
    r = fcq._follow(fleet, FSEAT, "--as", DIRECTOR, "--wait", "0")
    assert r.status == 0, r
    assert "carried --compact-pct 50, which is retired" in r.out and "--compact-window" in r.out, r
    doc = fcq._queued_doc(fleet)
    assert not any(k.startswith("override_") for k in doc), doc


def test_follow_given_the_flags_after_a_launch_that_carried_an_override_queues_them(fleet, monkeypatch):
    fcq._follow_setup(fleet, monkeypatch, fcq.LINE1)
    _launch_audit(fleet, 200, rid="r-ov", override_model="opus[1m]", override_effort="high")
    r = fcq._follow(fleet, FSEAT, "--as", DIRECTOR, "--wait", "0", "--model", "opus[1m]", "--effort", "high")
    assert r.status == 0, r
    doc = fcq._queued_doc(fleet)
    assert doc["override_model"] == "opus[1m]" and doc["override_effort"] == "high" and "override_compact_window" not in doc


# Only the latest served launch counts: a plain refresh after the override one, or an override launch that
# failed, leaves nothing to carry.
@pytest.mark.parametrize("later", ["plain-refresh", "failed-override", "other-seat"])
def test_follow_reads_only_the_seats_latest_launch_that_was_done(fleet, monkeypatch, later):
    fcq._follow_setup(fleet, monkeypatch, fcq.LINE1)
    if later == "plain-refresh":
        _launch_audit(fleet, 100, rid="r-ov", override_model="sonnet")
        _launch_audit(fleet, 200, verb="up", rid="r-plain")
    elif later == "failed-override":
        _launch_audit(fleet, 100, rid="r-plain")
        _launch_audit(fleet, 200, rid="r-ov", outcome="failed", override_model="sonnet")
    else:
        fleet.add_audit(at=200, id="r-ov", verb="refresh", name="beta-canonical", requester=DIRECTOR,
                        outcome="done", check=None, override_model="sonnet")
    r = fcq._follow(fleet, FSEAT, "--as", DIRECTOR, "--wait", "0")
    assert r.status == 0 and fcq._queued_doc(fleet)["verb"] == "refresh", r


def test_follow_refuses_an_override_on_a_down(fleet, monkeypatch):
    fcq._follow_setup(fleet, monkeypatch, fcq.LINE3)
    r = fcq._follow(fleet, FSEAT, "--as", DIRECTOR, "--wait", "0", "--model", "sonnet")
    assert r.status == 1 and "ride only on a refresh" in r.out and not fleet.queued(), r
    assert fleet.place_log.read_text() == "", "refused before place"


def test_follow_refuses_an_override_from_a_hub_outside_request_override(fleet, monkeypatch):
    fcq._follow_setup(fleet, monkeypatch, fcq.LINE1)
    fleet.set_config("request-any = %s\nrequest-override = beta-canonical" % DIRECTOR)
    r = fcq._follow(fleet, FSEAT, "--as", DIRECTOR, "--wait", "0", "--effort", "high")
    assert r.status == 1 and "request-override" in r.out and not fleet.queued(), r


def test_follow_refuses_a_bad_override_value(fleet, monkeypatch):
    fcq._follow_setup(fleet, monkeypatch, fcq.LINE1)
    r = fcq._follow(fleet, FSEAT, "--as", DIRECTOR, "--wait", "0", "--compact-window", "1000001")
    assert r.status == 1 and not fleet.queued(), r


def test_follow_dry_run_names_the_override_it_would_carry(fleet, monkeypatch):
    fcq._follow_setup(fleet, monkeypatch, fcq.LINE1)
    r = fcq._follow(fleet, FSEAT, "--as", DIRECTOR, "--dry-run", "--model", "sonnet")
    assert r.status == 0 and "would request refresh %s" % FSEAT in r.out, r
    assert "with --model sonnet (this launch only)" in r.out and not fleet.queued(), r


# --drop-override is the stated choice to refresh on the declared values, so the override is not carried.
def test_follow_drop_override_refreshes_on_the_declared_values_after_a_launch_that_carried_one(fleet, monkeypatch):
    fcq._follow_setup(fleet, monkeypatch, fcq.LINE1)
    _launch_audit(fleet, 200, rid="r-ov", override_model="opus[1m]", override_effort="high")
    r = fcq._follow(fleet, FSEAT, "--as", DIRECTOR, "--wait", "0", "--drop-override")
    assert r.status == 0, r
    doc = fcq._queued_doc(fleet)
    assert doc["verb"] == "refresh" and not [k for k in doc if k.startswith("override")], doc


@pytest.mark.parametrize("flag", [("--model", "sonnet"), ("--effort", "high"), ("--compact-window", "600000")])
def test_follow_refuses_drop_override_together_with_an_override_flag(fleet, monkeypatch, flag):
    fcq._follow_setup(fleet, monkeypatch, fcq.LINE1)
    r = fcq._follow(fleet, FSEAT, "--as", DIRECTOR, "--wait", "0", "--drop-override", *flag)
    assert r.status == 2 and "--drop-override" in r.out and "cannot be passed with" in r.out, r
    assert not fleet.queued() and fleet.place_log.read_text() == "", "refused before place"


def test_follow_refuses_drop_override_on_a_down(fleet, monkeypatch):
    fcq._follow_setup(fleet, monkeypatch, fcq.LINE3)
    r = fcq._follow(fleet, FSEAT, "--as", DIRECTOR, "--wait", "0", "--drop-override")
    assert r.status == 1 and "--drop-override rides only on a refresh" in r.out and not fleet.queued(), r
    assert fleet.place_log.read_text() == "", "refused before place"


def test_follow_dry_run_says_it_would_refresh_on_the_declared_values(fleet, monkeypatch):
    fcq._follow_setup(fleet, monkeypatch, fcq.LINE1)
    _launch_audit(fleet, 200, rid="r-ov", override_model="sonnet")
    r = fcq._follow(fleet, FSEAT, "--as", DIRECTOR, "--dry-run", "--drop-override")
    assert r.status == 0 and "on the declared values (--drop-override)" in r.out and not fleet.queued(), r


# A partial set would drop the flags left out without a word, so follow refuses and names each one.
@pytest.mark.parametrize("given,left", [
    (("--model", "sonnet"), "--effort"),
    (("--effort", "high"), "--model and --compact-window"),
])
def test_follow_refuses_a_partial_override_and_names_each_flag_left_out(fleet, monkeypatch, given, left):
    fcq._follow_setup(fleet, monkeypatch, fcq.LINE1)
    if left == "--effort":
        _launch_audit(fleet, 200, rid="r-ov", override_model="opus[1m]", override_effort="high")
    else:
        _launch_audit(fleet, 200, rid="r-ov", override_model="opus[1m]", override_effort="low",
                      override_compact_window="600000")
    r = fcq._follow(fleet, FSEAT, "--as", DIRECTOR, "--wait", "0", *given)
    assert r.status == 1 and not fleet.queued(), r
    assert "this follow leaves out %s" % left in r.out and "--drop-override" in r.out and "r-ov" in r.out, r
    assert "Nothing was placed or queued" in r.out and fleet.place_log.read_text() == "", "refused before place"


def test_the_no_flag_refusal_names_drop_override(fleet, monkeypatch):
    fcq._follow_setup(fleet, monkeypatch, fcq.LINE1)
    _launch_audit(fleet, 200, rid="r-ov", override_model="sonnet")
    r = fcq._follow(fleet, FSEAT, "--as", DIRECTOR, "--wait", "0")
    assert r.status == 1 and "pass --drop-override" in r.out, r


def test_the_follow_help_states_drop_override_and_the_two_limits_of_the_audit(fleet):
    text = " ".join(fleet.fc("help").out.split())
    assert "[--drop-override]" in text and "--drop-override, alone, refreshes on what the manifest" in text
    assert "A launch typed in a terminal is not in the audit, so follow may refuse where no override" in text
    assert "An `up` served for a seat already running launched nothing, and its audit line hides" in text


if __name__ == "__main__":
    workers = os.environ.get("DOTFILES_SUITE_WORKERS") or str(min(8, os.cpu_count() or 2))
    base = tempfile.mkdtemp(prefix="fco-basetemp-", dir=fcq.ORIGINAL_TMP)
    try:
        status = pytest.main([__file__, "-q", "-p", "no:cacheprovider", "--basetemp", base,
                              "-n", workers, *sys.argv[1:]])
    finally:
        import shutil
        shutil.rmtree(base, ignore_errors=True)
    sys.exit(status)


# ================================================================= the lines that name the model

def _model_in_line(out, verb):
    """The parenthesised model on the first output line that starts with VERB and names the seat."""
    for line in out.splitlines():
        if line.startswith(verb) and SEAT in line:
            return line.rsplit("(", 1)[1].rstrip(")")
    raise AssertionError("no '%s %s' line in: %s" % (verb, SEAT, out))


def test_the_starting_line_names_the_overriding_model(fleet):
    r = fleet.fc("up", SEAT, env=dict(RUNNER, FLEET_VERB_OVERRIDE_MODEL="fable"))
    assert _model_in_line(r.out, "starting") == "fable", r.out
    assert _after(_argv(fleet), "--model") == "fable", "the line and the launch name one model"


def test_the_would_start_line_names_the_overriding_model(fleet):
    r = fleet.fc("up", SEAT, "--dry-run", env=dict(RUNNER, FLEET_VERB_OVERRIDE_MODEL="sonnet"))
    assert _model_in_line(r.out, "would start") == "sonnet", r.out


def test_the_lines_without_an_override_name_the_declared_model(fleet):
    r = fleet.fc("up", SEAT)
    assert _model_in_line(r.out, "starting") == "opus", r.out
    r = fleet.fc("up", SEAT, "--dry-run")
    assert _model_in_line(r.out, "would start") == "opus", r.out


def test_an_override_without_a_model_leaves_the_line_on_the_declared_one(fleet):
    r = fleet.fc("up", SEAT, env=dict(RUNNER, FLEET_VERB_OVERRIDE_EFFORT="high"))
    assert _model_in_line(r.out, "starting") == "opus", r.out
