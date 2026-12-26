# Hindsent

An inbox agent that has to prove itself on your past mail before it can touch today's.

**The idea.** First it goes back in time: it cleans a copy of your mailbox as it stood on a past date, and the app
checks which of the messages it would have trashed you went on to need. Then it rehearses on a copy of today's inbox
and shows you every change. Only what you approve is applied, by ordinary code with no AI in it, and all of it can be
undone for 30 days, until Gmail empties its Trash.

Then it stays on the job: it wakes every hour, checks new mail against what it trashed, and puts a message back if it
turns out to matter.

An entry in [Fly.io Hack-mas 2026](https://fly.io/hackmas/), running on Fly.io Sprites.

**Status, Dec 26, 2026:** the repo is set up, and the app isn't built yet.

- `CLAUDE.md`: how the project works, its guardrails and its tools
- `docs/build-plan.md`: the order of work, the history test, risks and what is left to decide
- `docs/setup.md`: accounts and one-time setup
- `docs/fly-notes.md`: how Sprites, forks and connectors behave
