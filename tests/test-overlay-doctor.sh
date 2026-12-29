#!/bin/sh
# Test: overlay-doctor passes a complete overlay, fails (exit 1) on a missing/placeholder
# required file, requires ensure-keys iff gpgsign=true, and exit 2 when no overlay dir.
set -eu
# macOS sets TMPDIR WITH a trailing slash, so a naive "$_TMP/x.XXXXXX" yields a
# path containing "//". Harmless for file I/O and fatal the moment such a path is compared
# textually against one a tool reports back normalized. Strip it once, here.
_TMP=${TMPDIR:-/tmp}; _TMP=${_TMP%/}
here=$(cd "$(dirname "$0")" && pwd)
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
script="$here/../setup/overlay-doctor"
tmp=$(mktemp -d "$_TMP/test-overlay-doctor.XXXXXX"); trap 'rm -rf "$tmp"' EXIT
# The manifest check reads a DEPLOYED record; point every case at a clean one so the suite never
# depends on this machine's own manifest.
printf 'projects:\n  alpha:\n    scope: internal/alpha\n    leakPolicy: private\n' > "$tmp/mani-clean.yaml"
FLEET_RECORD="$tmp/mani-clean.yaml"; export FLEET_RECORD
# Likewise the base: a case that names no BASE_SRC audits this scratch base, never the checkout the
# suite runs from, so a file added anywhere in the real base cannot change a result here. It holds
# only what the doctor reads by name (fleet-decl, the gitignore defaults), each a declared input.
BASE_SRC="$tmp/base-default"
mkdir -p "$BASE_SRC/private_dot_local/bin" "$BASE_SRC/dot_config" "$BASE_SRC/overlay-skeleton"
cp "$here/../${SOURCE_DIR}private_dot_local/bin/executable_fleet-decl" "$BASE_SRC/private_dot_local/bin/"
cp "$here/../overlay-skeleton/dot_gitignore_global.example" "$BASE_SRC/overlay-skeleton/"
export BASE_SRC
# The doctor reads the machine's trustCheck switch from `chezmoi data`, which renders the REAL
# source on this machine, and skips Tier W where it is false. A stand-in chezmoi reporting no switch,
# first on PATH for every case, keeps the suite from depending on the machine running it.
mkdir -p "$tmp/dombin"
printf '#!/bin/sh\n[ "$1" = data ] && { printf "{\\"domain\\":\\"home\\"}\\n"; exit 0; }\nexit 1\n' > "$tmp/dombin/chezmoi"; chmod +x "$tmp/dombin/chezmoi"
PATH="$tmp/dombin:$PATH"; export PATH

mk() { # build a COMPLETE, compliant fake overlay source at $1
  ov="$1"; rm -rf "$ov"
  mkdir -p "$ov/dot_dotlocal/ssh" "$ov/dot_dotlocal/bootstrap.d" \
           "$ov/dot_config/nvim/spell" "$ov/private_dot_local/bin"
  printf '[user]\n\tsigningkey = ~/.ssh/x.pub\n[commit]\n\tgpgsign = false\n' > "$ov/dot_dotlocal/gitconfig"
  echo 'me ssh-ed25519 AAAA' > "$ov/dot_dotlocal/allowed_signers"
  echo 'export FOO=bar'      > "$ov/dot_dotlocal/zshenv.tmpl"
  : > "$ov/dot_config/nvim/spell/private.utf-8.add"
  echo 'base = ...; instance_eval(base)' > "$ov/dot_dotlocal/Brewfile.role"
  echo 'Host example'        > "$ov/dot_dotlocal/ssh/config"
  echo '#!/bin/sh'           > "$ov/dot_dotlocal/bootstrap.d/10-x.sh"
  # Required pieces added to the doctor after this fixture was first written. Without them
  # Case A failed on a pristine tree, i.e. the suite was red and nobody noticed.
  mkdir -p "$ov/Devel"
  echo '[data]'              > "$ov/.chezmoi.toml.tmpl"
  echo 'projects: []'        > "$ov/Devel/mani.yaml.tmpl"
  cp "$here/../overlay-skeleton/dot_gitignore_global.example" "$ov/dot_gitignore_global"
  # A layer that ships a manifest must carry the trigger that regenerates worktrunk's config from it.
  printf '#!/bin/sh\n# {{ include "Devel/mani.yaml.tmpl" | sha256sum }}\nwt-config-gen\n' \
    > "$ov/run_onchange_after_generate-worktrunk-config.sh.tmpl"
  # The four checks every layer gets have a suite of their own, tests/test-overlay-checks.py.
  for c in leak-patterns settings-merge login-files sending-and-running; do
    printf '%s\tanother suite tests it\n' "$c"
  done > "$ov/CHECKS-LEFT-OUT"
}

# Case A — complete overlay -> exit 0
mk "$tmp/ov"
# This case runs the tool as `sh <file>`: it is the line-2 shell launcher's coverage. Every other case
# runs it with python3, one process launch where `sh <file>` is two.
OVERLAY_SRC="$tmp/ov" sh "$script" >/dev/null 2>&1 && rc=0 || rc=$?
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(A): complete overlay should pass, got ${rc:-0}"; exit 1; }
echo "ok:   complete overlay passes (exit 0)"

# A manifest that the doctor could not check is named in the last line, and the exit status stays 0.
out=$(OVERLAY_SRC="$tmp/ov" FLEET_RECORD="$tmp/not-deployed.yaml" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "$rc" -eq 0 ] || { echo "FAIL(A2): an unchecked manifest must not change the exit status, got $rc"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q '^overlay-doctor: compliant.*NOT CHECKED: the manifest' \
  || { echo "FAIL(A2): a bare compliant with the manifest unchecked"; echo "$out"; exit 1; }
echo "ok:   an unchecked manifest is named beside compliant"

# Case B — missing required (Brewfile.role) -> exit 1, flagged
mk "$tmp/ov"; rm "$tmp/ov/dot_dotlocal/Brewfile.role"
out=$(OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 1 ] || { echo "FAIL(B): missing required should exit 1, got ${rc:-0}"; echo "$out"; exit 1; }
echo "$out" | grep -q 'MISSING .*Brewfile.role' || { echo "FAIL(B): not flagged"; echo "$out"; exit 1; }
echo "ok:   missing required flagged (exit 1)"

# Case C — placeholder sentinel in a required file -> exit 1, flagged PLACEHOLDER
mk "$tmp/ov"; printf '# FIXME(overlay-doctor): fill me\n' >> "$tmp/ov/dot_dotlocal/ssh/config"
out=$(OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 1 ] || { echo "FAIL(C): placeholder should exit 1, got ${rc:-0}"; echo "$out"; exit 1; }
echo "$out" | grep -q 'PLACEHOLDER .*ssh/config' || { echo "FAIL(C): placeholder not flagged"; echo "$out"; exit 1; }
echo "ok:   placeholder flagged (exit 1)"

# Case D — gpgsign=true but no ensure-keys -> exit 1, mentions ensure-keys
mk "$tmp/ov"; printf '[user]\n\tsigningkey = ~/.ssh/x.pub\n[commit]\n\tgpgsign = true\n' > "$tmp/ov/dot_dotlocal/gitconfig"
out=$(OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 1 ] || { echo "FAIL(D): gpgsign=true needs ensure-keys, got ${rc:-0}"; echo "$out"; exit 1; }
echo "$out" | grep -q 'ensure-keys' || { echo "FAIL(D): ensure-keys not flagged"; echo "$out"; exit 1; }
echo "$out" | grep -q 'ensure-keys.*private-layer.md' || { echo "FAIL(D): the line does not name the page"; echo "$out"; exit 1; }
echo "ok:   gpgsign=true requires ensure-keys, and the line names the page (exit 1)"
printf '#!/bin/sh\n# FIXME(overlay-doctor): name the key\n' > "$tmp/ov/private_dot_local/bin/executable_ensure-keys"
out=$(OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 1 ] || { echo "FAIL(D2): an unfilled ensure-keys should exit 1, got ${rc:-0}"; echo "$out"; exit 1; }
echo "$out" | grep -q 'PLACEHOLDER .*ensure-keys' || { echo "FAIL(D2): not flagged"; echo "$out"; exit 1; }
printf '#!/bin/sh\n' > "$tmp/ov/private_dot_local/bin/executable_ensure-keys"
OVERLAY_SRC="$tmp/ov" python3 "$script" >/dev/null 2>&1 || { echo "FAIL(D3): a filled ensure-keys should pass"; exit 1; }
mk "$tmp/ov"; printf '#!/bin/sh\n# FIXME(overlay-doctor): name the key\n' > "$tmp/ov/private_dot_local/bin/executable_ensure-keys"
OVERLAY_SRC="$tmp/ov" python3 "$script" >/dev/null 2>&1 || { echo "FAIL(D4): gpgsign=false needs no ensure-keys"; exit 1; }
echo "ok:   an unfilled ensure-keys is a placeholder where commits are signed, and nothing where they are not"
# A templated gitconfig is read for signing too.
mk "$tmp/ov"; rm "$tmp/ov/dot_dotlocal/gitconfig"
printf '[user]\n\tsigningkey = ~/.ssh/x.pub\n[commit]\n{{ if .signs }}\n\tgpgsign = true\n{{ end }}\n' > "$tmp/ov/dot_dotlocal/gitconfig.tmpl"
out=$(OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 1 ] || { echo "FAIL(D5): gpgsign = true in gitconfig.tmpl needs ensure-keys, got ${rc:-0}"; echo "$out"; exit 1; }
echo "$out" | grep -q 'MISSING .*ensure-keys' || { echo "FAIL(D5): not flagged"; echo "$out"; exit 1; }
echo "ok:   gpgsign = true in a templated gitconfig requires ensure-keys (exit 1)"

# --- Tier T: a layer that ships an input to a base mechanism carries the trigger that re-runs it --
# The base re-runs its generators only when ITS inputs change; an input the layer ships reaches the
# deployed file and never the generated one unless the layer's own run_onchange_ script hashes it.
tcase() { # tcase <label> <expect-rc> <grep-pattern-or-empty>
  out=$(OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?
  [ "${rc:-0}" -eq "$2" ] || { echo "FAIL($1): expected exit $2, got ${rc:-0}"; echo "$out"; exit 1; }
  [ -z "$3" ] || echo "$out" | grep -q "$3" || { echo "FAIL($1): '$3' not reported"; echo "$out"; exit 1; }
  echo "ok:   $1"
}
mk "$tmp/ov"; rm "$tmp/ov/run_onchange_after_generate-worktrunk-config.sh.tmpl"
tcase "T1 manifest without the worktrunk trigger is missing" 1 'MISSING .*generate-worktrunk-config'
mk "$tmp/ov"; printf '#!/bin/sh\nwt-config-gen\n' > "$tmp/ov/run_onchange_after_generate-worktrunk-config.sh.tmpl"
tcase "T2 a trigger that does not hash the manifest is missing" 1 'MISSING .*does not hash Devel/mani.yaml'
mk "$tmp/ov"; echo '[projects."x"]' > "$tmp/ov/dot_dotlocal/worktrunk.toml"
tcase "T3 a worktrunk fragment the trigger does not hash is missing" 1 'MISSING .*does not hash dot_dotlocal/worktrunk.toml'
mk "$tmp/ov"; mkdir -p "$tmp/ov/dot_dotlocal/claude"; printf '#!/bin/sh\necho {}\n' > "$tmp/ov/dot_dotlocal/claude/executable_settings-declared"
tcase "T4 a settings fragment without the merge trigger is missing" 1 'MISSING .*merge-claude-settings'
printf '#!/bin/sh\n# {{ include "dot_dotlocal/claude/executable_settings-declared" | sha256sum }}\n' > "$tmp/ov/run_onchange_after_merge-claude-settings.sh.tmpl"
tcase "T5 a fragment declaring no plugins needs no plugin installer (opt-in)" 0 ''
printf '#!/bin/sh\necho "{\"enabledPlugins\": {}}"\n' > "$tmp/ov/dot_dotlocal/claude/executable_settings-declared"
tcase "T6 a fragment declaring plugins without the installer trigger is missing" 1 'MISSING .*install-claude-plugins'
cp "$tmp/ov/run_onchange_after_merge-claude-settings.sh.tmpl" "$tmp/ov/run_onchange_after_install-claude-plugins.sh.tmpl"
tcase "T7 ...and with it passes" 0 ''
mk "$tmp/ov"; echo 'skill_externals: []' > "$tmp/ov/dot_dotlocal/skill-externals.yaml"
tcase "T8 a skill-externals list without its trigger is missing" 1 'MISSING .*sync-skill-externals'
mk "$tmp/ov"; mkdir -p "$tmp/ov/tests"; echo '#!/bin/sh' > "$tmp/ov/tests/run-all.sh"
tcase "T9 a test suite without a gate is advised, not failed (opt-in: no custom hooks on some machines)" 0 'NOTE .*install-test-gate'
mk "$tmp/ov"; printf 'projects:\n  x:\n    path: x\n    claudeDirSettings:\n      sub: claude/projects/x-sub.json\n' > "$tmp/ov/Devel/mani.yaml.tmpl"
tcase "T10 a manifest declaring only directory settings without the project-settings trigger is missing" 1 'MISSING .*apply-project-claude-settings'
mk "$tmp/ov"; printf 'projects:\n  x:\n    path: x\n    miseTrust: true\n' > "$tmp/ov/Devel/mani.yaml.tmpl"
tcase "T11 a manifest declaring miseTrust without the mise trust trigger is missing" 1 'MISSING .*trust-mise-configs'
printf '#!/bin/sh\n# {{ include "Devel/mani.yaml.tmpl" | sha256sum }}\n' > "$tmp/ov/run_onchange_after_trust-mise-configs.sh.tmpl"
tcase "T12 ...and with it passes" 0 ''
mkdir -p "$tmp/ov/dot_dotlocal/mise"; echo 'override_tool_versions_filenames = ["none"]' > "$tmp/ov/dot_dotlocal/mise/miserc.extra.toml"
tcase "T13 a miserc fragment the trigger does not hash is missing" 1 'MISSING .*trust-mise-configs.* does not hash dot_dotlocal/mise/miserc.extra.toml'
printf '#!/bin/sh\n# {{ include "Devel/mani.yaml.tmpl" | sha256sum }}\n# {{ include "dot_dotlocal/mise/miserc.extra.toml" | sha256sum }}\n' > "$tmp/ov/run_onchange_after_trust-mise-configs.sh.tmpl"
tcase "T14 ...and hashing both passes" 0 ''

# A trigger whose include names a file the layer does not ship: chezmoi cannot render it, so the apply stops.
mk "$tmp/ov"; printf '# {{ include "dot_dotlocal/worktrunk.toml" | sha256sum }}\n' >> "$tmp/ov/run_onchange_after_generate-worktrunk-config.sh.tmpl"
tcase "T15 a trigger that includes a missing file is reported" 1 'MISSING .*generate-worktrunk-config.* includes dot_dotlocal/worktrunk.toml, which this layer does not have'
echo '[projects."x"]' > "$tmp/ov/dot_dotlocal/worktrunk.toml"
tcase "T16 ...and with the file passes" 0 ''
mk "$tmp/ov"; printf '# {{ if stat (joinPath .chezmoi.sourceDir "dot_dotlocal/worktrunk.toml") }}{{ include "dot_dotlocal/worktrunk.toml" | sha256sum }}{{ else }}none{{ end }}\n# {{/* include "gone.toml" */}} and include "prose.toml"\n' >> "$tmp/ov/run_onchange_after_generate-worktrunk-config.sh.tmpl"
tcase "T17 an include behind a stat, in a template comment or in plain text passes" 0 ''
mk "$tmp/ov"; mkdir -p "$tmp/ov/.chezmoiscripts"; printf '# {{ include "dot_dotlocal/gone.yaml" | sha256sum }}\n' > "$tmp/ov/.chezmoiscripts/run_onchange_after_own.sh.tmpl"
tcase "T18 a layer's own trigger is read too" 1 'MISSING .*run_onchange_after_own.sh.tmpl includes dot_dotlocal/gone.yaml'

# Only an include outside every if, with and range block is reported: one inside can be guarded in ways
# that only chezmoi can evaluate.
own() { # own <line>...: a complete layer with one trigger of its own that holds these lines
  mk "$tmp/ov"; printf '%s\n' "$@" > "$tmp/ov/run_onchange_after_own.sh.tmpl"
}
passes() { # passes <label> <line>...
  label=$1; shift; own "$@"
  tcase "$label" 0 ''
  echo "$out" | grep -q 'own.sh.tmpl includes' && { echo "FAIL($label): reported"; echo "$out"; exit 1; }
  :
}
passes "T19 a path held in a variable behind stat passes" \
  '# {{ $p := joinPath .chezmoi.sourceDir "gone.toml" }}{{ if stat $p }}{{ include "gone.toml" }}{{ end }}'
passes "T20 an include inside an OS test passes" \
  '{{- if eq .chezmoi.os "darwin" }}' '# {{ include "gone.toml" }}' '{{- end }}'
passes "T21 an include inside a data switch passes, in every branch" \
  '{{ if get . "a" }}{{ include "gone.a" }}{{ else if get . "b" }}{{ include "gone.b" }}{{ else }}{{ include "gone.c" }}{{ end }}'
passes "T22 an include behind glob or lstat, in with or range, passes" \
  '{{ if glob (joinPath .chezmoi.sourceDir "gone*") }}{{ include "gone.a" }}{{ end }}' \
  '{{ with lstat (joinPath .chezmoi.sourceDir "gone.b") }}{{ include "gone.b" }}{{ end }}' \
  '{{ range glob "gone*" }}{{ if true }}x{{ end }}{{ include "gone.c" }}{{ end }}'
passes "T23 the word include in a string or in plain text passes" \
  '# {{ "include \"gone\" }}" }} {{ `include "gone"` }} include "gone"'
own '# {{ if true }}x{{ end }}' '# {{ include "gone.toml" }}'
tcase "T24 an include after a block has ended is reported" 1 'MISSING .*own.sh.tmpl includes gone.toml'
own '# {{ include `gone.toml` }}'
tcase "T25 an include with backticks is reported" 1 'MISSING .*own.sh.tmpl includes gone.toml'
own '# {{ include (joinPath .chezmoi.sourceDir "dot_dotlocal" "gone.toml") | sha256sum }}'
tcase "T26 an include of a joinPath under the source is reported" 1 'MISSING .*own.sh.tmpl includes dot_dotlocal/gone.toml'
own '# {{- includeTemplate "gone" . -}}'
tcase "T27 an includeTemplate of a missing template is reported" 1 'MISSING .*own.sh.tmpl includes gone,'
mkdir -p "$tmp/ov/.chezmoitemplates"; echo x > "$tmp/ov/.chezmoitemplates/gone"
tcase "T28 ...and with the template under .chezmoitemplates passes" 0 ''
own '# {{ stat (joinPath .chezmoi.sourceDir "gone.toml") }}' '# {{ include "gone.toml" }}'
tcase "T29 a path that is only in a stat elsewhere is reported" 1 'MISSING .*own.sh.tmpl includes gone.toml'
own '# {{ .x }}'; mkdir -p "$tmp/ov/tests/fixtures"
printf '# {{ include "gone.toml" }}\n' > "$tmp/ov/tests/fixtures/run_onchange_after_fixture.sh.tmpl"
tcase "T30 a fixture template that nothing ignores is reported" 1 'MISSING .*run_onchange_after_fixture.sh.tmpl includes gone.toml'
printf '# comment\ntests/   # fixtures\n' > "$tmp/ov/.chezmoiignore"
tcase "T31 ...and one that .chezmoiignore keeps from deploying passes" 0 ''
printf 'tests/**\n' > "$tmp/ov/.chezmoiignore"
tcase "T32 ...by a glob too" 0 ''
printf '{{ if eq .chezmoi.os "darwin" }}\ntests\n{{ end }}\n' > "$tmp/ov/.chezmoiignore"
tcase "T33 ...but not by a line that only one machine reads" 1 'MISSING .*run_onchange_after_fixture'
printf 'tests\n!tests/fixtures/**\n' > "$tmp/ov/.chezmoiignore"
tcase "T34 ...nor where a later line takes it back" 1 'MISSING .*run_onchange_after_fixture'

# --- --triggers: Tier T alone, for the layer's commit gate. It must fail on exactly what Tier T fails
# on, and on nothing else: a commit is judged by the source, never by a missing Tier B piece or the
# machine's deployed state, which the full audit also reads.
ttcase() { # ttcase <label> <expect-rc> <grep-pattern-or-empty>
  out=$(OVERLAY_SRC="$tmp/ov" python3 "$script" --triggers 2>&1) && rc=0 || rc=$?
  [ "${rc:-0}" -eq "$2" ] || { echo "FAIL($1): expected exit $2, got ${rc:-0}"; echo "$out"; exit 1; }
  [ -z "$3" ] || echo "$out" | grep -q "$3" || { echo "FAIL($1): '$3' not reported"; echo "$out"; exit 1; }
  echo "ok:   $1"
}
mk "$tmp/ov"
ttcase "TT1 --triggers passes a complete overlay" 0 'every input the layer ships has its trigger'
rm "$tmp/ov/dot_dotlocal/Brewfile.role"
ttcase "TT2 --triggers does not judge a missing Tier B piece" 0 ''
echo "$out" | grep -q 'Brewfile' && { echo "FAIL(TT2): --triggers reported a Tier B piece"; echo "$out"; exit 1; }
mk "$tmp/ov"; printf 'projects:\n  x:\n    path: x\n    miseTrust: true\n' > "$tmp/ov/Devel/mani.yaml.tmpl"
printf '#!/bin/sh\n# {{ include "Devel/mani.yaml.tmpl" | sha256sum }}\n' > "$tmp/ov/run_onchange_after_trust-mise-configs.sh.tmpl"
mkdir -p "$tmp/ov/dot_dotlocal/mise"; echo 'x = 1' > "$tmp/ov/dot_dotlocal/mise/miserc.extra.toml"
ttcase "TT3 --triggers fails one input its trigger does not hash" 1 'MISSING .*trust-mise-configs.* does not hash dot_dotlocal/mise/miserc.extra.toml'
mk "$tmp/ov"; rm "$tmp/ov/run_onchange_after_generate-worktrunk-config.sh.tmpl"
ttcase "TT4 --triggers fails a missing trigger" 1 'MISSING .*generate-worktrunk-config'
mk "$tmp/ov"; printf '# {{ include "dot_dotlocal/worktrunk.toml" | sha256sum }}\n' >> "$tmp/ov/run_onchange_after_generate-worktrunk-config.sh.tmpl"
ttcase "TT4b --triggers fails a trigger that includes a missing file" 1 'MISSING .* includes dot_dotlocal/worktrunk.toml'
out=$(OVERLAY_SRC="$tmp/nope" python3 "$script" --triggers 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 2 ] || { echo "FAIL(TT5): --triggers with no overlay should exit 2, got ${rc:-0}"; echo "$out"; exit 1; }
echo "ok:   TT5 --triggers with no overlay exits 2"
out=$(OVERLAY_SRC="$tmp/ov" python3 "$script" --no-such-flag 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 2 ] || { echo "FAIL(TT6): an unknown argument should exit 2, got ${rc:-0}"; echo "$out"; exit 1; }
echo "ok:   TT6 an unknown argument exits 2"

# --- Tier P: every overlay file carries a reason to be private, or is reported as a candidate to move
# to the base. ADVISORY: it never changes the exit code, so an overlay written before the list existed
# keeps passing while its report doubles as the list of what to move.
mk "$tmp/ov"
out=$(OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(P1): no reason list must not fail the doctor, got ${rc:-0}"; echo "$out"; exit 1; }
echo "$out" | grep -q 'Tier P.*no PRIVATE-REASONS' || { echo "FAIL(P1): missing list not reported"; echo "$out"; exit 1; }
echo "ok:   no reason list is reported, not failed"

mk "$tmp/ov"
printf '# target-glob<TAB>reason<TAB>why\n.dotlocal/gitconfig\tidentity\tname and signing key\n.dotlocal/ssh/*\tinfra\thome hosts\n' > "$tmp/ov/PRIVATE-REASONS"
printf 'PRIVATE-REASONS\n' > "$tmp/ov/.chezmoiignore"
out=$(OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(P2): unreasoned files must not fail the doctor, got ${rc:-0}"; echo "$out"; exit 1; }
echo "$out" | grep -q 'UNREASONED  .dotlocal/Brewfile.role' || { echo "FAIL(P2): unlisted file not reported"; echo "$out"; exit 1; }
echo "$out" | grep -q 'UNREASONED  .dotlocal/gitconfig' && { echo "FAIL(P2): listed file reported"; echo "$out"; exit 1; }
echo "$out" | grep -q 'UNREASONED  .dotlocal/ssh/config' && { echo "FAIL(P2): glob-listed file reported"; echo "$out"; exit 1; }
echo "$out" | grep -q 'UNREASONED  PRIVATE-REASONS' && { echo "FAIL(P2): the ignored list itself counted"; echo "$out"; exit 1; }
echo "ok:   unlisted files reported; listed, glob-listed and ignored ones are not"

printf '.dotlocal/Brewfile.role\tpreference\tnot a reason\n' >> "$tmp/ov/PRIVATE-REASONS"
out=$(OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?
echo "$out" | grep -q "BADREASON   .dotlocal/Brewfile.role.*preference" || { echo "FAIL(P3): unknown reason not reported"; echo "$out"; exit 1; }
echo "$out" | grep -q 'UNREASONED  .dotlocal/Brewfile.role' && { echo "FAIL(P3): bad-reason file also counted as unlisted"; echo "$out"; exit 1; }
echo "ok:   a reason outside the five is reported"

# Tier P and the collision check read TARGET paths: a source's `.tmpl` suffix is not part of the target,
# and a `.`-prefixed source entry (the repository's .gitignore) is never deployed.
mk "$tmp/ov"
printf '.dotlocal/zshenv\tsecrets\tx\n' > "$tmp/ov/PRIVATE-REASONS"
printf 'PRIVATE-REASONS\n' > "$tmp/ov/.chezmoiignore"
printf 'node_modules\n' > "$tmp/ov/.gitignore"
out=$(OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) || true
echo "$out" | grep -q 'UNREASONED  .dotlocal/zshenv' && { echo "FAIL(P4): a .tmpl source not matched by its target"; echo "$out"; exit 1; }
echo "$out" | grep -q 'UNREASONED  \.gitignore$' && { echo "FAIL(P4): a dot-prefixed source entry counted"; echo "$out"; exit 1; }
echo "ok:   a .tmpl source is matched by its target; dot-prefixed source entries are not deployed"
mk "$tmp/ovt"; bst="$tmp/baset"; mkdir -p "$bst/dot_config/demo" "$tmp/ovt/dot_config/demo"
echo 'base' > "$bst/dot_config/demo/thing.conf"
echo 'overlay' > "$tmp/ovt/dot_config/demo/thing.conf.tmpl"
out=$(OVERLAY_SRC="$tmp/ovt" BASE_SRC="$bst" python3 "$script" 2>&1) && rc=0 || rc=$?
echo "$out" | grep -q "co-owned file '.config/demo/thing.conf'" || { echo "FAIL(P5): a plain file and a template of the same target not flagged"; echo "$out"; exit 1; }
echo "ok:   a plain file in one layer and a template of the same target in the other are a collision"

# --- Machine assessment (advisory): versions, tools and capabilities, never values or private paths.
fakebin="$tmp/fakebin"; mkdir -p "$fakebin"
printf '#!/bin/sh\n[ "$1" = "--version" ] && { echo "git version 2.50.1"; exit 0; }\nexec %s "$@"\n' "$(command -v git)" > "$fakebin/git"; chmod +x "$fakebin/git"
out=$(OVERLAY_SRC="$tmp/nope" python3 "$script" --machine 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(M1): --machine must run without an overlay and exit 0, got ${rc:-0}"; echo "$out"; exit 1; }
echo "$out" | grep -q 'machine assessment' || { echo "FAIL(M1): no assessment section"; echo "$out"; exit 1; }
echo "ok:   --machine runs with no overlay"
out=$(PATH="$fakebin:$PATH" OVERLAY_SRC="$tmp/nope" python3 "$script" --machine 2>&1) || true
echo "$out" | grep -q 'git .*2\.50\.1.*older than 2\.54' || { echo "FAIL(M2): an old git not flagged"; echo "$out"; exit 1; }
echo "ok:   a git older than 2.54 is flagged (configured hooks skipped)"
# The boundary itself: 2.54.0 is the first git that runs configured hooks, so 2.53.9 is flagged and
# 2.54.0 and a later major are not. (2.50.1 above passes a threshold anywhere from 2.51 up.)
for gver in 2.53.9 2.54.0 3.0.0; do
  printf '#!/bin/sh\n[ "$1" = "--version" ] && { echo "git version %s"; exit 0; }\nexec %s "$@"\n' "$gver" "$(command -v git)" > "$fakebin/git"
  out=$(PATH="$fakebin:$PATH" OVERLAY_SRC="$tmp/nope" python3 "$script" --machine 2>&1) || true
  case "$gver" in
    2.53.9) want="  git                   2.53.9 -- older than 2.54: configured hooks (the secret scan, the co-author trailer) are skipped silently" ;;
    2.54.0) want="  git                   2.54.0 (configured hooks supported)" ;;
    3.0.0)  want="  git                   3.0.0 (configured hooks supported)" ;;
  esac
  printf '%s\n' "$out" | grep -qxF "$want" || { echo "FAIL(M2b): git $gver is not reported as '$want'"; echo "$out"; exit 1; }
done
printf '#!/bin/sh\n[ "$1" = "--version" ] && { echo "git version 2.50.1"; exit 0; }\nexec %s "$@"\n' "$(command -v git)" > "$fakebin/git"
echo "ok:   the 2.54 boundary: 2.53.9 is flagged, 2.54.0 and 3.0.0 are not"
out=$(OVERLAY_SRC="$tmp/nope" python3 "$script" --machine 2>&1) || true
echo "$out" | grep -q 'configured hooks fire *yes' || { echo "FAIL(M3): configured hooks not seen firing on this git"; echo "$out"; exit 1; }
echo "ok:   configured hooks are seen firing"
out=$(ASSESS_TOOLS="git no-such-tool-ccx" OVERLAY_SRC="$tmp/nope" python3 "$script" --machine 2>&1) || true
echo "$out" | grep -q 'missing *no-such-tool-ccx' || { echo "FAIL(M4): a missing tool not reported"; echo "$out"; exit 1; }
echo "ok:   a missing tool is reported"
printf '{"permissions":{"deny":["SECRETVALUE-ccx"]},"hooks":{},"env":{"X":"SECRETVALUE-ccx"}}\n' > "$tmp/managed.json"
out=$(ASSESS_MANAGED_SETTINGS="$tmp/managed.json" OVERLAY_SRC="$tmp/nope" python3 "$script" --machine 2>&1) || true
echo "$out" | grep -q 'managed settings keys *env hooks permissions' || { echo "FAIL(M5): managed key names not listed"; echo "$out"; exit 1; }
echo "$out" | grep -q 'SECRETVALUE' && { echo "FAIL(M5): a managed value leaked into the report"; echo "$out"; exit 1; }
echo "ok:   managed settings key names listed, values never"
# A tool resolved from under the home directory is named ~-relative, never by its full path.
# Measured 2026-11-10: run under `fleet-slot wait`, python3 resolved to a uv environment under
# ~/.cache, and its full path in the report failed M6 below inside publish-check.
hh="$tmp/hh"; mkdir -p "$hh/bin"; ln -s "$(command -v python3)" "$hh/bin/python3"
out=$(HOME="$hh" PATH="$hh/bin:$PATH" OVERLAY_SRC="$tmp/nope" python3 "$script" --machine 2>&1) || true
echo "$out" | grep -q "$hh" && { echo "FAIL(M7): a tool under the home directory is named by its full path"; echo "$out"; exit 1; }
echo "$out" | grep -q 'python3 .*(~/bin/python3)' || { echo "FAIL(M7): python3 under the home directory not named ~-relative"; echo "$out"; exit 1; }
echo "ok:   a tool under the home directory is named ~-relative"
echo "$out" | grep -q 'python3 for the tools .*(/usr/bin/python3)' || { echo "FAIL(M7b): the Python the base's tools name is not the one reported for them"; echo "$out"; exit 1; }
echo "ok:   the tools' python3 is reported apart from the one on PATH"
# mise's shims that shadow a system binary: a privilege tool approving one exact path refuses the shim.
# Names only. A shim-only name, a non-executable system file and a non-executable shim are not
# listed; a name in two system directories (merged /usr: /bin -> /usr/bin) is listed once, and one
# only in the second directory is listed.
sh_s="$tmp/shims"; sh_a="$tmp/sysa"; sh_b="$tmp/sysb"; mkdir -p "$sh_s" "$sh_a" "$sh_b"
for n in keytool java onlyshim plainsys deadshim inbonly; do printf '#!/bin/sh\n' > "$sh_s/$n"; done
chmod +x "$sh_s/keytool" "$sh_s/java" "$sh_s/onlyshim" "$sh_s/plainsys" "$sh_s/inbonly"
for n in keytool java deadshim; do printf '#!/bin/sh\n' > "$sh_a/$n"; chmod +x "$sh_a/$n"; done
printf 'x\n' > "$sh_a/plainsys"; cp -p "$sh_a/java" "$sh_b/java"; cp -p "$sh_a/java" "$sh_b/inbonly"
want="  mise shims over system inbonly java keytool -- an exact-path elevation rule refuses these through the shim; name the system path (sudo /usr/bin/<name>)"
out=$(DOTFILES_MISE_SHIMS="$sh_s" ASSESS_SYSTEM_BIN="$sh_a $sh_b" OVERLAY_SRC="$tmp/nope" python3 "$script" --machine 2>&1) || true
printf '%s\n' "$out" | grep -qxF "$want" || { echo "FAIL(M8): the shadowing shims are not listed as '$want'"; echo "$out"; exit 1; }
out=$(DOTFILES_MISE_SHIMS="$sh_s" ASSESS_SYSTEM_BIN="$sh_b/none" OVERLAY_SRC="$tmp/nope" python3 "$script" --machine 2>&1) || true
printf '%s\n' "$out" | grep -qxF "  mise shims over system none" || { echo "FAIL(M8): no overlap is not reported as none"; echo "$out"; exit 1; }
out=$(DOTFILES_MISE_SHIMS= ASSESS_SYSTEM_BIN="$sh_a" OVERLAY_SRC="$tmp/nope" python3 "$script" --machine 2>&1) || true
printf '%s\n' "$out" | grep -q 'mise shims' && { echo "FAIL(M8): a line where mise is not active"; echo "$out"; exit 1; }
echo "ok:   mise shims shadowing a system binary are listed by name, once; none says none; inactive says nothing"
out=$(OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) || true
mk "$tmp/ov"; out=$(OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) || true
echo "$out" | grep -q 'machine assessment' || { echo "FAIL(M6): the full run does not include the assessment"; echo "$out"; exit 1; }
echo "$out" | grep -q "$HOME" && { echo "FAIL(M6): the home directory appears in the report"; echo "$out"; exit 1; }
echo "ok:   the full run includes the assessment, with no home-directory paths"

# Case E — no overlay source dir -> exit 2
out=$(OVERLAY_SRC="$tmp/nope" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 2 ] || { echo "FAIL(E): missing overlay dir should exit 2, got ${rc:-0}"; echo "$out"; exit 1; }
echo "ok:   missing overlay dir -> exit 2"

# ---- cross-layer safety (base <-> overlay), with a hermetic fake BASE_SRC ----
mkbase() { b="$1"; rm -rf "$b"; mkdir -p "$b/private_dot_local/bin" "$b/dot_config"; }  # clean, agrees w/ mk overlay

# Case F — the overlay's exact_ directory covers a target the base also manages (a deletion vector:
# each overlay apply deletes the base's file there) -> exit 1, the entry and the base's file named.
mk "$tmp/ov"; mkbase "$tmp/base"; mkdir -p "$tmp/ov/exact_dot_somewhere" "$tmp/base/dot_somewhere"
echo x > "$tmp/base/dot_somewhere/x"
out=$(OVERLAY_SRC="$tmp/ov" BASE_SRC="$tmp/base" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 1 ] || { echo "FAIL(F): exact_ over a base file should exit 1, got ${rc:-0}"; echo "$out"; exit 1; }
echo "$out" | grep -qF "  CONFLICT    overlay exact_dot_somewhere: exact_ on ~/.somewhere, where the base manages ~/.somewhere/x" \
  || { echo "FAIL(F): the exact_ entry and the base file under it not named"; echo "$out"; exit 1; }
echo "ok:   F an overlay exact_ over a base file is flagged with both named (exit 1)"

# Case F2 — the mirror: the base holds the exact_ entry and the overlay manages a file below it.
mk "$tmp/ov"; mkbase "$tmp/base"; mkdir -p "$tmp/base/exact_dot_somewhere" "$tmp/ov/dot_somewhere"
echo y > "$tmp/ov/dot_somewhere/y"
out=$(OVERLAY_SRC="$tmp/ov" BASE_SRC="$tmp/base" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 1 ] || { echo "FAIL(F2): a base exact_ over an overlay file should exit 1, got ${rc:-0}"; echo "$out"; exit 1; }
echo "$out" | grep -qF "  CONFLICT    base exact_dot_somewhere: exact_ on ~/.somewhere, where the overlay manages ~/.somewhere/y" \
  || { echo "FAIL(F2): the base's exact_ entry and the overlay file under it not named"; echo "$out"; exit 1; }
echo "ok:   F2 a base exact_ over an overlay file is flagged with both named (exit 1)"

# Case F3 — an exact_ folder only the overlay owns (how a withdrawn file there gets removed) passes,
# and is still listed on one informational line.
mk "$tmp/ov"; mkbase "$tmp/base"; mkdir -p "$tmp/ov/exact_dot_somewhere"; echo z > "$tmp/ov/exact_dot_somewhere/z"
out=$(OVERLAY_SRC="$tmp/ov" BASE_SRC="$tmp/base" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(F3): an exact_ folder only the overlay owns should exit 0, got ${rc:-0}"; echo "$out"; exit 1; }
echo "$out" | grep -qF "  ok          overlay exact_dot_somewhere: exact_ on ~/.somewhere, which only this layer manages" \
  || { echo "FAIL(F3): the informational line not printed"; echo "$out"; exit 1; }
echo "ok:   F3 an exact_ folder only the overlay owns passes, listed on an informational line (exit 0)"

# Case F4 — an exact_ entry under a dot-named folder (a stale worktree copy) is never deployed by
# chezmoi, so it is neither flagged nor listed, even where the base manages its would-be target.
mk "$tmp/ov"; mkbase "$tmp/base"; mkdir -p "$tmp/ov/.claude/worktrees/w/exact_dot_somewhere" "$tmp/base/dot_somewhere"
echo x > "$tmp/base/dot_somewhere/x"
out=$(OVERLAY_SRC="$tmp/ov" BASE_SRC="$tmp/base" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(F4): an exact_ under a dot-named folder should exit 0, got ${rc:-0}"; echo "$out"; exit 1; }
echo "$out" | grep -q 'exact_dot_somewhere' && { echo "FAIL(F4): an entry under a dot-named folder listed"; echo "$out"; exit 1; }
echo "ok:   F4 an exact_ under a dot-named folder is skipped (exit 0)"

# Case F5 — the base's external has its key under the overlay's exact_ target -> exit 1, key named.
mk "$tmp/ov"; mkbase "$tmp/base"; mkdir -p "$tmp/ov/exact_dot_somewhere"
printf '[".somewhere/thing"]\n    type = "git-repo"\n    url = "https://example.invalid/r.git"\n' > "$tmp/base/.chezmoiexternal.toml"
out=$(OVERLAY_SRC="$tmp/ov" BASE_SRC="$tmp/base" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 1 ] || { echo "FAIL(F5): exact_ over a base external should exit 1, got ${rc:-0}"; echo "$out"; exit 1; }
echo "$out" | grep -qF "  CONFLICT    overlay exact_dot_somewhere: exact_ on ~/.somewhere, where the base manages ~/.somewhere/thing" \
  || { echo "FAIL(F5): the base external's key under the exact_ target not named"; echo "$out"; exit 1; }
echo "ok:   F5 an overlay exact_ over a base external's key is flagged with the key named (exit 1)"

# Case G — base + overlay co-own ~/.local with CONFLICTING attrs (base plain vs overlay private_) -> exit 1.
mk "$tmp/ov"; b="$tmp/base"; rm -rf "$b"; mkdir -p "$b/dot_local/bin" "$b/dot_config"
out=$(OVERLAY_SRC="$tmp/ov" BASE_SRC="$b" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 1 ] || { echo "FAIL(G): attr conflict should exit 1, got ${rc:-0}"; echo "$out"; exit 1; }
echo "$out" | grep -q "CONFLICT.*'~/.local'" || { echo "FAIL(G): .local conflict not flagged"; echo "$out"; exit 1; }
echo "$out" | grep -q "^  CONFLICT    directory '~/.local' is managed by both layers with different attributes" \
  || { echo "FAIL(G): the conflict is not reported as an indented CONFLICT line"; echo "$out"; exit 1; }
# The report names the fix: the overlay's entry renamed to the base's name for the same target.
_ovl=$(cd "$tmp/ov" && find . -maxdepth 1 -type d -name '*dot_local' | sed 's|^\./||' | head -1)
echo "$out" | grep -qF "git mv '$_ovl' 'dot_local'" || { echo "FAIL(G): the fix (git mv '$_ovl' 'dot_local') not named"; echo "$out"; exit 1; }
echo "ok:   co-owned dir attribute conflict flagged (exit 1), with the rename that fixes it"

# Case G2 — the conflict one level down (~/.local/bin private in the overlay only): the suggested
# rename keeps the parent's name and changes only the conflicting component.
mk "$tmp/ov"; b="$tmp/base"; rm -rf "$b"; mkdir -p "$b/private_dot_local/bin" "$b/dot_config"
_par=$(cd "$tmp/ov" && find . -maxdepth 1 -type d -name '*dot_local' | sed 's|^\./||' | head -1)
[ -n "$_par" ] || { mkdir -p "$tmp/ov/private_dot_local"; _par=private_dot_local; }
rm -rf "$tmp/ov/$_par"; mkdir -p "$tmp/ov/private_dot_local/private_bin"
out=$(OVERLAY_SRC="$tmp/ov" BASE_SRC="$b" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 1 ] || { echo "FAIL(G2): nested attr conflict should exit 1, got ${rc:-0}"; echo "$out"; exit 1; }
echo "$out" | grep -qF "git mv 'private_dot_local/private_bin' 'private_dot_local/bin'" || { echo "FAIL(G2): nested fix not named"; echo "$out"; exit 1; }
echo "ok:   nested co-owned dir conflict flagged with the rename of that component only"

# Case R — the overlay's source root is moved by .chezmoiroot: its entries are read from that root,
# so a co-owned ~/.local conflict under it is still found (it was invisible before).
mk "$tmp/ovr"; mkdir -p "$tmp/ovroot"; rm -rf "$tmp/ovroot/home"; mv "$tmp/ovr" "$tmp/ovroot/home"
echo home > "$tmp/ovroot/.chezmoiroot"
b="$tmp/base"; rm -rf "$b"; mkdir -p "$b/dot_local/bin" "$b/dot_config"
out=$(OVERLAY_SRC="$tmp/ovroot" BASE_SRC="$b" python3 "$script" 2>&1) && rc=0 || rc=$?
echo "$out" | grep -q "moves the source root to home" || { echo "FAIL(R): .chezmoiroot not honored"; echo "$out"; exit 1; }
echo "$out" | grep -q "CONFLICT.*'~/.local'" || { echo "FAIL(R): conflict under a moved source root not found"; echo "$out"; exit 1; }
echo "ok:   .chezmoiroot honored; a conflict under the moved root is found"

# Case X — an overlay external cloning into ~/.local/share makes chezmoi create ~/.local plain
# (0755) against a base that declares it private: found, with the .keep that fixes it; and the fix
# itself clears it.
mk "$tmp/ov"; rm -rf "$tmp/ov/private_dot_local"
printf '[".local/share/thing"]\n    type = "git-repo"\n    url = "https://example.invalid/r.git"\n' > "$tmp/ov/.chezmoiexternal.toml"
b="$tmp/base"; rm -rf "$b"; mkdir -p "$b/private_dot_local/bin" "$b/dot_config"
out=$(OVERLAY_SRC="$tmp/ov" BASE_SRC="$b" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 1 ] || { echo "FAIL(X): external-parent conflict should exit 1, got ${rc:-0}"; echo "$out"; exit 1; }
echo "$out" | grep -q "CONFLICT.*'~/.local'.*parent of an external" || { echo "FAIL(X): conflict from an external's parent not found"; echo "$out"; exit 1; }
echo "$out" | grep -qF "touch 'private_dot_local/.keep'" || { echo "FAIL(X): the .keep fix not named"; echo "$out"; exit 1; }
mkdir -p "$tmp/ov/private_dot_local"; : > "$tmp/ov/private_dot_local/.keep"
out=$(OVERLAY_SRC="$tmp/ov" BASE_SRC="$b" python3 "$script" 2>&1) && rc=0 || rc=$?
echo "$out" | grep -q "CONFLICT.*'~/.local'" && { echo "FAIL(X): the declared directory is still reported"; echo "$out"; exit 1; }
rm -f "$tmp/ov/.chezmoiexternal.toml"
echo "ok:   an external's implied parent conflicting with the base is found, with its fix; the fix clears it"

# Case H — clean fake base + complete overlay, agreeing attrs -> exit 0, NO false-positive CONFLICT.
mk "$tmp/ov"; mkbase "$tmp/base"
out=$(OVERLAY_SRC="$tmp/ov" BASE_SRC="$tmp/base" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(H): clean cross-layer should exit 0, got ${rc:-0}"; echo "$out"; exit 1; }
if echo "$out" | grep -q 'CONFLICT'; then echo "FAIL(H): false-positive CONFLICT"; echo "$out"; exit 1; fi
echo "ok:   clean cross-layer passes, no false positive (exit 0)"


# Case E — required pieces authored as chezmoi TEMPLATES (.tmpl) are still provisioned.
# The real home overlay holds Brewfile.role.tmpl and ssh/config.tmpl, and the doctor reported
# BOTH as MISSING on a fully-provisioned overlay, exiting 1. An audit that cries wolf on a
# correct setup is worse than none: it trains you to ignore it.
mk "$tmp/ovt"
mv "$tmp/ovt/dot_dotlocal/Brewfile.role" "$tmp/ovt/dot_dotlocal/Brewfile.role.tmpl"
mv "$tmp/ovt/dot_dotlocal/ssh/config"    "$tmp/ovt/dot_dotlocal/ssh/config.tmpl"
out=$(OVERLAY_SRC="$tmp/ovt" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "$rc" -eq 0 ] || { echo "FAIL(E): .tmpl-authored overlay reported non-compliant (exit $rc)"; echo "$out"; exit 1; }
echo "$out" | grep -q 'MISSING' && { echo "FAIL(E): .tmpl pieces flagged MISSING"; echo "$out"; exit 1; }
echo "ok:   required pieces authored as .tmpl are recognized"

# Case F — the SAME TARGET FILE owned by both layers must be flagged.
# The header promises "their managed sets must stay disjoint", but only directory ATTRIBUTES
# were ever compared -- a co-owned FILE sailed through as last-apply-wins with no diagnostic,
# which is precisely the silent-loss class this section exists to prevent.
mk "$tmp/ovf"
bs="$tmp/basef"; mkdir -p "$bs/dot_config/demo" "$tmp/ovf/dot_config/demo"
echo 'base version'    > "$bs/dot_config/demo/thing.conf"
echo 'overlay version' > "$tmp/ovf/dot_config/demo/thing.conf"
out=$(OVERLAY_SRC="$tmp/ovf" BASE_SRC="$bs" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 1 ] || { echo "FAIL(F): co-owned file not flagged (exit ${rc:-0})"; echo "$out"; exit 1; }
echo "$out" | grep -q "co-owned" || { echo "FAIL(F): no co-owned file message"; echo "$out"; exit 1; }
echo "ok:   the same target file owned by both layers is flagged"

# Case F2 — the Nx workspace, which runs from the source tree only, is never a target, in either tree. Both trees hold
# the same node_modules/, tools/, package.json and nx.json paths; were they walked as targets, each
# would be a co-owned file. (Walking node_modules/ was also what made this suite slow.)
mk "$tmp/ovn"; bsn="$tmp/basen"
for d in "$bsn" "$tmp/ovn"; do
  mkdir -p "$d/node_modules/demo" "$d/tools/nx"
  echo x > "$d/node_modules/demo/index.js"; echo x > "$d/tools/nx/suites.js"
  echo '{}' > "$d/package.json"; echo '{}' > "$d/package-lock.json"; echo '{}' > "$d/nx.json"
done
out=$(OVERLAY_SRC="$tmp/ovn" BASE_SRC="$bsn" python3 "$script" 2>&1) && rc=0 || rc=$?
echo "$out" | grep -q "co-owned" && { echo "FAIL(F2): the Nx workspace was walked as deployed targets"; echo "$out"; exit 1; }
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(F2): exit ${rc:-0} on trees that differ only in the Nx workspace"; echo "$out"; exit 1; }
echo "ok:   the Nx workspace is not a target in either tree"

# Case G — chezmoi METADATA present in both trees is not a collision (it is never a target).
mk "$tmp/ovg"; bs2="$tmp/baseg"; mkdir -p "$bs2"
printf 'README.md\n' > "$bs2/.chezmoiignore"; printf 'README.md\n' > "$tmp/ovg/.chezmoiignore"
out=$(OVERLAY_SRC="$tmp/ovg" BASE_SRC="$bs2" python3 "$script" 2>&1) && rc=0 || rc=$?
echo "$out" | grep -q 'co-owned file' && { echo "FAIL(G): metadata false-positived"; echo "$out"; exit 1; }
echo "ok:   chezmoi metadata in both trees is not a collision"

# Case G2 — a chezmoi SCRIPT of the same name in both trees is not a collision: a run_ script is
# executed by its own instance and deployed nowhere. This false collision failed the real, correct
# overlay (both trees carry run_onchange_after_generate-worktrunk-config.sh.tmpl).
mk "$tmp/ovs"; bs4="$tmp/bases"; mkdir -p "$bs4"
echo '#!/bin/sh' > "$bs4/run_onchange_after_generate-x.sh.tmpl"
echo '#!/bin/sh' > "$tmp/ovs/run_onchange_after_generate-x.sh.tmpl"
out=$(OVERLAY_SRC="$tmp/ovs" BASE_SRC="$bs4" python3 "$script" 2>&1) && rc=0 || rc=$?
echo "$out" | grep -q 'co-owned file' && { echo "FAIL(G2): same-named run_ scripts false-positived"; echo "$out"; exit 1; }
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(G2): same-named run_ scripts should not fail the doctor, got ${rc:-0}"; echo "$out"; exit 1; }
echo "ok:   same-named run_ scripts in both trees are not a collision"

# Case H — a file both trees carry but BOTH .chezmoiignore (agent context, repo docs) is not a
# collision: it is never deployed, so there is nothing to win last. This false-positived on the
# real trees (CLAUDE.md) the moment case F's check went in.
mk "$tmp/ovh"; bs3="$tmp/baseh"; mkdir -p "$bs3"
printf 'CLAUDE.md\n' > "$bs3/.chezmoiignore"; printf 'CLAUDE.md\n' > "$tmp/ovh/.chezmoiignore"
echo 'ctx' > "$bs3/CLAUDE.md"; echo 'ctx' > "$tmp/ovh/CLAUDE.md"
out=$(OVERLAY_SRC="$tmp/ovh" BASE_SRC="$bs3" python3 "$script" 2>&1) && rc=0 || rc=$?
echo "$out" | grep -q 'co-owned file' && { echo "FAIL(H): ignored file reported as a collision"; echo "$out"; exit 1; }
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(H): unexpected non-zero exit ${rc:-0}"; echo "$out"; exit 1; }
echo "ok:   a file both trees ignore is not a collision"

# Case I — the destructive summary must not present template control lines as removal targets,
# and must say whether a guarded entry applies HERE. It printed '{{ if ... }}' / '{{ end }}' as
# if they were paths, in the one summary whose job is to warn before a deletion.
mk "$tmp/ovi"
printf '.dotlocal/always\n{{ if not .someFlag }}\n.dotlocal/guarded\n{{ end }}\n' > "$tmp/ovi/.chezmoiremove"
out=$(OVERLAY_SRC="$tmp/ovi" python3 "$script" 2>&1) || true
echo "$out" | grep -q 'removes.*{{' && { echo "FAIL(I): template control line shown as a target"; echo "$out"; exit 1; }
echo "$out" | grep -q 'removes.*\.dotlocal/always.*ALWAYS' || { echo "FAIL(I): unguarded entry not marked ALWAYS"; echo "$out"; exit 1; }
echo "$out" | grep -q 'removes.*\.dotlocal/guarded.*ONLY IF' || { echo "FAIL(I): guarded entry not marked conditional"; echo "$out"; exit 1; }
echo "ok:   destructive summary distinguishes always-removed from conditional"

# --- Tier S: the skills layer (ADR-promised check that was never built) ---

mkskills() { # $1=base $2=overlay : a base skill pointing at an overlay fragment
  mkdir -p "$1/dot_claude/skills/demo" "$2/dot_dotlocal/skills"
  printf -- '---\nname: demo\n---\nGeneric half.\nIf `~/.dotlocal/skills/demo.md` exists, read it.\n' \
    > "$1/dot_claude/skills/demo/SKILL.md"
}

# Case J — a base skill whose fragment the overlay supplies: reported OK, non-gating.
mk "$tmp/ovj"; bj="$tmp/basej"; mkskills "$bj" "$tmp/ovj"
echo 'domain half' > "$tmp/ovj/dot_dotlocal/skills/demo.md"
out=$(OVERLAY_SRC="$tmp/ovj" BASE_SRC="$bj" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(J): satisfied fragment should not gate (exit ${rc:-0})"; echo "$out"; exit 1; }
echo "$out" | grep -q 'Tier S.*demo' || { echo "FAIL(J): skills tier not reported"; echo "$out"; exit 1; }
echo "ok:   Tier S reports a satisfied hybrid fragment"

# Case K — the fragment is MISSING: warned, but not a hard failure (per the ADR: an optional
# capability's missing fragment is not fatal; the public half still stands alone).
mk "$tmp/ovk"; bk="$tmp/basek"; mkskills "$bk" "$tmp/ovk"
out=$(OVERLAY_SRC="$tmp/ovk" BASE_SRC="$bk" python3 "$script" 2>&1) && rc=0 || rc=$?
echo "$out" | grep -q 'WARN.*demo.md' || { echo "FAIL(K): missing fragment not warned"; echo "$out"; exit 1; }
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(K): missing fragment must warn, not gate (exit ${rc:-0})"; echo "$out"; exit 1; }
echo "ok:   a missing hybrid fragment warns without gating"

# Case K2 — a skill's page: 14,000 bytes pass; 14,001 are reported, saying whether the commit check
# refuses the page or the base's list holds its figure. Neither gates this audit.
for k in 14000: 14001: 14001:14001; do
  n=${k%:*}; figure=${k#*:}
  ovk2="$tmp/ovk$n-$figure"; bk2="$tmp/basek$n-$figure"; mk "$ovk2"; mkskills "$bk2" "$ovk2"
  echo 'domain half' > "$ovk2/dot_dotlocal/skills/demo.md"
  [ -z "$figure" ] || printf 'dot_claude/skills/demo/SKILL.md %s\n' "$figure" > "$bk2/.skill-page-limits"
  have=$(wc -c < "$bk2/dot_claude/skills/demo/SKILL.md")
  head -c $((n - have)) /dev/zero | tr '\0' 'x' >> "$bk2/dot_claude/skills/demo/SKILL.md"
  out=$(OVERLAY_SRC="$ovk2" BASE_SRC="$bk2" python3 "$script" 2>&1) && rc=0 || rc=$?
  [ "${rc:-0}" -eq 0 ] || { echo "FAIL(K2): a skill page of $n bytes must not gate (exit ${rc:-0})"; echo "$out"; exit 1; }
  report="WARN.*skill 'demo' page is 14001 bytes, 1 over the 14000-byte limit;"
  case $k in
    14000:) echo "$out" | grep -q "page is" && { echo "FAIL(K2): 14000 bytes reported"; echo "$out"; exit 1; } ;;
    14001:) echo "$out" | grep -q "$report over its limit of 14000, so the commit check refuses it" || { echo "FAIL(K2): 14001 bytes not reported as refused"; echo "$out"; exit 1; } ;;
    *) echo "$out" | grep -q "$report a known long page, listed at 14001 bytes" || { echo "FAIL(K2): a listed page not reported as listed"; echo "$out"; exit 1; } ;;
  esac
done
echo "ok:   a long skill page is reported with its standing, one at 14,000 is not, neither gates"

# Case L — a PUBLIC base skill carrying this domain's private vocabulary is a hard failure.
# The vocabulary is read from the overlay at runtime, so the public base never embeds it.
mk "$tmp/ovl"; bl="$tmp/basel"; mkskills "$bl" "$tmp/ovl"
echo 'domain half' > "$tmp/ovl/dot_dotlocal/skills/demo.md"
printf '# vocab\nSEKRITHOST\n' > "$tmp/ovl/dot_dotlocal/git-leak-markers"
printf 'ssh SEKRITHOST for the thing\n' >> "$bl/dot_claude/skills/demo/SKILL.md"
out=$(OVERLAY_SRC="$tmp/ovl" BASE_SRC="$bl" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 1 ] || { echo "FAIL(L): private vocab in a public skill must gate (exit ${rc:-0})"; echo "$out"; exit 1; }
echo "ok:   private vocabulary in a public base skill is a hard failure"

# ---- the manifest's schema, through fleet-decl --check on the deployed record ----
mk "$tmp/ovm"
printf 'projects:\n  alpha:\n    scope: internal/alpha\n' > "$tmp/mani-bad.yaml"
out=$(FLEET_RECORD="$tmp/mani-bad.yaml" OVERLAY_SRC="$tmp/ovm" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 1 ] || { echo "FAIL(M1): a manifest finding must gate (exit ${rc:-0})"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q 'policy-missing' || { echo "FAIL(M1): the finding is not named"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -qxF '  MISSING     manifest: [policy-missing] alpha: no leakPolicy declared' \
  || { echo "FAIL(M1): the finding is not reported as an indented MISSING manifest line"; echo "$out"; exit 1; }
echo "ok:   a manifest schema finding gates, and is named"
out=$(FLEET_RECORD="$tmp/no-such.yaml" OVERLAY_SRC="$tmp/ovm" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(M2): an undeployed manifest must not gate (exit ${rc:-0})"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q 'manifest' || { echo "FAIL(M2): an undeployed manifest must be reported"; echo "$out"; exit 1; }
echo "ok:   an undeployed manifest is reported, not gated"

# ---- the global gitignore carries every base default (the skeleton's example is the list) ----
mk "$tmp/ovg2"; grep -vx '.envrc' "$tmp/ovg2/dot_gitignore_global" > "$tmp/gi" && mv "$tmp/gi" "$tmp/ovg2/dot_gitignore_global"
out=$(OVERLAY_SRC="$tmp/ovg2" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 1 ] || { echo "FAIL(G1): a missing default ignore must gate (exit ${rc:-0})"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q '\.envrc' || { echo "FAIL(G1): the missing line is not named"; echo "$out"; exit 1; }
echo "ok:   a global gitignore missing a base default gates, naming the line"
# The report must be actionable: it prints the exact lines to append, and appending exactly those
# brings the overlay to the default set. (The drift went unnoticed when it only named each line.)
mk "$tmp/ovg4"; grep -vxE '\.envrc|\.worktrees/' "$tmp/ovg4/dot_gitignore_global" > "$tmp/gi" && mv "$tmp/gi" "$tmp/ovg4/dot_gitignore_global"
out=$(OVERLAY_SRC="$tmp/ovg4" python3 "$script" 2>&1) && rc=0 || rc=$?
printf '%s\n' "$out" | grep -q 'fix: append these lines to dot_gitignore_global' || { echo "FAIL(G4): no fix is given for missing defaults"; echo "$out"; exit 1; }
printf '%s\n' "$out" | awk '/fix: append these lines/ {f=1; next} f && /^    [^ ]/ {sub(/^    /, ""); print; next} f {exit}' > "$tmp/append.txt"
[ "$(wc -l < "$tmp/append.txt" | tr -d ' ')" -eq 2 ] || { echo "FAIL(G4): expected exactly the 2 missing lines to be printed"; cat "$tmp/append.txt"; exit 1; }
cat "$tmp/append.txt" >> "$tmp/ovg4/dot_gitignore_global"
out=$(OVERLAY_SRC="$tmp/ovg4" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(G4): appending the printed lines did not satisfy the check (exit ${rc:-0})"; echo "$out"; exit 1; }
echo "ok:   the missing defaults are printed as lines to append, and appending them satisfies the check"
mk "$tmp/ovg3"; rm "$tmp/ovg3/dot_gitignore_global"
out=$(OVERLAY_SRC="$tmp/ovg3" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 1 ] || { echo "FAIL(G2): no global gitignore must gate (exit ${rc:-0})"; echo "$out"; exit 1; }
echo "ok:   an overlay with no global gitignore gates"
# ---- Tier H: the leak-guard is the base's; a domain enables it by supplying its pattern files ----
mk "$tmp/ovh1"
out=$(OVERLAY_SRC="$tmp/ovh1" python3 "$script" 2>&1) && rc=0 || rc=$?
printf '%s\n' "$out" | grep -q 'Tier H: leak-guard not configured' || { echo "FAIL(H1): an overlay with no pattern files is not reported as unconfigured"; echo "$out"; exit 1; }
echo "ok:   Tier H: no pattern files reads as not configured"
mk "$tmp/ovh2"; printf '\\bZZP-[0-9]+\n' > "$tmp/ovh2/dot_dotlocal/git-leak-markers"
printf 'private-url=^/srv/private/\nprobe-marker=ZZP-999\n' > "$tmp/ovh2/dot_dotlocal/git-leak-policy"
out=$(OVERLAY_SRC="$tmp/ovh2" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(H2): a configured guard must not gate (exit ${rc:-0})"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q 'OK .*Tier H: leak-guard configured' || { echo "FAIL(H2): a configured guard is not reported"; echo "$out"; exit 1; }
echo "ok:   Tier H: pattern files read as configured"
mk "$tmp/ovh3"; printf '\\bZZP-[0-9]+\n' > "$tmp/ovh3/dot_dotlocal/git-leak-markers"
printf 'private-url=^/srv/private/\n' > "$tmp/ovh3/dot_dotlocal/git-leak-policy"
out=$(OVERLAY_SRC="$tmp/ovh3" python3 "$script" 2>&1) && rc=0 || rc=$?
printf '%s\n' "$out" | grep -q 'advisory .*Tier H.*probe-marker' || { echo "FAIL(H3): a configured guard without a probe marker is not flagged"; echo "$out"; exit 1; }
echo "ok:   Tier H: a configured guard without probe-marker= is flagged"
# ---- Tier H: a pattern file that exists but holds no pattern refuses every commit once deployed ----
mk "$tmp/ovh4"; printf '# a scaffold comment\n\n   \n# another\n' > "$tmp/ovh4/dot_dotlocal/git-leak-markers"
printf 'private-url=^/srv/private/\nprobe-marker=ZZP-999\n' > "$tmp/ovh4/dot_dotlocal/git-leak-policy"
out=$(OVERLAY_SRC="$tmp/ovh4" python3 "$script" 2>&1) && rc=0 || rc=$?
printf '%s\n' "$out" | grep -q 'WARN .*Tier H.*git-leak-markers.*no patterns' || { echo "FAIL(H4): a comment-only markers file is not flagged"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q 'delete it' || { echo "FAIL(H4): the flag does not give the fix"; echo "$out"; exit 1; }
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(H4): the flag is advisory and must not gate (exit ${rc:-0})"; echo "$out"; exit 1; }
echo "ok:   Tier H: a comment-only pattern file is flagged with its fix"
# a zero-byte sensitive file is the same trap; a populated markers file beside it is not flagged
mk "$tmp/ovh5"; printf '\\bZZP-[0-9]+\n' > "$tmp/ovh5/dot_dotlocal/git-leak-markers"; : > "$tmp/ovh5/dot_dotlocal/git-leak-sensitive"
printf 'private-url=^/srv/private/\nprobe-marker=ZZP-999\n' > "$tmp/ovh5/dot_dotlocal/git-leak-policy"
out=$(OVERLAY_SRC="$tmp/ovh5" python3 "$script" 2>&1) && rc=0 || rc=$?
printf '%s\n' "$out" | grep -q 'WARN .*Tier H.*git-leak-sensitive.*no patterns' || { echo "FAIL(H5): an empty sensitive file is not flagged"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q 'WARN .*Tier H.*git-leak-markers.*no patterns' && { echo "FAIL(H5): a populated markers file was flagged"; echo "$out"; exit 1; }
echo "ok:   Tier H: only the patternless file is flagged"
# ---- Tier H: the overlay's own repository should be declared in the fleet record ----
# Undeclared means strict-by-default: legitimate internal content is let through only while the
# patterns stay narrow. The doctor says so at CONSIDER level and leaves the choice to the machine.
mk "$tmp/ovd1"; printf '\\bZZP-[0-9]+\n' > "$tmp/ovd1/dot_dotlocal/git-leak-markers"
printf 'private-url=^/srv/private/\nprobe-marker=ZZP-999\n' > "$tmp/ovd1/dot_dotlocal/git-leak-policy"
out=$(OVERLAY_SRC="$tmp/ovd1" FLEET_DEVEL_ROOT="$tmp" python3 "$script" 2>&1) && rc=0 || rc=$?
printf '%s\n' "$out" | grep -q 'CONSIDER .*overlay repository is not declared in the fleet record' || { echo "FAIL(D1): an undeclared overlay is not flagged"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q 'leakPolicy: internal' || { echo "FAIL(D1): the note does not say how to declare it"; echo "$out"; exit 1; }
[ "${rc:-0}" -eq 0 ] || { echo "FAIL(D1): the note must not gate (exit ${rc:-0})"; echo "$out"; exit 1; }
echo "ok:   Tier H: an undeclared overlay repository is a CONSIDER note, not a failure"
printf 'projects:\n  alpha:\n    scope: internal/alpha\n    leakPolicy: private\n  ovl:\n    scope: ovd1\n    leakPolicy: internal\n' > "$tmp/mani-decl.yaml"
out=$(FLEET_RECORD="$tmp/mani-decl.yaml" OVERLAY_SRC="$tmp/ovd1" FLEET_DEVEL_ROOT="$tmp" python3 "$script" 2>&1) && rc=0 || rc=$?
printf '%s\n' "$out" | grep -q 'CONSIDER .*overlay repository' && { echo "FAIL(D2): a declared overlay is still flagged"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q 'OK .*overlay repository is declared in the fleet record' || { echo "FAIL(D2): a declared overlay is not confirmed"; echo "$out"; exit 1; }
echo "ok:   Tier H: a declared overlay repository is not flagged"
printf 'projects:\n  ovl:\n    scope: ovd1\n' > "$tmp/mani-nopolicy.yaml"
out=$(FLEET_RECORD="$tmp/mani-nopolicy.yaml" OVERLAY_SRC="$tmp/ovd1" FLEET_DEVEL_ROOT="$tmp" python3 "$script" 2>&1) || true
printf '%s\n' "$out" | grep -q 'CONSIDER .*declares no leakPolicy' || { echo "FAIL(D3): an entry without leakPolicy is not flagged"; echo "$out"; exit 1; }
echo "ok:   Tier H: an overlay entry with no leakPolicy is flagged"
printf 'not: a record\n' > "$tmp/mani-bad.yaml"
out=$(FLEET_RECORD="$tmp/mani-bad.yaml" OVERLAY_SRC="$tmp/ovd1" FLEET_DEVEL_ROOT="$tmp" python3 "$script" 2>&1) || true
printf '%s\n' "$out" | grep -q 'WARN .*fleet record is unreadable' || { echo "FAIL(D4): an unreadable record is not reported as such"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q 'CONSIDER .*not declared' && { echo "FAIL(D4): an unreadable record was reported as undeclared"; echo "$out"; exit 1; }
echo "ok:   Tier H: an unreadable record is reported, not guessed at"
# ---- a configured hook that is switched off reads as configured but disabled, naming the switch ----
# `ai-coauthor` is wired in the base gitconfig and opted out with ai-coauthor.enabled=false. Listing
# it bare read as "the disable did not take".
cat > "$tmp/gc-hooks" <<'EOF2'
[hook "ai-coauthor"]
	command = true
	event = prepare-commit-msg
[hook "other-hook"]
	command = true
	event = pre-commit
EOF2
out=$(GIT_CONFIG_GLOBAL="$tmp/gc-hooks" OVERLAY_SRC="$tmp/nope" python3 "$script" --machine 2>&1) || true
printf '%s\n' "$out" | grep -q 'global configured hooks.*ai-coauthor' || { echo "FAIL(K1): fixture hooks not listed"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep 'global configured hooks' | grep -q 'disabled' && { echo "FAIL(K1): an enabled hook is shown as disabled"; echo "$out"; exit 1; }
printf '[ai-coauthor]\n\tenabled = false\n' >> "$tmp/gc-hooks"
out=$(GIT_CONFIG_GLOBAL="$tmp/gc-hooks" OVERLAY_SRC="$tmp/nope" python3 "$script" --machine 2>&1) || true
printf '%s\n' "$out" | grep 'global configured hooks' | grep -q 'ai-coauthor (disabled by ai-coauthor.enabled=false)' || { echo "FAIL(K2): a disabled ai-coauthor is not shown as disabled"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep 'global configured hooks' | grep -q 'other-hook' || { echo "FAIL(K2): the other hook vanished from the list"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep 'global configured hooks' | grep 'other-hook (' && { echo "FAIL(K2): an unrelated hook was annotated"; echo "$out"; exit 1; }
printf '[hook "other-hook"]\n\tenabled = false\n' >> "$tmp/gc-hooks"
out=$(GIT_CONFIG_GLOBAL="$tmp/gc-hooks" OVERLAY_SRC="$tmp/nope" python3 "$script" --machine 2>&1) || true
printf '%s\n' "$out" | grep 'global configured hooks' | grep -q 'other-hook (disabled by hook.other-hook.enabled=false)' || { echo "FAIL(K3): git's own hook.<name>.enabled=false is not shown"; echo "$out"; exit 1; }
echo "ok:   a configured hook that is switched off is listed as disabled, naming the setting"
# ---- Tier W: workspace trust is advisory and prints names, never a path -------------------------
# A stub claude-trust-check stands in for the real one: it answers by exit status and prints names.
mk "$tmp/ov"; mkdir -p "$tmp/trbin"
# The stand-in chezmoi from the top of this file reports no trustCheck switch, so W1-W4 run Tier W;
# W5 to W7 put their own stand-in ahead of it.
stub_trust() { # $1 exit status, $2 stdout
  printf '#!/bin/sh\n[ "${1:-}" = --names-only ] || exit 9\nprintf "%%s" "%s"\nexit %s\n' "$2" "$1" > "$tmp/trbin/claude-trust-check"
  chmod +x "$tmp/trbin/claude-trust-check"
}
stub_trust 0 ""
out=$(PATH="$tmp/trbin:$tmp/dombin:$PATH" OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?
printf '%s\n' "$out" | grep -q 'OK .*Tier W' || { echo "FAIL(W1): all-trusted not reported"; echo "$out"; exit 1; }
stub_trust 1 "alpha
beta"
out=$(PATH="$tmp/trbin:$tmp/dombin:$PATH" OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?
[ "$rc" -eq 0 ] || { echo "FAIL(W2): untrusted directories changed the exit status to $rc"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q 'Tier W: 2 project(s) still need.*alpha beta' || { echo "FAIL(W2): count and names not reported"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q 'accept the trust prompt' || { echo "FAIL(W2): no fix line"; echo "$out"; exit 1; }
stub_trust 3 ""
out=$(PATH="$tmp/trbin:$tmp/dombin:$PATH" OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?
printf '%s\n' "$out" | grep -q 'Tier W: workspace trust is unknown' || { echo "FAIL(W3): unknown not reported"; echo "$out"; exit 1; }
rm -f "$tmp/trbin/claude-trust-check"
# Absent by construction: on a machine where the base is applied the real tool is on PATH, so drop
# every PATH directory that holds one rather than assuming the machine has none.
notool=$(printf '%s' "$PATH" | tr ':' '\n' | while IFS= read -r d; do [ -x "$d/claude-trust-check" ] || printf '%s:' "$d"; done)
notool=${notool%:}
out=$(PATH="$tmp/dombin:$notool" OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?
printf '%s\n' "$out" | grep -q 'Tier W' && { echo "FAIL(W4): reported without the tool on PATH"; echo "$out"; exit 1; }
# Where the machine's config sets trustCheck = false (a stand-in chezmoi reports it) the check is
# skipped, saying how to run it; OVERLAY_DOCTOR_TRUST=1 runs it there.
stub_trust 0 ""
stub_data() { # $1 the JSON `chezmoi data` prints
  printf '#!/bin/sh\n[ "$1" = data ] && { printf "%%s\\n" '"'"'%s'"'"'; exit 0; }\nexit 1\n' "$1" > "$tmp/trbin/chezmoi"; chmod +x "$tmp/trbin/chezmoi"
}
stub_data '{"domain":"home","trustCheck":false}'
out=$(PATH="$tmp/trbin:$PATH" OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?
printf '%s\n' "$out" | grep -q 'skipped .*Tier W: .*trustCheck = false.*OVERLAY_DOCTOR_TRUST=1' || { echo "FAIL(W5): not skipped where trustCheck = false"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q 'OK .*Tier W' && { echo "FAIL(W5): the check ran where trustCheck = false"; echo "$out"; exit 1; }
out=$(PATH="$tmp/trbin:$PATH" OVERLAY_DOCTOR_TRUST=1 OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?
printf '%s\n' "$out" | grep -q 'OK .*Tier W' || { echo "FAIL(W6): OVERLAY_DOCTOR_TRUST=1 did not run it where trustCheck = false"; echo "$out"; exit 1; }
# The domain decides nothing: a work domain with no switch runs the check, and so does one with
# trustCheck = true.
for data in '{"domain":"work"}' '{"domain":"work","trustCheck":true}'; do
  stub_data "$data"
  out=$(PATH="$tmp/trbin:$PATH" OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?
  printf '%s\n' "$out" | grep -q 'OK .*Tier W' || { echo "FAIL(W7): the check did not run for $data"; echo "$out"; exit 1; }
done
rm -f "$tmp/trbin/chezmoi" "$tmp/trbin/claude-trust-check"
echo "ok:   Tier W: trust reported as advisory (all trusted, names needing a click, unknown, absent tool; skipped where trustCheck = false unless asked)"

# ---- Tier G: sandbox grants are advisory and reported as a count -----------------------------------
# A stub sandbox-grants answers by exit status; SANDBOX_GRANTS_FILE points at a planted grants copy,
# so the tier runs whether or not this machine has applied the base.
mkdir -p "$tmp/sgbin"; printf '[]\n' > "$tmp/sg.json"
stub_sg() { # $1 exit status, $2 stdout
  printf '#!/bin/sh\n[ "${1:-}" = check ] || exit 9\nprintf "%%s\\n" "%s"\nexit %s\n' "$2" "$1" > "$tmp/sgbin/sandbox-grants"
  chmod +x "$tmp/sgbin/sandbox-grants"
}
sgrun() { out=$(PATH="$tmp/sgbin:$tmp/dombin:$PATH" SANDBOX_GRANTS_FILE="$1" OVERLAY_SRC="$tmp/ov" python3 "$script" 2>&1) && rc=0 || rc=$?; }
stub_sg 0 "sandbox-grants: every in-session grant (3) is in ~/.claude/settings.json"; sgrun "$tmp/sg.json"
printf '%s\n' "$out" | grep -q 'OK .*Tier G' || { echo "FAIL(G1): clean grants not reported"; echo "$out"; exit 1; }
# A folder the domain declares as not checked: the OK line must say so.
stub_sg 0 "NOT CHECKED  ~/planted (declared)"; sgrun "$tmp/sg.json"
printf '%s\n' "$out" | grep -q 'OK .*Tier G.*1 declared folder(s) not checked' || { echo "FAIL(G1b): a folder not checked is not counted"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q 'planted' && { echo "FAIL(G1b): the tier names a path"; echo "$out"; exit 1; }
# The tool exits 0 beside its OPEN line, and the tier must not call that clean.
stub_sg 0 "OPEN     .git/commondir of 3 repositories may be written by a session"; sgrun "$tmp/sg.json"
printf '%s\n' "$out" | grep -q 'OK .*Tier G' && { echo "FAIL(G1c): an open route is reported as OK"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q 'advisory .*Tier G:.*commondir.*not a clean result' || { echo "FAIL(G1c): the open route is not said"; echo "$out"; exit 1; }
stub_sg 1 "MISSING  write grant ~/a (a) is not in x
INERT    p: sandbox.excludedCommands in /r/.claude/settings.local.json"; sgrun "$tmp/sg.json"
[ "$rc" -eq 0 ] || { echo "FAIL(G2): findings changed the exit status to $rc"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q 'advisory .*Tier G: 2 sandbox-grant finding' || { echo "FAIL(G2): the count not reported"; echo "$out"; exit 1; }
printf '%s\n' "$out" | grep -q '/r/.claude' && { echo "FAIL(G2): a path was printed"; echo "$out"; exit 1; }
stub_sg 2 "sandbox-grants: unreadable"; sgrun "$tmp/sg.json"
printf '%s\n' "$out" | grep -q 'Tier G: sandbox-grants check could not read' || { echo "FAIL(G3): exit 2 not reported"; echo "$out"; exit 1; }
stub_sg 2 "OPEN     .git/commondir of 1 repository may be written by a session"; sgrun "$tmp/sg.json"
printf '%s\n' "$out" | grep -q 'Tier G: sandbox-grants check could not read.*not a clean result' || { echo "FAIL(G3b): the open route is not said on exit 2"; echo "$out"; exit 1; }
sgrun "$tmp/absent.json"
printf '%s\n' "$out" | grep -q 'Tier G' && { echo "FAIL(G4): reported with no grants copy"; echo "$out"; exit 1; }
rm -f "$tmp/sgbin/sandbox-grants"
echo "ok:   Tier G: sandbox grants reported as advisory (clean, a count of findings, unreadable, no grants copy)"
echo "PASS"
