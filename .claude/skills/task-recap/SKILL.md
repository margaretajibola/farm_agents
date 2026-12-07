---
name: task-recap
description: Write a plain-language walkthrough of a finished task from docs/TASKS.md so the project owner fully understands what was built, how it works and why. Use this whenever a task is finished or merged, before starting the next task, and whenever the user says things like "recap", "walk me through it", "explain what was done", "what did we build", "help me understand this task" or "I want to understand before moving on", even if they do not name the skill.
---

# Task recap

The owner of this project is building it to learn, and to show it in a
portfolio. They direct the work but do not write most of the code, so after a
task they can be left with working software they could not explain to someone
else. A recap closes that gap. The test of a good one: after reading it, the
owner could explain the task to an interviewer and find their way around the
code without help.

A recap is written for a capable reader who is new to the topic. It is not a
changelog and not a status report.

## When to write one

- A task from `docs/TASKS.md` has passed its "done when" conditions.
- Before starting the next task, if the previous one has no recap yet.
- When the user asks to understand a task, whether or not they say "recap".

One recap per task, saved as `docs/recaps/task-<number>-<short-name>.md`, for
example `docs/recaps/task-5-orchestrator.md`. If a recap for that task
already exists, update it instead of writing a second one.

## Before writing: look, do not remember

Everything in a recap must be true of the code as it is now. Work from the
repository, not from memory of the session, because a recap that describes
what was planned instead of what was built teaches the wrong thing.

1. Read the task's block in `docs/TASKS.md`, and the parts of `docs/SPEC.md`
   and `CLAUDE.md` it relies on.
2. Find the task's commits (`git log --oneline`) and read the diff. Read each
   file the task added or changed in full.
3. Run the tests for the task and note the real result.
4. Run every command you plan to show, and paste its real output. If a
   command needs something that is not set up (a database URL, an API key),
   say exactly what is needed instead of showing output you did not see.
5. Note the commit the recap describes, so it is clear later what it covers.

## What goes in a recap

Use this structure. Keep the headings so recaps are easy to compare across
tasks, but let the content under each one be as short or long as the task
deserves.

```markdown
# Task <N>: <name>

Covers commit <short hash> on main. Written <date>.

## What this task added
Two or three sentences. What exists now that did not before, and what part
of the whole assistant it is. Say what it does for a customer of the farm
shop where that applies.

## Try it yourself
Three to five commands the owner can paste, each with the real output and one
line saying what to notice in it. Start with the smallest thing that shows
the task working.

## The files
A table: file, what it is for, in one plain sentence each. Include tests.

## How it works
Follow one concrete example from start to finish, such as a single customer
question or a single order. Name each step, the function that does it, and
link to it (`farm/tools/orders.py:210`). Show short excerpts of the real
code, 5 to 15 lines, only where seeing it helps. A small diagram is welcome
when there are more than three moving parts.

## Decisions and why
The choices that shaped the task. For each: what was chosen, what the
alternative was, and why this one won. Include choices that go against what
a newcomer would expect.

## Words to know
Terms this task introduced, each defined in one or two sentences with where
it shows up in this project. Skip terms earlier recaps already cover, and
link back to them instead.

## How it is tested
What the tests prove, grouped by what they protect, not listed one by one.
The command to run them and the real result. Say what is NOT tested.

## Still open
Gaps, known limits and decisions waiting on the owner. Things later tasks
need to know.

## Check yourself
Four to six questions that can only be answered by understanding the task,
not by memorising it ("What stops the model confirming an order by itself?").
Put the answers at the end, under their own heading, so they can be skipped.
```

## How to write it

- **Plain words first.** Explain an idea in everyday language before using
  its technical name, then use the name consistently. Define a term the first
  time it appears.
- **Explain why, not only what.** "Stock is checked again inside the confirm
  transaction" is a fact. "Two customers can both hold a draft for the last
  box of eggs, so the check has to happen at the moment stock is taken" is
  understanding.
- **Be concrete.** Use the real product names, postcodes and numbers from the
  seed data. Follow a real example through the code.
- **Point at the code.** Give `path:line` for every function you mention so
  the owner can open it. Line numbers drift, so take them from the files as
  they are when you write.
- **Be honest about limits.** If something is untested, simplified or
  deferred, say so plainly. The owner will be asked about weak spots and
  should hear them here first.
- **Do not pad.** Leave out anything the owner would not miss. A short recap
  that is read beats a complete one that is skimmed.

## What a recap must not do

- Do not change code, tests or the spec while writing a recap. If you find a
  bug or a gap, put it under "Still open" and tell the owner.
- Do not include secrets, API keys or real connection strings. Use the
  placeholder names from `.env.example`.
- Do not commit or push the recap unless the owner asks.

## After writing

Tell the owner where the file is and give a five-line summary in chat: what
the task added, the one idea most worth understanding, and anything under
"Still open" that needs their decision. Then offer to go deeper on any part.
