'use strict';
// suites.js -- an Nx plugin that makes each test suite in tests/ one Nx project with one cached
// target. Every run of the suites goes through it: the commit hook and publish-check (cached), the
// apply (cached before, uncached after) and the landing gate (cached; the nightly run is uncached, with the mutant tests), all
// by way of tests/apply-suites.py. A suite whose inputs did not change since it last passed replays
// from Nx's cache; every suite whose inputs changed runs.
//
// THE MAP IS THE ONLY SOURCE OF TRUTH. tests/coverage.map says what each suite reads; this file
// turns each line into the target's inputs, so a path a suite reads is a path whose edit re-runs it.
//
// A MALFORMED MAP THROWS. A partial graph would read as "this suite reads less than it does",
// which replays a stale green from the cache. A hard failure of every Nx command is the cheaper
// error, so a line naming no suite, a line with no globs, a glob matching no tracked file, a suite
// with no line and a glob Nx would read differently all throw here.
//
// THE MAP MUST ALSO COVER THE TREE, and that is checked by `node tools/nx/suites.js --check`
// (COVERAGE below), run by tests/test-coverage-map.py, rather than thrown: a tracked file that no
// suite claims re-runs nothing when it changes, so it is refused until a line claims or exempts it,
// and so is a suite that names a tracked path it does not claim.
//
// The map's glob dialect: `*` any run but `/`, `**` any run including `/`, `?` one character but
// `/`; every other character is literal. The coverage check reads globs as regexes in that
// dialect; Nx hashes file inputs with a Rust glob matcher whose dialect differs, so GLOB
// TRANSLATION below is the one place the two meet, and tests/test-nx-suites.sh holds them together.
//
// SERIAL SUITES. A suite marked `# run-all: serial` (the exact line among its first 10; the name is
// the retired shell runner's, kept so no suite had to change) asserts on CPU or wall time and fails
// under load with no defect. The plugin gives that target `parallelism: false`, which Nx's scheduler
// (tasks-schedule.js canBeScheduled, Nx 24.0.2) starts only when nothing else runs and lets nothing
// start beside. This is not a throttle on machine load: such a suite's verdict measures CPU or wall
// time, so the CPU is the resource it needs to itself, as another target needs a fixed port. Task
// concurrency stays at Nx's default (no `parallel` in nx.json); a machine that wants more sets
// NX_PARALLEL.
//
// SLOW SUITES. A `slow <suite file>...` line in the map declares suites that took over 60 s on
// the workstation (a reviewed list, not a runtime guess; each line carries the measurement). The
// plugin gives each such project the Nx tag `tier:slow`, so `nx run-many -t test
// --exclude='tag:tier:slow'` is the fast tier (the commit hook) and a run without it is both (the
// landing gate). A `slow` line naming no suite, or a file that is not a suite in tests/, throws like
// any other malformed line. A slow suite still needs its own line of globs: the declaration claims
// nothing and adds no input.
//
// THE APPLY'S TWO HALVES. A `critical <suite file>...` line
// declares suites whose failure would at once stop a person or an agent from working: the shell
// starting, git and commits, Claude Code and its hooks and settings loading, the apply itself. Each
// takes the tag `apply:critical`. A slow suite NOT declared critical also takes the tag `apply:post`:
// pre-apply runs `--exclude=tag:apply:post` (the fast tier and the critical slow suites, before
// chezmoi writes), post-apply runs `--projects=tag:apply:post` (after it, detached). A fast suite
// runs in pre whether or not it is declared critical; declaring it says it must stay in pre if it is
// ever declared slow. Malformed `critical` lines throw as `slow` lines do.
//
// WHAT A SUITE GETS OF THE CALLER'S ENVIRONMENT. Each suite starts through tests/small_env.py, which
// builds a small environment from a named list, with a new HOME removed afterwards (its header says
// what and why). An `env <suite file> NAME...` line in the map declares variables a suite gets besides;
// the suite's code says why. The target also hashes each, so a pass recorded without one never
// replays where it is set. A name that looks like a secret is refused by small_env.py when the suite
// starts. A name that is no variable name, or a line naming no suite, throws like any malformed line.
//
// SUITES FOR PATHS. `node tools/nx/suites.js --suites-for <path>...` prints the Nx project name of each
// suite the map assigns to the given repo-relative paths, one per line, sorted, and nothing when none
// is assigned (exit 0; 2 when the map is refused or no path is given). It is what the commit hook
// (`apply-suites.py check`) asks, so a commit runs the suites of the files it changes. A path is
// assigned: to the suite whose own line's globs match it (a suite file also claims itself); to the
// suite of a `tree` line that matches it; to EVERY suite when a `core` line matches it, since every
// suite runs through the core. `exempt` and `refs` lines assign nothing, and a path no line claims
// assigns nothing of its own (a `tree **` suite still matches it). It reads the globs through
// globToRegExp below, the one dialect, and judges the paths as given, so a deleted file or the old
// side of a rename maps like any other.
//
// ONE PARSER, ALSO DEPLOYED. `suite-map` (home/private_dot_local/bin) reads any repository's map through
// this file, which home/private_dot_local/libexec/dotfiles/suites.cjs.tmpl deploys beside it. So what it
// calls here needs Node's own modules alone: no Nx, no node_modules, no other file of this tree.
//
// MAP_ENV exists for tests/test-nx-suites.sh and tests/test-coverage-map.py alone: it points the
// plugin at a scratch map so a broken map can be tried without touching the real one.

const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');

const MAP_ENV = 'NX_SUITES_MAP_FOR_TESTS';
const MAP_FILE = 'tests/coverage.map';
const SLOW_TAG = 'tier:slow';
const CRITICAL_TAG = 'apply:critical';
const POST_TAG = 'apply:post';

// mise moves with the package manager rather than a pin, so a cached pass must not replay once it
// changes. The input is a checksum of the mise binary on PATH, not `mise --version`: that command
// checks for a newer release over the network and reports the result on stderr, which Nx hashes
// with stdout, so two runs of the same mise gave two hashes (measured with mise 2026.11.5 and
// Nx 24.0.5, the network refused). cksum is POSIX, so the line is the same on Linux and macOS; it
// read the 160 MB Linux binary in under 0.1 s. A machine without mise hashes a fixed line.
// tests/test-nx-suites.sh holds this input steady across two runs and changed by a stand-in mise.
const MISE_INPUT = 'm=$(command -v mise) && cksum < "$m" || echo "mise: not installed"';

// What the suites run through, by runtime and not by file: a different OS or tool version can
// change a suite's result with no file edit, so a cache entry must not outlive it.
const RUNTIME_INPUTS = [
  'uname -s',
  'git --version',
  'zsh --version',
  'uv --version',
  'python3 --version',
  'chezmoi --version',
  MISE_INPUT,
];

// THE SET OF TRACKED FILES. A whole-tree check (a `tree` line), and a suite named below, judges the
// files git tracks, so its verdict can change when a file is added, deleted or staged while no
// claimed file's content changes. Those targets also hash the index's file list. Under the commit
// hook that is what is staged, which is what such a check reads.
const TRACKED_LIST = 'git ls-files';
const READS_TRACKED_LIST = {
  'test-nx-suites.sh': 'the plugin refuses a glob matching no tracked file, and the suite copies every tracked file',
  'test-npm-registry.py': 'refuses a tracked .npmrc anywhere',
};

// Files outside the repository that a suite judges, hashed by content so that a recorded pass is not
// replayed once one changes. Each line is POSIX shell, run by Nx in the caller's environment, not in
// the suite's small one; it succeeds where the file is absent. The paths are the suites' own:
// test-wt-fetch-base.sh runs `wt` and the hooks of the installed worktrunk plugin, and
// test-zshrc-omz-cache.py reads oh-my-zsh's main file (tests/small_env.py names the same default).
const WT_INPUT = 'w=$(command -v wt) && cksum < "$w" || echo "wt: not installed"';
const WT_PLUGIN_INPUT =
  'd="$HOME/.claude/plugins/cache/worktrunk"; [ -d "$d" ] && find -L "$d" -type f | LC_ALL=C sort | while IFS= read -r f; do echo "$f"; cksum < "$f"; done || echo "worktrunk plugin: not installed"';
const OMZ_INPUT = 'f=${ZSHRC_SUITE_OMZ_FILE:-$HOME/.oh-my-zsh/oh-my-zsh.sh}; [ -f "$f" ] && cksum < "$f" || echo "oh-my-zsh: not installed"';

// The folder a suite gets under a name in PATHS of tests/small_env.py, which works it out from an XDG
// variable or the home where the caller holds none. The name's own `env` input misses that.
const pathInput = (name) => 'python3 -I tests/small_env.py --ask ' + name + ' -- printenv ' + name;

// What else a suite's verdict depends on that no file glob can name, by suite. The plugin reads
// the first 10 lines of every suite (its interpreter and the serial marker), so the suite that
// tests the plugin hashes exactly those lines rather than every suite's whole text, which would
// re-run it on every suite edit.
const EXTRA_RUNTIME = {
  // What lies directly below the source folder, files that git ignores included.
  'test-source-root.py': ['LC_ALL=C ls -A home'],
  'test-nx-suites.sh': ['for f in tests/test-*; do echo "$f"; head -n 10 "$f"; done'],
  'test-wt-fetch-base.sh': [WT_INPUT, WT_PLUGIN_INPUT],
  'test-zshrc-omz-cache.py': [OMZ_INPUT],
  'test-worktrees-subvolume.py': [pathInput('WORKTREES_SUBVOLUME_TEST_ROOT')],
  'test-fleet-canonicals.py': [pathInput('FLEET_SUITE_LIVE_STATE')],
};

// THE CONTEXT A SUITE RAN IN. A suite can pass inside a Claude Code session's sandbox and fail in a
// terminal: one did, because the sandbox could not write /tmp, so the leak it checks for could not
// happen there. Claude Code sets SANDBOX_RUNTIME in a sandboxed command, so hashing the variable
// keeps a pass recorded in a sandbox from replaying in a terminal, and the reverse. RUN_MUTANTS
// selects the slow mutant tests a suite ships (the nightly run sets it), so a pass without them
// never replays for a run that asked for them. DOTFILES_SUITE_SESSION names the kind of session a
// runner records passes from, where that differs from a terminal's: a CI job in a machine's desktop
// session sets it, and an apply leaves it unset, so a job's passes, recorded in the shared cache,
// never replay in an apply's run and the reverse. Such a job tests a commit for a landing made
// elsewhere, so `apply-suites.py land` also skips its changelog check when the variable is set and
// not empty. Every suite's target carries all three, since which suites they change cannot be known
// in advance.
const ENV_INPUTS = ['SANDBOX_RUNTIME', 'RUN_MUTANTS', 'DOTFILES_SUITE_SESSION'];

// HOW ONE SUITE RUNS. The interpreter comes from the suite's shebang: a zsh suite run through `sh`
// fails on zsh-only syntax, which reads like a broken test rather than a broken runner, and a PEP
// 723 suite (`#!/usr/bin/env -S uv run --script`) runs as `uv run --script`. A machine without the
// interpreter fails the target (exit 127), never a silent pass. The suite's stdin is /dev/null.
// The environment, for every suite, beside what tests/small_env.py sets and keeps:
//   * git ignores the machine's global and system config (tests/git-isolated.gitconfig), so no
//     suite can fire the machine's commit hooks or sign; TEST_GIT_ISOLATED tells
//     tests/git-isolate.sh it is already done. The path is built from the task's working directory
//     (the workspace root) in the command, never written into the graph, so every checkout of the
//     repository computes the same task hash and shares one cache;
//   * no bytecode and no pytest cache directory inside the checkout: there they are files one suite
//     leaves for the next to read, which a cache hit cannot restore and Nx cannot hash, and a stale
//     tests/__pycache__ left by a run by hand was once read by a suite (verify-task-io, in the nightly run).
//     PYTHONPYCACHEPREFIX, set in the command to a directory under $TMPDIR, moves every bytecode
//     file Python and pytest's assertion rewriting write or read out of the checkout. Bytecode IS
//     written there: with PYTHONDONTWRITEBYTECODE as well, the directory stayed empty and every
//     suite process compiled pytest and its imports from source, about three times a Python
//     suite's own CPU on a session whose $TMPDIR is new (measured 2026-11-28 on the workstation:
//     one suite took 22.6 s with the directory empty and 6.0 s with it filled). Python checks each
//     bytecode file against its source's modification time and size, as it does everywhere;
//   * no color. Nx sets FORCE_COLOR=true for every task, so a child pytest colored its summary and a
//     suite matching `\b1 failed\b` in it found an escape code where the word boundary was: every
//     mutant meta-test failed under Nx while passing outside it (measured with Nx 24.0.5). A suite
//     reads its tools' output as plain text, as it did when no runner forced color;
//   * never the machine's timing slot. A commit hook the suites install in a scratch repository
//     calls `fleet-slot check` and, while another session holds the slot, waits up to 45 minutes
//     for it, so a slot held during an apply stalled the after-apply run by that long. The state
//     directory named here does not exist and cannot be created without root: a check reads it as
//     a free slot, and a suite that writes the slot without setting its own fails loudly instead
//     of leaving a held slot for the next suite to wait on. A suite that tests the slot sets
//     FLEET_SLOT_STATE itself;
//   * no claim on the machine's cores. apply-suites.py runs Nx inside a `fleet-slot share` claim,
//     and `share` inside a claim runs its command unclaimed, so a suite of `share` would see a
//     different tool. Both of the claim's variables are empty, which reads as unset.
const SUITE_ENV = {
  GIT_CONFIG_NOSYSTEM: '1',
  TEST_GIT_ISOLATED: '1',
  PYTEST_ADDOPTS: '-p no:cacheprovider',
  FORCE_COLOR: '0',
  NO_COLOR: '1',
  PY_COLORS: '0',
  FLEET_SLOT_STATE: '/nonexistent/fleet-slot-for-suites',
  FLEET_SLOT_SHARE: '',
  FLEET_SLOT_SHARE_TASKS: '',
};
const SHELLS = ['sh', 'bash', 'zsh'];

// A DEADLINE PER SUITE. Nothing else bounds a suite: on 2026-12-01 one hung for two hours. Each
// suite runs under this perl wrapper, which starts the suite in a NEW PROCESS GROUP and, when the
// deadline passes, kills the whole group with SIGKILL: a suite's orphaned children can hold Nx's
// output pipe open, so killing only the top process would leave Nx waiting on them. The failure
// prints `suite <name>: exceeded its deadline of <n>s, killed its process group` and exits 124.
// A signal to the wrapper (Nx stopping the task) kills the group too, until the suite is reaped:
// after that the group's number may be another's. perl rather than GNU
// `timeout`: macOS has no `timeout` and no `setsid`, but ships perl (the same reason as
// run_bounded in home/private_dot_local/bin/executable_fleet-canonicals). The code holds no single quote,
// so the shell can single-quote it.
//   DEADLINE: SUITE_DEADLINE_SECONDS, a positive integer, read by the shell AT RUN TIME with a
//   default of DEADLINE_DEFAULT. It is deliberately NOT in ENV_INPUTS, so it is not part of any
//   suite's cache key: a deadline decides whether a run finishes, never what a finished run
//   proves, so changing it must not re-run every suite. The default (900 s) is 3.6 times the
//   slowest suite measured (suite-seam-probe, 250 s under load on 2026-12-01).
// CPU SECONDS PER SUITE. Where SUITE_CPU_DIR names a directory, the wrapper writes one line to
// <dir>/<suite file> when the suite exits: its wall seconds, then the user and system CPU seconds of
// the suite and every descendant it waited for (perl's `times` after `waitpid`, the same on Linux
// and macOS; a child left running unreaped, as a daemonized one is, is not counted). apply-suites.py
// sets the directory and reports the lines. A high system share is the sign of a per-launch cost,
// such as endpoint security inspecting every process on a managed Mac. Like the deadline,
// SUITE_CPU_DIR is NOT in ENV_INPUTS: where a measurement goes must not re-run every suite. A suite
// replayed from the cache did not run, so it writes nothing. A suite killed at its deadline writes
// nothing either. Time::HiRes, a core module, is loaded only when the directory is set.
const DEADLINE_DEFAULT = 900;
const DEADLINE_VAR = 'SUITE_DEADLINE_SECONDS';
const DEADLINE_PERL = [
  'my($n,$s)=splice(@ARGV,0,2);',
  '$s=~/^[1-9][0-9]*$/ or do{print STDERR "suite $n: SUITE_DEADLINE_SECONDS must be a positive integer, not $s\\n";exit 2};',
  'my $c=$ENV{SUITE_CPU_DIR};my $t0=$c?do{require Time::HiRes;Time::HiRes::time()}:0;',
  'my $r;my $p=fork;defined $p or die "fork: $!";',
  '$p or do{setpgrp(0,0);exec{$ARGV[0]}@ARGV;exit 127};',
  'setpgrp($p,$p);',
  '$SIG{ALRM}=sub{defined $r and return;kill 9,-$p;print STDERR "suite $n: exceeded its deadline of ${s}s, killed its process group\\n";waitpid $p,0;$r=$?;exit 124};',
  'for my $g(qw(INT TERM HUP)){$SIG{$g}=sub{defined $r or kill 9,-$p;exit 130}}',
  'alarm $s;waitpid $p,0;$r=$?;alarm 0;',
  'if($c){my @t=times;if(open my $f,">","$c/$n"){printf $f "%.2f %.2f %.2f\\n",Time::HiRes::time()-$t0,$t[2],$t[3];close $f}}',
  'exit($r&127?128+($r&127):$r>>8)',
].join('');

// The environment is built LAST, after everything that adds to it (mise gives its configured
// variables to the programs it starts). small_env.py stays outside the deadline's process group, so
// it lives to remove the suite's HOME when that group is killed.
function suiteCommand(suite, head, ask) {
  const bang = head[0] || '';
  let interp;
  if (bang.startsWith('#!') && bang.includes('uv run --script')) interp = 'uv run --script';
  else {
    const m = bang.startsWith('#!') ? bang.trimEnd().match(/[/ ]([^/ ]+)$/) : null;
    interp = m ? m[1] : '';
    if (!SHELLS.includes(interp)) {
      fail('tests/' + suite + ': its first line names no interpreter this plugin runs (sh, bash, zsh, or `uv run --script`): ' + (bang || '(empty)'));
    }
    // zsh reads ~/.zshenv even when not interactive, so a user's startup file would shape the
    // suite: it puts mise's shims back on the PATH apply-suites.py took them off. -f reads none.
    if (interp === 'zsh') interp = 'zsh -f';
  }
  return 'GIT_CONFIG_GLOBAL="$PWD/tests/git-isolated.gitconfig" PYTHONPYCACHEPREFIX="${TMPDIR:-/tmp}/suites-pycache" exec python3 -I tests/small_env.py ' + ask.map((n) => '--ask ' + n + ' ').join('') + '-- perl -e \'' + DEADLINE_PERL + '\' ' + suite + ' "${' + DEADLINE_VAR + ':-' + DEADLINE_DEFAULT + '}" ' + interp + ' tests/' + suite + ' < /dev/null';
}

// The map's globs as regexes in the map's own dialect. Kept as a regex, not a Nx glob, for the jobs
// a Nx glob cannot do here: telling whether a glob matches any tracked file (a dead line), and the
// coverage check.
function globToRegExp(glob) {
  let out = '^';
  for (let i = 0; i < glob.length; i++) {
    const c = glob[i];
    if (c === '*') {
      if (glob[i + 1] === '*') {
        out += '.*';
        i++;
      } else out += '[^/]*';
    } else if (c === '?') out += '[^/]';
    else if ('.+(){}$|'.includes(c)) out += '[' + c + ']';
    else if ('^[]\\'.includes(c)) out += '\\' + c;
    else out += c;
  }
  return new RegExp(out + '$');
}

// GLOB TRANSLATION. Measured against Nx 24.0.2's resolved file inputs (`nx show target inputs
// --check`, on a scratch workspace holding dot files, nested directories and names with braces):
//   * `*` and `?` never cross `/` and do match a leading dot, exactly as the map's do;
//   * `**` as the whole glob, or as the last path component (`dir/**`), crosses `/`, as the map's does;
//   * `**` anywhere else is NOT the map's `**`: Nx lets `a/**/y.sh` match `a/y.sh` (zero directories),
//     which the map's `a/.*/y.sh` does not, and treats `foo**` as a plain `*`;
//   * `{`, `[`, `\` and a leading `!` are glob syntax in Nx and literal in the map (a file named
//     `br{ace}.sh` matched nothing).
// So a glob in the map's shared subset passes through unchanged, and every other glob THROWS: a
// translation that silently changes what a glob reaches is the partial graph this file refuses.
// The map has no glob outside the subset today; one that needs it extends this function and the
// differential in tests/test-nx-suites.sh together.
function toNxGlob(glob) {
  if (!/^[A-Za-z0-9_.\-/*?]+$/.test(glob)) fail('glob ' + glob + ' has a character outside the subset Nx reads as the map does');
  if (glob.includes('**') && !(glob === '**' || (glob.endsWith('/**') && !glob.slice(0, -3).includes('**')))) {
    fail('glob ' + glob + ' uses ** other than as the whole glob or its last component, where Nx reads it differently');
  }
  return glob;
}

function fail(msg) {
  throw new Error('suites plugin: ' + msg);
}

// Parse the map: `#` starts a comment anywhere on a line, fields split on blanks and tabs, a
// leading keyword (or else a suite file name) picks the line form.
function parseMap(mapPath, suites, hint) {
  const known = new Set(suites);
  const entries = [];
  const hasLine = new Set();
  const slow = new Set();
  const critical = new Set();
  const asks = new Map();
  const lines = fs.readFileSync(mapPath, 'utf8').split('\n');
  lines.forEach((raw, idx) => {
    const where = mapPath + ':' + (idx + 1);
    const f = raw.replace(/#.*/, '').split(/[ \t]+/).filter((w) => w !== '');
    if (f.length === 0) return;
    let kind = f[0];
    let owner = '';
    let first = 1;
    if (kind === 'slow' || kind === 'critical') {
      if (f.length < 2) fail(where + ': a ' + kind + ' line naming no suite');
      for (const name of f.slice(1)) {
        if (!known.has(name)) fail(where + ': ' + kind + ' names no suite in tests/: ' + name + hint);
        (kind === 'slow' ? slow : critical).add(name);
      }
      return;
    }
    if (kind === 'env') {
      if (f.length < 3) fail(where + ': an env line with no names');
      if (!known.has(f[1])) fail(where + ': env names no suite in tests/: ' + f[1] + hint);
      const bad = f.slice(2).find((n) => !/^[A-Za-z_][A-Za-z0-9_]*$/.test(n));
      if (bad !== undefined) fail(where + ': ' + bad + ' is not a variable name');
      asks.set(f[1], Array.from(new Set((asks.get(f[1]) || []).concat(f.slice(2)))));
      return;
    }
    if (kind === 'tree' || kind === 'refs') {
      owner = f[1] || '';
      first = 2;
    } else if (kind !== 'core' && kind !== 'exempt') {
      owner = f[0];
      kind = 'suite';
    }
    if (owner !== '' && !known.has(owner)) fail(where + ': names no suite in tests/: ' + owner + hint);
    if (f.length < first + 1) fail(where + ': a line with no globs');
    if (owner !== '') hasLine.add(owner);
    for (const glob of f.slice(first)) entries.push({ kind, owner, glob, where, re: globToRegExp(glob) });
  });
  return { entries, hasLine, slow, critical, asks };
}

// A suite whose verdict depends on something no input can name at all runs every time, with its
// reason here. `byHistory` marks one whose verdict depends on Git's history, so two commits of one tree
// can get different answers: it is tagged HISTORY_TAG, and `apply-suites.py recheck` runs the tagged
// suites for `land` when a pass was made on another commit.
const HISTORY_TAG = 'judges:history';
const byHistory = (why) => ({ why, history: true });
const UNCACHED = {
  'test-named-commits.py': byHistory("judges by HEAD's history and the commits this clone holds, which no input names"),
  'test-cache-deny-rename.py': "measures what this machine's kernel and bwrap do, which no input names",
  'test-fleet-repo-contain.py': "shows what this machine's bwrap or sandbox-exec lets git write, or skips in a sandbox",
  'test-mise-installed.py': "checks this machine's mise, its mise configuration and files under $HOME, which no input names",
  'test-mise-strict.py': "checks this machine's mise and the drop-ins its strict setup deploys, which no input names",
};

const SERIAL_MARK = '# run-all: serial';
function suiteHead(root, suite) {
  return fs.readFileSync(path.join(root, 'tests', suite), 'utf8').split('\n').slice(0, 10);
}

function listSuites(root) {
  return fs
    .readdirSync(path.join(root, 'tests'), { withFileTypes: true })
    .filter((e) => e.isFile() && /^test-.*\.(sh|py)$/.test(e.name))
    .map((e) => e.name)
    .sort();
}

// The suites git's index lists, for `suite-map`: an untracked file is no suite of the commit, and one
// that another session left in the checkout must not fail it. Regular files only, as listSuites takes
// them. The plugin lists the disk, so a suite not added yet can still be run by name.
function indexSuites(root) {
  const out = execFileSync('git', ['ls-files', '-s', '-z', '--', 'tests'], { cwd: root, encoding: 'utf8', maxBuffer: 1 << 28 });
  const found = out.split('\0').map((e) => /^100\d+ \S+ \d\ttests\/(test-[^/]*\.(?:sh|py))$/.exec(e)).filter(Boolean);
  return Array.from(new Set(found.map((m) => m[1]))).sort();
}

// Tracked files, as git's index lists them, so under the commit hook the map is judged against
// what is staged.
function trackedFiles(root) {
  const out = execFileSync('git', ['ls-files', '-z'], { cwd: root, encoding: 'utf8', maxBuffer: 1 << 28 });
  return out.split('\0').filter((p) => p !== '');
}

// The map, read and held to the rules that throw. Returns what both the graph and the coverage
// check need.
function readMap(root, suitesOf = listSuites) {
  const mapPath = process.env[MAP_ENV] || path.join(root, MAP_FILE);
  const suites = suitesOf(root);
  const hint = suitesOf === indexSuites ? " (git's index has no such suite: `git add` it, or take the name out)" : '';
  const { entries, hasLine, slow, critical, asks } = parseMap(mapPath, suites, hint);
  const tracked = trackedFiles(root);
  for (const e of entries) {
    // Translate first: a glob Nx would read differently is refused whether or not it matches a file.
    if (e.kind === 'suite' || e.kind === 'tree' || e.kind === 'core') toNxGlob(e.glob);
    if (!tracked.some((p) => e.re.test(p))) fail(e.where + ': ' + e.kind + ' glob ' + e.glob + ' matches no tracked file');
  }
  for (const s of suites) if (!hasLine.has(s)) fail(s + ' has no line in the map: every suite declares what it reads');
  return { mapPath, suites, entries, tracked, slow, critical, asks };
}

// A suite's tags: `tier:slow` when declared slow, `apply:critical` when declared critical,
// `apply:post` when slow and not critical (the suites post-apply runs and pre-apply leaves to it), and
// `judges:history` when its UNCACHED entry says `byHistory`.
function suiteTags(suite, slow, critical) {
  const tags = [];
  if (slow.has(suite)) tags.push(SLOW_TAG);
  if (critical.has(suite)) tags.push(CRITICAL_TAG);
  if (slow.has(suite) && !critical.has(suite)) tags.push(POST_TAG);
  if (UNCACHED[suite]?.history) tags.push(HISTORY_TAG);
  return tags;
}

function projectName(suite) {
  return 'suite-' + suite.replace(/^test-/, '').replace(/\.(sh|py)$/, '');
}

function buildProjects(root) {
  const { suites, entries, slow, critical, asks } = readMap(root);
  const core = entries.filter((e) => e.kind === 'core').map((e) => e.glob);
  const projects = {};
  // TWO SUITE FILES, ONE NAME: `test-x.sh` and `test-x.py` both become `suite-x`, and the second
  // silently replaced the first, so one suite was neither run nor cached. A port passes through
  // exactly that state (the new suite lands beside the old), so it is refused here, naming both.
  const named = {};
  for (const s of suites) {
    const name = projectName(s);
    if (named[name]) fail(named[name] + ' and ' + s + ' both name the project ' + name + ': rename one, or delete the one a port replaces');
    named[name] = s;
  }
  for (const s of suites) {
    const head = suiteHead(root, s);
    const mine = entries.filter((e) => (e.kind === 'suite' || e.kind === 'tree') && e.owner === s);
    // A suite file claims itself; a `tree` line is a whole-tree check, whose globs are inputs too.
    const globs = Array.from(new Set(['tests/' + s].concat(mine.map((e) => e.glob)).concat(core)));
    const runtime = RUNTIME_INPUTS.slice();
    if (mine.some((e) => e.kind === 'tree') || s in READS_TRACKED_LIST) runtime.push(TRACKED_LIST);
    runtime.push(...(EXTRA_RUNTIME[s] || []));
    const ask = asks.get(s) || [];
    projects['tests/suites/' + projectName(s)] = {
      name: projectName(s),
      tags: suiteTags(s, slow, critical),
      targets: {
        test: {
          executor: 'nx:run-commands',
          // The suite's own file globs, which tests/source_copy.py limits its copy of the checkout to.
          options: {
            command: suiteCommand(s, head, ask),
            env: { ...SUITE_ENV, DOTFILES_SUITE_INPUTS: [s, ...globs].join(' ') },
          },
          cache: !(s in UNCACHED),
          ...(head.includes(SERIAL_MARK) ? { parallelism: false } : {}),
          inputs: globs
            .map((g) => '{workspaceRoot}/' + toNxGlob(g))
            .concat(runtime.map((r) => ({ runtime: r })))
            .concat(Array.from(new Set(ENV_INPUTS.concat(ask))).map((v) => ({ env: v }))),
          outputs: [],
        },
      },
    };
  }
  // The control a tracer needs: one target that does nothing, so a run of it shows Nx's own file
  // reads and writes, which a trace of each suite then subtracts (verify-task-io). Not cached, so
  // it is never audited as a suite would be.
  projects['tools/nx/control'] = {
    name: 'control',
    targets: { noop: { executor: 'nx:noop', cache: false } },
  };
  return projects;
}

// COVERAGE: does the map cover the tracked tree? Two findings, each a way a change could re-run
// nothing that reads it:
//   * unclaimed: a tracked file that no suite claims, the core does not hold and no exemption names
//     (a suite file claims itself; a `tree` or `refs` line claims nothing);
//   * unclaimed read: a suite whose text names a tracked path outside tests/ (`dir/file`, or a tool
//     as `executable_<name>`) that its own lines and the core do not cover. A name that is only
//     fixture text is declared with `refs`.
// Where .chezmoiroot names a source folder, a file below it counts by its whole path and by its path
// below that folder, so a suite may name `bin/x` or `home/bin/x`. A file directly below it counts
// too, though one at the top of the repository does not.
// A name counts only whole: not inside a longer path or word.
function namesWhole(text, word) {
  let from = 0;
  for (;;) {
    const at = text.indexOf(word, from);
    if (at < 0) return false;
    const before = at > 0 ? text[at - 1] : '';
    const after = text[at + word.length] || '';
    if (!/[A-Za-z0-9_.-]/.test(before) && !/[A-Za-z0-9_.-]/.test(after)) return true;
    from = at + 1;
  }
}

// Is `p` claimed: a suite itself, or a path a `core`, suite or `exempt` line matches. Any other file
// under tests/, a `test-*` name that is no suite among them, needs a line like every file.
function claimed(suites, entries, p) {
  return suites.some((s) => p === 'tests/' + s)
    || entries.some((e) => (e.kind === 'core' || e.kind === 'suite' || e.kind === 'exempt') && e.re.test(p));
}

function isDirectory(p) {
  try {
    return fs.statSync(p).isDirectory();
  } catch {
    return false;
  }
}

// The paths `suiteFilesFor` cannot answer for: a directory, and a tracked file that nothing claims.
function unplacedPaths(root, paths, suitesOf) {
  const { suites, entries, tracked } = readMap(root, suitesOf);
  const files = new Set(tracked);
  const directories = paths.filter((p) => !files.has(p)
    && (tracked.some((t) => t.startsWith(p + '/')) || isDirectory(path.join(root, p))));
  const unclaimed = paths.filter((p) => files.has(p) && !claimed(suites, entries, p));
  return { directories, unclaimed };
}

// The folder .chezmoiroot names, with a slash, or '' for the top: as the index holds it, like the
// tracked files, and with the space around it left out, as chezmoi reads it.
function sourceFolder(root, tracked) {
  if (!tracked.includes('.chezmoiroot')) return '';
  const text = execFileSync('git', ['cat-file', 'blob', ':.chezmoiroot'], { cwd: root, encoding: 'utf8' }).trim();
  if (text === '') fail('.chezmoiroot is empty, which chezmoi refuses');
  const folder = path.posix.join(text, '/');
  if (folder === './') return '';
  if (!tracked.some((p) => p.startsWith(folder))) fail('.chezmoiroot names a folder with no tracked file: ' + text);
  return folder;
}

function coverageFindings(root, suitesOf) {
  const { suites, entries, tracked } = readMap(root, suitesOf);
  const source = sourceFolder(root, tracked);
  const below = (p) => (source && p.startsWith(source) ? p.slice(source.length) : p);
  const findings = [];
  for (const p of tracked) {
    if (!claimed(suites, entries, p)) findings.push('unclaimed: ' + p + ' -- no suite claims it and no exemption names it');
  }
  const named = tracked.filter((p) => p.includes('/') && !p.startsWith('tests/'));
  for (const s of suites) {
    const text = fs.readFileSync(path.join(root, 'tests', s), 'utf8');
    const covers = entries.filter((e) => e.kind === 'core' || (e.owner === s && e.kind !== 'exempt'));
    for (const p of named) {
      const inner = below(p);
      const tool = inner.startsWith('private_dot_local/bin/executable_') ? p.slice(p.lastIndexOf('/') + 1) : null;
      // The path below the source folder is also found inside the whole one, since `/` ends a name.
      if (!namesWhole(text, inner) && !(tool && namesWhole(text, tool))) continue;
      if (!covers.some((e) => e.re.test(p))) {
        findings.push('unclaimed read: ' + s + ' names ' + p + ' but does not claim it (claim it, or `refs` if it is fixture text)');
      }
    }
  }
  return { findings, tracked: tracked.length };
}

// The suite files the map assigns to `paths` (see SUITES FOR PATHS in the header).
function suiteFilesFor(root, paths, suitesOf) {
  const { suites, entries } = readMap(root, suitesOf);
  const everySuite = paths.some((p) => entries.some((e) => e.kind === 'core' && e.re.test(p)));
  const chosen = suites.filter((s) => everySuite || paths.some((p) => p === 'tests/' + s
    || entries.some((e) => (e.kind === 'suite' || e.kind === 'tree') && e.owner === s && e.re.test(p))));
  return chosen;
}

function suitesFor(root, paths) {
  return suiteFilesFor(root, paths).map(projectName);
}

const createNodes = [
  MAP_FILE,
  (_files, _options, context) => [[MAP_FILE, { projects: buildProjects(context.workspaceRoot) }]],
];

module.exports = { createNodes, createNodesV2: createNodes, globToRegExp, readMap, buildProjects, coverageFindings, suitesFor, suiteFilesFor, unplacedPaths, indexSuites, projectName, SLOW_TAG, CRITICAL_TAG, POST_TAG, MISE_INPUT, DEADLINE_PERL, DEADLINE_VAR, DEADLINE_DEFAULT };

// `node tools/nx/suites.js --check [<workspace root>]`: the coverage check, run by
// tests/test-coverage-map.py. Exit 0 the map covers the tree; 1 a finding (each printed); 2 the map
// itself is refused (the error the plugin would throw).
//
// `node tools/nx/suites.js --inputs <workspace root> [<map>]`: each suite's test-target inputs as one
// JSON object, {project: inputs}, built from <map> (default: the root's own tests/coverage.map) by the
// same code that builds the graph. tests/test-coverage-map.py holds its output against the real tree;
// `land` once compared the integration branch's map with HEAD's this way, to choose which suites to audit. Exit 0 printed; 2 the map is refused.
const USAGE = 'usage: node tools/nx/suites.js --check [<workspace root>]\n'
  + '       node tools/nx/suites.js --suites-for <path>...\n'
  + '       node tools/nx/suites.js --inputs <workspace root> [<map>]\n';
if (require.main === module) {
  const args = process.argv.slice(2);
  if (args[0] === '--inputs' && (args.length === 2 || args.length === 3)) {
    if (args[2]) process.env[MAP_ENV] = path.resolve(args[2]);
    let projects;
    try {
      projects = buildProjects(path.resolve(args[1]));
    } catch (e) {
      process.stderr.write(e.message + '\n');
      process.exit(2);
    }
    const out = {};
    for (const p of Object.values(projects)) if (p.targets.test) out[p.name] = p.targets.test.inputs;
    // Not process.exit: it ends the process before a pipe has taken a large write (measured: the
    // JSON cut at 73,717 bytes), so the exit status is set and the rest of this block is skipped.
    process.stdout.write(JSON.stringify(out) + '\n');
    process.exitCode = 0;
  } else if (args[0] === '--suites-for' && args.length >= 2) {
    let names;
    try {
      names = suitesFor(path.join(__dirname, '..', '..'), args.slice(1));
    } catch (e) {
      process.stderr.write(e.message + '\n');
      process.exit(2);
    }
    if (names.length) process.stdout.write(names.join('\n') + '\n');
    process.exitCode = 0;
  } else if (args[0] !== '--check' || args.length > 2) {
    process.stderr.write(USAGE);
    process.exit(2);
  } else {
    const root = path.resolve(args[1] || path.join(__dirname, '..', '..'));
    let result;
    try {
      result = coverageFindings(root);
    } catch (e) {
      process.stderr.write(e.message + '\n');
      process.exit(2);
    }
    for (const f of result.findings) process.stdout.write('  ' + f + '\n');
    if (result.findings.length) {
      process.stdout.write('suites --check: ' + result.findings.length + ' finding(s) in ' + MAP_FILE + '\n');
      process.exit(1);
    }
    process.stdout.write('suites --check: the map covers all ' + result.tracked + ' tracked files\n');
  }
}
