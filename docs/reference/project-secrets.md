# A project's secrets through mise

One pattern for giving a project its secrets (API tokens, passwords, keys) on any machine the base
deploys to, whichever store a domain keeps them in. The base ships the mechanism for one store (the
SOPS drop-in and key loader, `sopsSecrets` in [private-layer.md](private-layer.md)); which store a
domain uses, and the tooling that fills it, is the domain's own.

## The pattern

1. **Values are never committed.** A committed file may say *where* a secret comes from (an item's
   name, an untracked file's name), never what it is.
2. **Configuration that is not secret** goes in the project's committed `mise.toml` `[env]`.
3. **A secret reaches a process only through mise, at run time:** a command run through mise's
   shims, `mise x -- <command>`, or `mise run <task>`. Nothing exports it into the shell, so it is
   in the environment of the commands that ask for it and of nothing else.
4. **It is never printed to check it.** Check presence or a value inside the process
   (`mise x -- sh -c '[ -n "$API_TOKEN" ]'`), never with `mise env`, `env` or `echo`, whose output
   lands in a terminal's scrollback or an agent's transcript.
5. **CI gets its secrets from its own channel**, never from a developer's store: a CI build has
   neither the encrypted file's key nor a keychain to unlock.

What differs between domains is only the store, and so how step 3 finds the value. Two stores fit
the pattern.

## Store A: an encrypted file per repository (SOPS)

- **Files.** Two untracked files in the repository: `.mise.secrets.sops.json`, the values
  encrypted with SOPS, and `mise.local.toml`, which loads it:

  ```toml
  # mise.local.toml (untracked)
  [env]
  _.file = ".mise.secrets.sops.json"
  ```

  List both names in the global gitignore (`git config core.excludesfile`); the base's gitignore
  does not carry them, so a domain that uses this store adds them, and then neither can be committed
  by accident in any repository.
- **Key.** One age key per machine, which opens these files and nothing else. On Linux the base's
  key loader puts it in a file under `$XDG_RUNTIME_DIR` and sets `SOPS_AGE_KEY_FILE`; on macOS a
  domain sets its own key variable (private-layer.md, the `sopsSecrets` row and "Shell").
- **Writing.** A domain tool writes each file from the domain's master store and, in the same run,
  approves it (`mise trust <file>`), which mise's strict setup requires of every file `_.file` loads
  ([private-layer.md, "mise's strict setup"](private-layer.md#mises-strict-setup)). Restoring a fresh
  clone is running that tool for it.
- **Reads.** mise decrypts at each command, with no other process involved. The machine needs the
  key, and nothing else: it works over SSH, headless and in a scheduled job, wherever the key is.

## Store B: the operating system's keychain, read at use

- **Files.** Nothing untracked. The committed `mise.toml` names the keychain item and reads it with
  mise's `exec()` template function. Read it in the **task** that needs it, not in the project-wide
  `[env]`:

  ```toml
  # mise.toml (committed: it names the item, never its value)
  [tasks.deploy]
  env = { DEPLOY_TOKEN = "{{ exec(command='security find-generic-password -s example-deploy -w') }}" }
  run = "./deploy.sh"
  ```

  On macOS the command is `security find-generic-password -s <service> -w`; on Linux with a Secret
  Service keyring, `secret-tool lookup service <service>`.
- **Why the task, not `[env]`.** Measured with mise 2026.11.14 (a stand-in command in place of the
  keychain read): an `exec()` in the project-wide `[env]` runs at **every** mise command in the
  project (three `mise x` runs, three reads; a shim runs the same way), and when it fails, every one
  of those commands fails, whatever it runs. The same `exec()` in a task's `env` runs only
  when that task runs (no read for shims or for other tasks), and its failure fails only that task.
  So a project-wide read costs a keychain access per command and breaks the project's whole
  toolchain whenever the keychain is locked or the item is missing; a task-scoped one costs and
  fails only where the secret is used. A secret every command needs (a registry token that every
  `npm install` reads) is the case for `[env]`, with that cost accepted.
- **Never cache the read.** `exec()` accepts `cache_key` and `cache_duration`, and with them mise
  writes the command's output to `$MISE_CACHE_DIR/exec/` (default `~/.cache/mise/exec/`),
  zlib-compressed, mode 644: the secret then sits on disk, readable by anything that can read your
  files, and by backups of that directory. Measured with mise 2026.11.14. A read without
  `cache_key` writes nothing.
- **Reads.** The keychain must be unlocked and reachable from the process mise runs in. On macOS a
  session over SSH generally cannot read the login keychain, and a sandboxed command or a background
  job may not either; test the context the task really runs in before relying on it.
- **Trust.** The committed `exec()` runs whatever command the file says, in every context that
  trusts the file. Review a change to that line as you would a change to a script.

## Choosing

| | A: encrypted file | B: keychain at use |
| --- | --- | --- |
| On disk | the encrypted file, per repository and machine | nothing |
| Needs | a key per machine, and a tool that writes the files | an unlocked keychain in the running context |
| Works over SSH, headless, scheduled | yes, wherever the key is | often not (macOS login keychain) |
| A fresh clone | run the writing tool | nothing to do |
| Cost per command | one decryption | one keychain read per command that reads it |

A domain may use either or both: one store per machine, or the encrypted file for secrets that
headless jobs need and the keychain for those only a person's session uses.
