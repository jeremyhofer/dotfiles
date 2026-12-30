#!/bin/sh
# Test brew-inventory: full-snapshot output + --delta subtraction against a base Brewfile.
# Uses a fake `brew` on PATH that emits a canned `brew bundle dump`, so it runs on any OS.
set -eu
# macOS sets TMPDIR WITH a trailing slash, so a naive "$_TMP/x.XXXXXX" yields a
# path containing "//". Harmless for file I/O and fatal the moment such a path is compared
# textually against one a tool reports back normalized. Strip it once, here.
_TMP=${TMPDIR:-/tmp}; _TMP=${_TMP%/}
here=$(cd "$(dirname "$0")" && pwd)
script="$here/../setup/brew-inventory"
tmp=$(mktemp -d "$_TMP/test-brew-inventory.XXXXXX"); trap 'rm -rf "$tmp"' EXIT

# Fake brew: respond to `brew bundle dump ...` with a canned Brewfile snapshot.
cat > "$tmp/brew" <<'EOF'
#!/bin/sh
case "$*" in
  *"bundle dump"*) printf 'tap "homebrew/cask"\nbrew "git"\nbrew "neovim"\ncask "brave-browser"\nmas "Xcode", id: 497799835\n' ;;
  *) : ;;
esac
EOF
chmod +x "$tmp/brew"

# --- full mode: every declaration present ---
out=$(PATH="$tmp:$PATH" sh "$script")
echo "$out"
for want in 'brew "git"' 'cask "brave-browser"' 'mas "Xcode", id: 497799835'; do
  if ! printf '%s\n' "$out" | grep -qF "$want"; then echo "FAIL full: missing $want"; exit 1; fi
done

# --- delta mode: base already has git + brave -> only new entries remain ---
printf 'brew "git"\ncask "brave-browser"\n' > "$tmp/base"
dout=$(PATH="$tmp:$PATH" sh "$script" --delta "$tmp/base")
echo "--- delta ---"; echo "$dout"
if ! printf '%s\n' "$dout" | grep -qF 'brew "neovim"'; then echo "FAIL delta: neovim should remain"; exit 1; fi
if printf '%s\n' "$dout" | grep -qF 'brew "git"'; then echo "FAIL delta: git should be dropped (in base)"; exit 1; fi
if printf '%s\n' "$dout" | grep -qF 'cask "brave-browser"'; then echo "FAIL delta: brave should be dropped (in base)"; exit 1; fi

# --- without a base named, the list is the one of the checkout this program is in, wherever that is ---
mkdir -p "$tmp/elsewhere/setup" "$tmp/home/.local/share/chezmoi"
cp "$script" "$tmp/elsewhere/setup/"
printf 'brew "git"\n' > "$tmp/elsewhere/Brewfile"
printf 'brew "neovim"\n' > "$tmp/home/.local/share/chezmoi/Brewfile"
eout=$(HOME="$tmp/home" PATH="$tmp:$PATH" sh "$tmp/elsewhere/setup/brew-inventory" --delta)
printf '%s\n' "$eout" | grep -qF 'brew "neovim"' || { echo "FAIL default base: neovim is not in this checkout's list"; exit 1; }
if printf '%s\n' "$eout" | grep -qF 'brew "git"'; then echo "FAIL default base: git is in this checkout's list"; exit 1; fi

echo PASS
