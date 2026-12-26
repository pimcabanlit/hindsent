## Summary

<!-- What changed and why, with a link to the conversation or issue that asked for it.
     Name the build-plan task when there is one (for example: Phase 2, task 3). -->

## Testing

<!-- Pasted evidence, not "it works": the commands and their output, and links. -->

- [ ] The repo's checks (CLAUDE.md, Commands), with output
- [ ] A screen change: screenshots at 375px and 1280px
- [ ] A change to the history test, the regret rules or the agent: results on the practice mailbox, before and after
- [ ] A safety rule or a connector policy: the refusal shown on a live Sprite, not only on a laptop
- [ ] A Fly, Composio or Claude call added or changed: its docs page and what it costs per run

## Risk

<!-- The tier from REVIEW.md (Low, Medium or High) and the file that sets it.
     The highest tier touched wins; when unsure, go one tier up. -->

**Tier:**

- [ ] High tier only: `/security-review` run, and every finding answered below
- [ ] No key, token or real person's mail in the diff, fixtures or screenshots (both scans pass)
- [ ] Nothing here changes a live Sprite, a connector, spending or a real mailbox without Pim's go-ahead

## How to revert

<!-- Usually "revert this PR", plus anything extra: a Sprite to delete, a connector policy to restore, mail to
     undo, a key to replace. -->

## Review findings

- [ ] Every review finding (the AI reviewer, `/security-review`, Pim) is fixed, or answered with a reason
