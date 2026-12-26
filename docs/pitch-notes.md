# Pitch notes

Pim's raw notes for the public post and the demo's scenes, written on Dec 27 (Manila). They are a starting point for the
demo script and the judge's walkthrough (`build-plan.md`), not final copy. Kept as Pim wrote them; "x" marks a detail
still to fill in.

## The post, a draft

> This new year might be the best time to start organizing your expenses and your plans!
>
> Introducing Fleur, your personal finance and life management companion!
>
> Fleur helps you get ahead of your money and plans everything in advance.
>
> As a persistent agent, Fleur helps avoid cash downfall by tracking cash balances regularly, budget for expenses
> anticipated for the next month, reminds you when you forgot to update your tracker every x days, and remembers your
> past decisions!
>
> Planning doesn't have to be boring or scary. Fleur is here to help keep things enjoyable!
>
> My entry for this hackmas!

## Scenes

A phone notification pops up:

1. "Hey Pim, I saw in the email that the group will have a trip to Vietnam. Want to prepare and budget for x x x x x?"
2. "Hey Pim, it's been 7 days since you last updated your expenses tracker. We can update it together!"
3. "Hey Pim, the big expense last month might lead to a cash shortfall in 6 months and you have x planned during that
   time. Want to reallocate some from your budget?"

Memory (Pinecone):

4. "Hey Fleur, what gifts did we come up for my mom and dad last year?"

## Before these go in the demo

Claude's notes, from the guardrails in `CLAUDE.md`:

- Every scene runs on invented data in the demo account: the trip email, the tracker, last month's big expense and last
  year's gifts are all written for the demo, never taken from Pim's own mail, planner or budget.
- Scene 3's shortfall and its date come from plain code over the budget sheet, and the reallocation is a proposal Pim
  approves. Fleur explains the numbers; she gives no investing advice.
- Scene 4 needs last year's gift notes in her memory first, saved from Pim's own answers, since email can't write to
  memory.
- Fleur's lines are templates in code filled with counted numbers, so each scene's wording goes into
  `look-and-feel.md` before it is built.
