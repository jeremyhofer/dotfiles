# Drafts for colleagues that need less of your review

**If you are a session that was given this page:** run the block in "Set it up" now, also if it ran here
before. Then tell the user what it printed, and that the rules load in each new session. If you were also
asked for a draft, read `~/.claude/rules/drafts.md` and follow it for that draft.

This page is for text that a colleague will read. Examples: a pull request description, a review
comment, a story, an epic, a design doc, documentation, an update to another team. It sets up a Claude
Code session so that its drafts are shorter, and a fresh reader checks each longer one. Lines above
each draft tell you what needs your eyes.

It needs a checkout of this repository. The dotfiles don't have to be applied, and it adds no hook. To point a session here, paste:

```text
Run: b=$(chezmoi git -- rev-parse --show-toplevel) && git -C "$b" fetch origin main
Then read this page and do what its first lines say:
b=$(chezmoi git -- rev-parse --show-toplevel) && git -C "$b" show FETCH_HEAD:docs/reference/writing-for-colleagues.md
```

## Set it up

The block installs four text files under `~/.claude`, and changes nothing else:

- the skill `writing-standard`: the limits for a sentence, and section 11 on text for colleagues;
- its page `references/situations.md`: direction for each kind of text;
- the agent `cold-reader`: a fresh reader that sees only the draft;
- `rules/drafts.md`: rules that Claude Code loads in every project.

It fetches the first three from `main` on the checkout's remote `origin`, and leaves the checkout as it is.
It writes all four files or none, and it can be run again.

A session runs the block itself. If its permissions or sandbox refuse, it stops and gives the user the
whole block to paste in a plain terminal. The block finds the checkout with
`chezmoi git -- rev-parse --show-toplevel`. If that prints another folder, put the checkout's path in the line that begins with `b=`.

```sh
( set -eu
  b=$(chezmoi git -- rev-parse --show-toplevel)
  t=$(mktemp -d)
  trap 'rm -rf "$t"' EXIT
  TMPPREFIX=$t/zsh  # where zsh puts the text of a here-document
  git -C "$b" fetch -q origin main
  c=$(git -C "$b" rev-parse FETCH_HEAD)
  mkdir -p "$t/skills/writing-standard/references" "$t/agents" "$t/rules"
  s=skills/writing-standard
  for f in $s/SKILL.md $s/references/situations.md agents/cold-reader.md; do
    git -C "$b" show "${c}:home/dot_claude/$f" > "$t/$f"
  done
  cat > "$t/rules/drafts.md" <<'END_OF_RULES'
# Drafts that a colleague will read

This covers pull request descriptions, review comments and replies, stories, epics, design docs,
documentation, updates and messages. It doesn't cover code comments or commit messages.
The main session does all of this, also for a draft that a subagent wrote. If you are a subagent,
ignore this file.

1. Before you write, open the skill `writing-standard`. Follow its section 11, and the section for this
   kind of text in `~/.claude/skills/writing-standard/references/situations.md`. The team's own template
   wins over both. If a skill for my own voice is installed, it sets the wording of text under my name.
2. Take the facts from what I gave you, the change itself and the links. If the reader needs a fact that
   isn't there, ask me first: one message, at most three questions. If I don't settle it, put it in the
   draft as an open question where the reader would run into it, and under "Decide" too. Never invent a
   fact, a number or a reason. A guess in the draft says there that it is one.
3. Make it short by cutting words, repeats and what the reader has already, not facts they need. When the
   draft is done, go through what I gave you once more. Put back each fact that this reader would
   otherwise have to guess, find out alone, or meet as a surprise. Leave out the rest.
4. Leave out the marks of AI text: em dashes, praise, an opening that announces the text, a closing
   summary, "not just X but Y", lists of three for rhythm, a bold label on every bullet, and words such as
   "robust", "seamless" and "comprehensive".
5. If the draft is longer than three sentences, have the agent `cold-reader` read it once. Give it the
   whole draft, who will read it, and this: "Quote what this reader couldn't follow or act on. Quote each
   sentence that could go without a loss. Done when both lists are given." Then fix and cut. Add a line only
   for a fact you have, or for an open question that would stop this reader. If the agent can't start, say
   so under "Not verified".
6. Show me the draft in the chat before you post it or write it to a shared file. Above it, put these
   lines, each at most 40 words. Leave out the last three where they have nothing:
   Read: "all of it" or "only these lines", as the kind's section says, and why if it is "all of it".
   Decide: what only I can settle, also a gap that the reader found.
   Not verified: the claims in the draft that nobody checked.
   Guess: what you assumed.
7. For more than one draft, number them. Put the lines of all drafts first, in one list, then the drafts.
   I answer by number.
8. Those lines are for me. Never put them in the text that a colleague reads. Don't report how the draft
   was made or checked. Post only the drafts I said yes to.
END_OF_RULES
  for f in $s/SKILL.md $s/references/situations.md agents/cold-reader.md rules/drafts.md; do
    n=$HOME/.claude/$f
    if [ -e "$n" ] && ! cmp -s "$n" "$t/$f" &&
      ! git -C "$b" cat-file -e "$(git -C "$b" hash-object --no-filters "$n")" 2>/dev/null; then
      echo "STOP: a different $n is there. Nothing was installed."
      exit 1
    fi
  done
  for f in $s/SKILL.md $s/references/situations.md agents/cold-reader.md rules/drafts.md; do
    mkdir -p "$HOME/.claude/${f%/*}"
    cp "$t/$f" "$HOME/.claude/$f"
    echo "installed $f"
  done
)
```

Expected: four lines that begin with `installed`. For the first three files, an older version from this
repository is replaced. If any other file is in the way, the block prints `STOP` and writes nothing. The
user then reads that file, and moves it away or keeps it. A `drafts.md` that differs from this page always stops
the block, since it may hold the user's own lines.

**The user's first draft.** Sessions that were open before haven't read the new rules. Start a new one, and
ask it for a draft you need today.
Expected: a line that begins with `Read:`, then the draft, and nothing posted. If the line is missing,
type "Follow `~/.claude/rules/drafts.md` for this draft."

**What an apply of these dotfiles does after this.** It installs its own version of the skill, its page and
the agent. If it asks about one of
them, take the repository's version. This repository doesn't manage `rules/drafts.md`, so it stays.

**To undo it,** delete `~/.claude/rules/drafts.md`. That ends the rules. The other three load only when
something calls them. If you never apply these dotfiles, delete them too:
`~/.claude/skills/writing-standard` and `~/.claude/agents/cold-reader.md`.

## Feed it

Thin input makes long drafts: the session fills the gaps with general statements. Five lines are enough.
Paste this, and write "don't know" where you don't:

```text
Write: <kind of text>, for <who reads it>.
After reading, they should: <decide, do or know what>.
Facts and links: <ticket, branch, document, numbers, what you know and they don't>.
Already decided: <what is fixed, and what you dropped and why>.
Unsure: <what you doubt or haven't checked>.
```

- The second line saves the most. Without it, the session can't tell what to leave out.
- Rough notes are fine. The reasons you'd give a colleague at your desk are what no link holds.
- Name one accepted example from your team if the kind is new to the session.

## Review it

Read the lines above the draft first. They say how much of it needs you.

**Read all of it:**

- a design doc and an epic, since the reasons and the promises are yours;
- a message to another team or to someone who decides about your work;
- a comment that disagrees with someone;
- a pull request description for a change to data, access or a public interface.

**Read part of it:**

- a story: the conditions that show it is done, and what is out;
- a how-to: the steps that change or delete something. Better, have someone run it once.

**Read only the lines on top:**

- the description of any other pull request;
- a reply that says something is fixed;
- reference documentation, which the session checks against the code.

This holds only while the lines are true. For the first ten or so drafts, read one "only these lines"
draft in full now and then. If you find a wrong claim that no line named, read that kind in full again.

**Batch it.** Ask for these together, and answer by number:

- the stories of one epic;
- all replies in one review round;
- the descriptions of a series of pull requests.

Don't batch design docs or epics, since each needs your whole attention. Nothing is posted without your yes to
that number.

If you correct the same thing twice, have the session add it to `~/.claude/rules/drafts.md` as one line.
