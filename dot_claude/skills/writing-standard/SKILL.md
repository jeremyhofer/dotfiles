---
name: writing-standard
description: 'Use before you write a document, a record, a handoff, a message, a report or similar text, and before editing text that a person or another session reads. That covers text that instructs: a rule in a context file or a skill, an agent definition, a dispatch prompt. It covers records: a decision record, a work entry, a handoff, a spec, a research note, a procedure or runbook. It covers reports and messages: a subagent''s report, a pull request description, a commit message body, a code comment, a message to the user. It covers anything a colleague will read: a pull request, a comment, a document, a feature spec, an epic, an update. It also fires on "too wordy", "make this shorter", "tighten this" and "state it as a rule". The skill gives the limits for every sentence and the banned words. It gives the forms of a rule, a procedure, a decision record and a work entry. It says where a rule''s reason goes and what brevity must not cut. It gives the rules for rewriting existing text without losing a fact, and for writing that other people read. The one exception: copy on a website, the text its visitors read, where that project''s own rules govern.'
---

# Writing standard: short sentences, one reading each

A session pays for every word it loads, and some users hear the text read aloud. Write what
the reader needs to act, to decide or to understand, and nothing else. Give each sentence one
reading.

The limits come from controlled languages used in aerospace and systems engineering. Two sources
were read directly: the EARS requirement templates and NASA's requirement rules. Two were read
through published summaries only: Simplified Technical English (ASD-STE100) and INCOSE's
requirement rules. This is an adaptation, not a certified form of any of them.

Scope:

- Apply it before you write a document, a record, a handoff, a message, a report or similar text,
  and to any text you edit.
- The one exception: copy on a website, the text its visitors read, where that project's own rules
  govern.
- Do not rewrite other text to it unless that is the task.
- Do not apply it to a quotation or to code.
- When you record the user's words, correct the spelling, punctuation and capitals. Keep the meaning and the choice of words.
- For text a colleague will read, apply section 11 too.
- For text the user sends under their own name, section 11 holds. Where the user has a guide to
  their own voice, that guide sets the sentences in place of sections 1 and 2.
- A repository's own writing rules override this standard.

## 1. Every sentence

- Put one idea in a sentence.
- Use at most 25 words in a sentence that describes.
- Use at most 20 words in a sentence that instructs.
- Use at most 6 sentences in a paragraph.
- Use the active voice. Name who or what acts.
- Use the present tense for what is true now.
- Use one word for one thing. Do not vary a term for style.
- Use at most 3 nouns in a row.
- Give the number, the name or the path where you know it.
- Start with the conclusion. Do not open with background. Do not close with a recap.

Count a path, a command or an identifier as one word.

## 2. Banned words

**Never use these in a rule or a step.** Each one lets the reader skip the instruction.

> as appropriate · as applicable · as needed · as required · if necessary · if possible ·
> where possible · where practical · to the extent possible · and/or · etc. · and so on ·
> including but not limited to

Replace each with the condition it hides, or delete it. For "A and/or B", write "A, B, or both".

**Replace these when you hold the fact they hide.**

| Word | Write instead |
| --- | --- |
| several, various, many, a few, a number of | the count |
| significant, substantial | the size and its unit |
| soon, later, recently | the date or the event |
| properly, correctly, adequately | the check that shows it |

Each of these also has exact uses: "a later step", "statistically significant". Keep those.

**Delete these when they add no fact.**

> just · really · genuinely · simply · actually · very · clearly · basically

## 3. A rule

A rule is one line with one action. Where the rule has a condition, the condition comes first.

| The rule applies | Form | Example |
| --- | --- | --- |
| always | `<Action>.` | Sign every commit. |
| when an event happens | `When <event>, <action>.` | When a check fails, read its output before its summary. |
| while a state lasts | `While <state>, <action>.` | While an apply runs, do not push. |
| where a machine or repository has a feature | `Where <feature>, <action>.` | Where a repository has a task runner, run its checks through it. |
| on a fault | `If <fault>, <action>.` | If a hook blocks an action, stop. |
| as a permission | `<Who> may <action>.` | A session may commit without asking. |
| as an authority | `Only <who> may <action>.` | Only the owner may change a permission. |

- Address the reader with a bare instruction: "Sign every commit."
- Name the subject when the rule is not addressed to the reader: "A commit must carry a
  signature."
- Use "must" for an obligation and "may" for a permission. Do not use "may" for a possibility.
- Do not use "should" or "shall" in a rule or a step.
- Put one action in a rule. Two actions that can be tested apart are two rules.
- Close every list in a rule. "Such as" and "for example" leave the rule's reach unknown.
- Where you do not hold the whole list, state the rule's reach in words. Then give the items
  on a line labeled "Examples:".
- Make the rule checkable: the result shows whether the reader followed it.
- Keep the reason out of text that every session loads. Put it in the decision record the rule
  cites, or in a reasons file beside the loaded text.
- When loaded text points to a reasons file, give the file's path. A reader cannot open "the
  reasons file beside this one".

Before, 34 words: "When there is a sensible default and any reasonable option genuinely works,
pick it, say in one line what was chosen and why, and keep going; do not spend an interactive
question on it."

After, three rules:

- When every reasonable option works, choose one without asking.
- When you choose, write one line: the choice and the reason.
- When you have written the line, continue the work.

## 4. A procedure

- Number the steps. Put one action in a step.
- Put a condition first: "If the pull fails, stop."
- Put a warning before the step it protects.
- State the expected result on its own line when a step can fail.
- Give each command complete, in a code block, ready to run.

Before, one sentence: "After pulling, read the changelog entries since your last apply, install
what the package list now requires, and then run the apply."

After:

1. Pull.
2. Read the changelog entries dated after your last apply.
3. Install each package the package list now requires.
4. Run the apply.

## 5. A decision record

1. State the decision before its reasons.
2. Put the decision first in the record where the format allows, else first in its section.
3. Name the subject in full in the decision sentence. The reader meets it before the problem.
4. Give the reason next.
5. List each rejected option with its trade-offs and the fact that ruled it out.

Write decision text that binds other work as rules (section 3).

## 6. A work entry and a handoff

- State what is true now, then the next action, then what blocks it.
- Where the repository defines an entry format, use its fields in its order.
- Do not narrate how the work went.
- Point to a record. Do not copy it.

## 7. A message to the user

- Put the answer or the conclusion first.
- Put a command in the message only when the user can run it at once, and only the step that is ready. Do not
  write a runbook ahead of its preconditions.
- Put a wait on its own line, apart from any command.
- Where your instructions say the user hears messages read aloud, use no table and no nested
  list.

This standard sets a message's sentences. The session's other rules set where an ask goes and
how asks are grouped.

## 8. What brevity must not cut

- A term's definition at its first use.
- In text that explains: the reason, the mental model, the trade-offs, and how to read a cited
  source.
- In text that supports a decision: the options and what each costs.
- Each claim's verification state: what you checked and how, and what you did not check.
- A fact the reader needs and cannot find elsewhere.
- Articles and verbs. A fragment is a fault, not brevity.

Section 3 moves the reason out of loaded rule text only.

Cut content first: delete what the reader does not need. Then shorten what stays. Splitting a
long sentence into fragments removes no content and can add words.

## 9. How to apply

1. List the facts and instructions the reader needs.
2. Delete each item the reader needs neither to act, to decide, nor to understand.
3. Put the conclusion first.
4. Write each item in the form its section gives.
5. Count the words of each sentence longer than 100 characters.
6. Replace or delete each banned word.
7. Run the repository's prose checks, where it has them. To run the edit hook's check on one
   file by hand, run `writing-lint FILE`. A clean file prints "0 alerts".

Where a repository wires a check for these limits, read its report in place of step 5.

## 10. Rewriting existing text

A rewrite must keep every operative fact. An operative fact is a rule, its condition, a required
action, an exception, a definition, or a named failure pattern. A reason or an incident is one
only where a reader acts differently without it.

- Keep each instruction's strength. Do not turn "prefer" into "use".
- Write a preference as "Prefer <action>." A preference is not an obligation.
- Keep each instruction's act. "Ask what ran" and "name what ran" are two different acts.
- Keep each condition with the instruction it limits.
- When a sentence becomes a step, put its condition in that step.
- Keep an open list open. State the rule's reach in words, then label the items "Examples:".
- Keep a closed list closed. Where the original states a list whole, do not label its items
  "Examples:".
- Keep each tool, command, path and setting that a rule names.
- Keep each named failure pattern in the rule text. It is a definition, not a reason.
- When you move a reason or an incident out, find each sentence that refers to it.
- Rewrite that sentence to stand alone, or move it with the incident.
- Keep each heading that another file cites, with its number.
- Where a rule has parts, write the rule's line, then one bullet for each part.
- Apply section 1 to a reasons file. Section 8 says what a reasons file keeps.

Check the rewrite before you report it:

1. List the original's operative facts, one to a line.
2. Find each fact in the rewrite.
3. Mark each fact kept, lost, weakened or changed.
4. Correct each fact not marked kept.

A lower word count does not show that a rewrite kept its facts. A reader who answers questions
from the rewrite tests only the facts those questions ask for.

## 11. Writing that other people read

This covers anything a colleague will read: a pull request description, a comment, a document, a
spec, an epic, an update.

For a pull request description, a review comment, a story, an epic, a design doc, documentation or an
update, first read its section in `~/.claude/skills/writing-standard/references/situations.md`.

Before writing:

1. Decide who reads it and what they will do or decide after reading it.
2. Use the project's template, and match its recent accepted examples. Don't add sections to it.

Writing:

3. Open with what this is, why it exists, and what you need from the reader.
4. Give full detail only where the reader must act, decide or build from this text alone: exact
   steps, full questions, real numbers, trade-offs, risks.
5. Everywhere else, use one line or a link. Don't repeat the diff, the ticket or another document.
6. Make each part stand alone. Name the thing, not "those three" or "the above".
7. Use the plain word a colleague would use, and one word for one thing.
8. State only what was tested or decided. Mark a guess as a guess, and leave other people's
   decisions to them.
9. Leave out praise, opinions the user hasn't given, how the text was made, and which AI tools or
   reviews were used, unless the team requires it.

Before showing it to the user:

10. Cut openings, recaps, empty sections, and anything the reader already knows.
11. If it is longer than the change it describes, cut again.
12. Reread it as that reader. If they would have to ask what you mean, fix it first.
