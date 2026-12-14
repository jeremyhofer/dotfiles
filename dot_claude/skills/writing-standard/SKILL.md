---
name: writing-standard
description: Use before writing or editing any text a person or a later session reads — a rule in a context file or a skill, a procedure or runbook, a decision record, a work-tracking entry, a handoff, a spec, a research note, a commit message body, a message to the user. Also fires on "too wordy", "make this shorter", "tighten this", "state it as a rule", and on a sentence over 25 words, a step over 20 words, or a vague word ("as appropriate", "etc.", "and/or"). Covers the limits for every sentence, the banned words, the form of a rule, a procedure, a decision record, a status and a message, where a rule's reason goes, and what brevity must not cut.
---

# Writing standard: short sentences, one reading each

A session pays for every word it loads, and the user may hear the text read aloud. Write only
what the reader needs to act or to decide. Give each sentence one reading.

The limits come from the controlled languages of aerospace and systems engineering: Simplified
Technical English (ASD-STE100), the EARS requirement templates, and the requirement rules of
INCOSE and NASA. This is an adaptation, not a certified form of any of them.

It applies to text you write or edit. Do not rewrite other text to it unless that is the task.
It does not apply to a quotation, to code, or to text written for the user to send as their own.

## 1. Every sentence

- Put one idea in a sentence.
- Use at most 25 words in a sentence that describes.
- Use at most 20 words in a sentence that instructs.
- Use at most 6 sentences in a paragraph.
- Use the active voice. Name who or what acts.
- Use the present tense for what is true now.
- Use one word for one thing. Do not vary a term for style.
- Use at most 3 nouns in a row.
- Give the number, the name or the path. Do not write "several" where you know the count.
- Start with the conclusion. Do not open with background. Do not close with a recap.

Count a path, a command or an identifier as one word.

## 2. Banned words

**Never use these in a rule or a step.** Each one lets the reader skip the instruction.

> as appropriate · as applicable · as needed · as required · if necessary · if possible · where
> possible · where practical · to the extent possible · and/or · etc. · and so on · including but
> not limited to

Replace each with the condition it hides, or delete it. For "A and/or B", write "A, B, or both".

**Replace these in any text.** Each one hides a fact the writer has.

| Word | Write instead |
| --- | --- |
| several, various, many, a few, a number of | the count |
| significant, material, substantial | the size and its unit |
| soon, later, recently | the date or the event |
| properly, correctly, adequately | the check that shows it |
| should | "must", or a bare instruction |

## 3. A rule

A rule is one line: a trigger, then an action.

| The rule applies | Form | Example |
| --- | --- | --- |
| always | `<Action>.` | Sign every commit. |
| on an event | `When <event>, <action>.` | When a check fails, read its output before its summary. |
| during a state | `While <state>, <action>.` | While an apply runs, do not push. |
| on a fault | `If <fault>, <action>.` | If a hook blocks an action, stop and report the block. |

- Address the reader with a bare instruction: "Sign every commit."
- Use "must" when the subject is not the reader: "A commit must carry a signature."
- Do not use "should" or "shall".
- Put one action in a rule. Two actions that can be tested apart are two rules.
- Make the rule checkable: the result shows whether the reader followed it.
- Keep the reason out of text that every session loads. Put it in the decision record the rule
  cites, or in a reasons file beside the loaded text.

Before, 34 words: "When there is a sensible default and any reasonable option genuinely works,
pick it, say in one line what was chosen and why, and keep going; do not spend an interactive
question on it."

After, three rules:

- If every option works, choose one without asking.
- When you choose, write one line: the choice and the reason.
- Continue the work after the choice.

## 4. A procedure

- Number the steps. Put one action in a step.
- Put a condition first: "If the run is queued, wait."
- Put a warning before the step it protects.
- State the expected result on its own line when a step can fail.
- Give each command complete, in a code block, ready to run.

Before, one sentence: "At the lock, answer each open question into the decision or drop it, turn
each confirmed assumption into a fact, and remove the review."

After:

1. Move each answered question into the decision, or delete it.
2. Change each confirmed assumption to a fact.
3. Delete the review section.

## 5. A decision record

1. State the decision first, in one or two sentences.
2. Give the reason next.
3. List each rejected option with the one fact that ruled it out.

Write decision text that binds later work as rules (section 3). The repository's record format
sets the sections; this standard sets the order inside them and the sentences.

## 6. A status: a work entry, a handoff, a report

- State what is true now, then the next action, then what blocks it.
- Use fixed fields in a fixed order. Do not narrate how the work went.
- Point to a record. Do not copy it.
- Say what you verified and how. Say what you did not verify.

## 7. A message to the user

- Put the answer or the ask first.
- Put one ask in a message.
- Where the user may hear the message read aloud, use no table and no nested list.

## 8. What brevity must not cut

- A term's definition at its first use, in one line.
- The reason, in a document that explains or that supports a decision. Section 3 moves the reason
  out of loaded rule text only.
- A fact the reader needs and cannot find elsewhere.
- Articles and verbs. A fragment is a fault, not brevity.

Cut content first: delete what the reader does not need. Then shorten what stays. Splitting a
long sentence into fragments removes no content and can add words.

## 9. How to apply

1. List the facts and instructions the reader needs.
2. Delete each item the reader can act without.
3. Put the conclusion or the ask first.
4. Write each item in the form its section gives.
5. Count the words of each sentence that runs past two lines.
6. Replace each banned word.
7. Run the repository's prose checks and its voice pass, where it has them.

Where a repository wires a check for these limits, the check's report is the count in step 5.
Where none is wired, count by hand.
