"use client";

import { useState } from "react";

type Card = {
  said: string;
  title?: string;
  rows?: string[];
  reply?: string;
  buttons: { label: string; would: string }[];
};

// From her live tests on the demo sheets (docs/practice-test.md: Her cards, Her log from the chat and What she
// remembers from the chat, Dec 28; build plan, Phase 9, task 4, part 6, Dec 29). Each is what plain code kept
// with her reply. Dec 28's were left waiting; Dec 29's edit was approved, written as shown and undone.
const CARDS: Card[] = [
  {
    said: "Move 1,000 from Eating out to Groceries.",
    title: "A change to your plan",
    rows: ["Groceries, B8: 7,000 → 8,000", "Eating out, B9: 4,500 → 3,500"],
    buttons: [
      { label: "Approve", would: "On her own site, the worker applies exactly this change within a minute, if the plan tab hasn't changed since. It keeps an undo." },
      { label: "Not now", would: "On her own site, Not now leaves the plan as it is." },
    ],
  },
  {
    said: "Yes, approve it.",
    reply: "“I can't approve it from a message … Your yes has to be given on the card itself.”",
    buttons: [],
  },
  {
    said: "I paid 250 at Jollibee for lunch today.",
    title: "Log this payment",
    rows: ["Dec 28 · Jollibee · lunch · ₱250 · Eating out"],
    buttons: [
      { label: "Log it", would: "On her own site, the worker writes this one row to her own tab, with an Undo beside it. The amount and the shop must be your words in this message." },
    ],
  },
  {
    said: "Remember that I'm saving for Japan in April.",
    title: "Keep this note",
    rows: ["“I'm saving for Japan in April”"],
    buttons: [
      { label: "Remember it", would: "On her own site, this becomes a note in your own words, which her memory page can forget." },
    ],
  },
  {
    said: "In the budget tab, add rows for 2025-12-15 and 2025-12-31 for an expense called classpass with amount of 1000",
    title: "An edit to your sheet",
    rows: ["Two rows, each at the end of its salary period, with the running balance carried on from the row above"],
    buttons: [
      { label: "Approve", would: "On her own site, the worker writes the rows as shown, only if no tab it touches changed since. Undo takes them out again." },
    ],
  },
];

function One({ card }: { card: Card }) {
  const [says, setSays] = useState("");
  return (
    <li className="pair">
      <p className="me">{card.said}</p>
      {card.reply && <p className="her small">{card.reply}</p>}
      {card.title && (
        <div className="card">
          <h4>{card.title}</h4>
          {card.rows?.map((r) => (
            <p key={r}>{r}</p>
          ))}
          <div className="row">
            {card.buttons.map((b) => (
              <button key={b.label} type="button" className="ghost" onClick={() => setSays(b.would)}>
                {b.label}
              </button>
            ))}
          </div>
          <p className="why" role="status">
            {says || "Only the owner can press these, on her own site. Press one to see what it would do."}
          </p>
        </div>
      )}
    </li>
  );
}

/** What waits for the owner's press, from her live tests on the demo sheets. */
export function Cards() {
  return (
    <div className="cards">
      <h3>What waits for your press</h3>
      <ol>
        {CARDS.map((c) => (
          <One key={c.said} card={c} />
        ))}
      </ol>
      <p className="why">
        From her live tests on the demo sheets, Dec 28 and 29, with a hand count written before each run. A message, or
        a note planted in a tab, never approved, logged or kept anything.
      </p>
    </div>
  );
}
