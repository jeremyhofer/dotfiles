# Section 17: waiting, `wait`, `sleep`, `pgrep -f`

This page holds the whole text of section 17, moved from SKILL.md. "§N" names the numbered section of SKILL.md of that number.

## 17. SILENT — waiting: a bare `wait` never returns in the sandbox, and a long leading `sleep` is refused

Inside the agent's Bash sandbox, the wrapper starts its network proxies (two `socat` processes) as
background jobs of the same shell your command runs in; `jobs -l` lists them. A bare `wait` waits for
every job, those included, so it hangs until the call's timeout kills it, and whatever follows it
never runs. Wait on the processes you started, by id:

```zsh
cmd-one & p1=$!; cmd-two & p2=$!
wait $p1 $p2
```

Waiting for something to finish is not a foreground `sleep`. The tool refuses a long leading
`sleep N` (`Blocked: sleep … followed by …`), and chaining shorter ones to get under the limit is
the same refusal deferred. Instead:

- **A command you start:** run it with `run_in_background: true`. You are told when it exits, and
  its output is captured to a file you can read any number of times.
- **A subagent whose definition says to wait inside one command:** run the step in the foreground.
  For a job already in the background, have it write its result file only when it ends:
  `<job> > <log> 2>&1; echo $? > <result>`. Wait in a foreground loop with a counter in its
  condition: `n=0; until [[ -e <result> || $n -ge 100 ]]; do sleep 5; n=$((n+1)); done`. Run it
  again while the log grows. If it stops growing with no result, report it. Ending the turn to wait
  sends the caller a notice each time.
- **A condition you wait for** (a server comes up, a file appears, a remote run ends): a
  background command that exits when the condition holds, `until <check>; do sleep 2; done`. Use
  the Monitor tool only when you want an event per occurrence rather than one at the end, and make
  its filter match the failure states too, or a crash reads as "still running".

**Never find or wait on a process with `pgrep -f '<pattern>'`.** The `until pgrep -f …` loop's own
shell carries the pattern on its command line, so `pgrep -f` matches the waiter itself: a "still
running" check never goes false, and a "has it started" check is true at once. Inside the sandbox it
is worse: each command runs in its own process namespace, so the processes you mean are not visible
at all, and the only match is your own. Wait on what the tool leaves behind instead: its lock
directory, its pid or result file, its ledger line, or its own `status` verb.
