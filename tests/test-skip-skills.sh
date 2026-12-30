#!/bin/sh
# Test the per-machine exclusions in .chezmoiignore, each a config key of its own and none a test of
# the domain. The per-machine skill exclusion: a skill named in the skipSkills config value is ignored
# (neither its directory nor anything under it deploys), no other skill is, an unset value ignores
# nothing, and regenerating the config keeps the value, since a key added by hand to a generated
# config would otherwise be lost at the next `chezmoi init`.
set -eu
_TMP=${TMPDIR:-/tmp}; _TMP=${_TMP%/}
here=$(cd "$(dirname "$0")" && pwd)
SOURCE_DIR=$(python3 "$(dirname "$0")/source_dir.py")
SCRIPTS_DIR=$(python3 "$(dirname "$0")/source_dir.py" scripts)
scripts=${SCRIPTS_DIR#"$SOURCE_DIR"}    # what the ignore list puts before a script's name
src=$(cd "$here/.." && pwd)
command -v chezmoi >/dev/null 2>&1 || { echo "SKIP: chezmoi not installed"; exit 0; }
tmp=$(mktemp -d "$_TMP/test-skip-skills.XXXXXX"); trap 'rm -rf "$tmp"' EXIT
# chezmoi lists a placeholder-free copy of the tracked files, not the live checkout (tests/source_copy.py)
python3 "$here/source_copy.py" test-skip-skills.sh "$src" "$tmp/source" || { echo "FAIL: cannot copy the source"; exit 1; }

render() {  # $1 = TOML data lines for a throwaway config, $2 = domain; renders the source's .chezmoiignore
  printf 'sourceDir = "%s"\n[data]\n    domain = "%s"\n    overlayRepo = ""\n    dpi = "120"\n%s\n' "$src" "${2:-personal}" "$1" > "$tmp/c.toml"
  chezmoi --config "$tmp/c.toml" --source "$tmp/source" --persistent-state "$tmp/s.db" \
    execute-template < "$src/${SOURCE_DIR}.chezmoiignore"
}

out=$(render '    skipSkills = ["tuicr-code-review", "seo"]')
printf '%s\n' "$out" | grep -qx '.claude/skills/tuicr-code-review' || { echo "FAIL: a listed skill's directory is not ignored"; exit 1; }
printf '%s\n' "$out" | grep -qx '.claude/skills/tuicr-code-review/\*\*' || { echo "FAIL: a listed skill's contents are not ignored"; exit 1; }
printf '%s\n' "$out" | grep -qx '.claude/skills/seo' || { echo "FAIL: the second listed skill is not ignored"; exit 1; }
if printf '%s\n' "$out" | grep -q '^\.claude/skills/scratch-copies'; then echo "FAIL: an unlisted skill is ignored"; exit 1; fi

out=$(render '')
if printf '%s\n' "$out" | grep -q '^\.claude/skills/'; then echo "FAIL: skills ignored with skipSkills unset"; echo "$out" | grep '^\.claude/skills/'; exit 1; fi

# Each per-machine item is a key of its own, never a test of `domain`. ignored/deployed: $1 the
# ignore pattern, $2 the rendered output, $3 what the case is.
ignored()  { printf '%s\n' "$2" | grep -qx "$1" || { echo "FAIL: $3: $1 is not ignored"; exit 1; }; }
deployed() { if printf '%s\n' "$2" | grep -qx "$1"; then echo "FAIL: $3: $1 is ignored"; exit 1; fi; }
snap='Library/LaunchAgents/local.dotfiles.machine-snapshot.plist
'"$scripts"'load-machine-snapshot-agent.sh
.config/systemd/user/machine-snapshot.service
.config/systemd/user/machine-snapshot.timer
.config/systemd/user/timers.target.wants/machine-snapshot.timer'
nightly='Library/LaunchAgents/local.dotfiles.nightly-audit.plist
'"$scripts"'load-nightly-audit-agent.sh'

# Absent keys: the ordinary items deploy; the two invasive ones (a CA added to the trust stores, a
# 15-second process sampler) do not until a machine turns them on.
out=$(render '')
deployed '.config/alacritty' "$out" "alacrittyConfig absent"
deployed '.local/bin/image-bump' "$out" "imageBump absent"
ignored "${scripts}setup-dev-tls.sh" "$out" "devTls absent"
printf '%s\n' "$snap" | while IFS= read -r p; do ignored "$p" "$out" "machineSnapshot absent"; done
printf '%s\n' "$nightly" | while IFS= read -r p; do ignored "$p" "$out" "nightlyAudit absent"; done

# Each key, set the other way. A false default-true key must read as false: sprig's `default`
# treats false as empty, which this case catches.
out=$(render '    alacrittyConfig = false
    imageBump = false
    devTls = true
    machineSnapshot = true
    nightlyAudit = true')
ignored '.config/alacritty' "$out" "alacrittyConfig = false"
ignored '.local/bin/image-bump' "$out" "imageBump = false"
deployed "${scripts}setup-dev-tls.sh" "$out" "devTls = true"
printf '%s\n' "$snap" | while IFS= read -r p; do deployed "$p" "$out" "machineSnapshot = true"; done
printf '%s\n' "$nightly" | while IFS= read -r p; do deployed "$p" "$out" "nightlyAudit = true"; done
out=$(render '    alacrittyConfig = true
    imageBump = true
    devTls = false
    machineSnapshot = false
    nightlyAudit = false')
deployed '.config/alacritty' "$out" "alacrittyConfig = true"
deployed '.local/bin/image-bump' "$out" "imageBump = true"
ignored "${scripts}setup-dev-tls.sh" "$out" "devTls = false"
printf '%s\n' "$snap" | while IFS= read -r p; do ignored "$p" "$out" "machineSnapshot = false"; done
printf '%s\n' "$nightly" | while IFS= read -r p; do ignored "$p" "$out" "nightlyAudit = false"; done
ignored '.config/fleet/toolchain.toml' "$out" "toolchainFloor absent"
out=$(render '    toolchainFloor = true')
deployed '.config/fleet/toolchain.toml' "$out" "toolchainFloor = true"

# The domain decides nothing: the same keys render the same ignore list under either domain.
for data in '' '    alacrittyConfig = false
    imageBump = false
    devTls = true
    machineSnapshot = true
    nightlyAudit = true'; do
  [ "$(render "$data" work)" = "$(render "$data" personal)" ] || { echo "FAIL: the domain changes the ignore list for data: $data"; exit 1; }
done

# Regenerating the config keeps the value (and an unset value stays empty).
printf '[data]\n    domain = "personal"\n    overlayRepo = ""\n    dpi = "120"\n    skipSkills = ["seo"]\n' > "$tmp/old.toml"
cfg=$(chezmoi --config "$tmp/old.toml" --source "$tmp/source" --persistent-state "$tmp/s.db" \
  execute-template --init --no-tty < "$src/${SOURCE_DIR}.chezmoi.toml.tmpl")
printf '%s\n' "$cfg" | grep -q 'skipSkills = \["seo"\]' || { echo "FAIL: init dropped skipSkills; got:"; echo "$cfg"; exit 1; }
printf '[data]\n    domain = "personal"\n    overlayRepo = ""\n    dpi = "120"\n' > "$tmp/old.toml"
cfg=$(chezmoi --config "$tmp/old.toml" --source "$tmp/source" --persistent-state "$tmp/s.db" \
  execute-template --init --no-tty < "$src/${SOURCE_DIR}.chezmoi.toml.tmpl")
printf '%s\n' "$cfg" | grep -q 'skipSkills = \[\]' || { echo "FAIL: init did not write an empty skipSkills; got:"; echo "$cfg"; exit 1; }

# The per-machine switches: an old config without them gets each default written out; one that sets
# each against its default keeps it (a false default-true switch included).
for kv in 'claudeHooks = true' 'alacrittyConfig = true' 'imageBump = true' 'devTls = false' 'machineSnapshot = false' \
          'toolchainFloor = false' 'nightlyAudit = false' 'trustCheck = true' 'installFoundation = true' 'sopsSecrets = true' 'slowSuiteCheck = true'; do
  printf '%s\n' "$cfg" | grep -qx "    $kv" || { echo "FAIL: init did not write the default $kv; got:"; echo "$cfg"; exit 1; }
done
printf '[data]\n    domain = "personal"\n    overlayRepo = ""\n    dpi = "120"\n    alacrittyConfig = false\n    imageBump = false\n    devTls = true\n    machineSnapshot = true\n    toolchainFloor = true\n    nightlyAudit = true\n    trustCheck = false\n    installFoundation = false\n    sopsSecrets = false\n    slowSuiteCheck = false\n' > "$tmp/old.toml"
cfg=$(chezmoi --config "$tmp/old.toml" --source "$tmp/source" --persistent-state "$tmp/s.db" \
  execute-template --init --no-tty < "$src/${SOURCE_DIR}.chezmoi.toml.tmpl")
for kv in 'alacrittyConfig = false' 'imageBump = false' 'devTls = true' 'machineSnapshot = true' \
          'toolchainFloor = true' 'nightlyAudit = true' 'trustCheck = false' 'installFoundation = false' 'sopsSecrets = false' 'slowSuiteCheck = false'; do
  printf '%s\n' "$cfg" | grep -qx "    $kv" || { echo "FAIL: init did not keep $kv; got:"; echo "$cfg"; exit 1; }
done

echo PASS
