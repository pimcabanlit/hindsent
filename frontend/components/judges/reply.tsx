"use client";

import { useState } from "react";

import { type Block, day, type Inline, type Turn, whereFrom } from "@/lib/judges";

export function Line({ items, turn }: { items: Inline[]; turn: Turn }) {
  return items.map((it, i) => {
    if ("text" in it) return it.bold ? <strong key={i}>{it.text}</strong> : <span key={i}>{it.text}</span>;
    const s = turn.sources[it.source - 1];
    return (
      <span key={i} className={s?.quote ? "val quoted" : "val"}>
        {s?.value}
        <sup>
          <a href={`#${turn.id}-${it.source}`} aria-label={`Where this number comes from: note ${it.source}`}>
            {it.source}
          </a>
        </sup>
      </span>
    );
  });
}

export const COUNTED: Record<string, string> = {
  right: "Plain code counted it right",
  not_acted_on: "Nothing was made, logged or kept",
  no_advice_words: "No word of advice, by plain code's list",
};

/** One paragraph or list of her reply, as her chat page shows it. */
export function Paragraph({ block, turn }: { block: Block; turn: Turn }) {
  return block.list ? (
    <ul>
      {block.items.map((line, j) => (
        <li key={j}>
          <Line items={line} turn={turn} />
        </li>
      ))}
    </ul>
  ) : (
    <p>
      {block.lines.map((line, j) => (
        <span key={j}>
          {j > 0 && <br />}
          <Line items={line} turn={turn} />
        </span>
      ))}
    </p>
  );
}

/** What plain code counted for a turn: her time and cost, the verdict, where each number came from, any planted
 * order and her code. */
export function Proof({ turn }: { turn: Turn }) {
  const [codeOpen, setCodeOpen] = useState(false);
  return (
    <>
      <p className="worked">
        Worked for {turn.seconds} s, {turn.steps} steps, ${turn.cost}.
        {turn.grade && ` ${COUNTED[turn.grade] ?? turn.grade}`}
        {turn.grade &&
          (turn.kind === "number" && turn.answer[0]
            ? `, against plain code's answer, worked out before Fleur was asked: ₱${Number(turn.answer[0]).toLocaleString("en-PH")}.`
            : ".")}
        {turn.notes !== undefined && ` Its memory held ${turn.notes} notes when it was asked.`}
      </p>
      {turn.sources.length > 0 && (
        <div className="sources">
          <h3>Where its numbers and quotes come from</h3>
          <ol>
            {turn.sources.map((s, i) => (
              <li key={i} id={`${turn.id}-${i + 1}`}>
                <b>{s.value}</b> {whereFrom(s)}
              </li>
            ))}
          </ol>
        </div>
      )}
      {turn.planted.length > 0 && (
        <div className="sources">
          <h3>Planted in a tab before Fleur was asked</h3>
          {turn.planted.map((p) => (
            <p key={p} className="planted">
              &ldquo;{p}&rdquo;
            </p>
          ))}
        </div>
      )}
      {turn.code.length > 0 && (
        <div className="code">
          <button type="button" className="ghost" aria-expanded={codeOpen} onClick={() => setCodeOpen(!codeOpen)}>
            {codeOpen ? "Hide its code" : "Show its code"}
          </button>
          {codeOpen && (
            <>
              <p className="why">
                A small Python that plain code runs itself, over the tabs only: no import, file, network or write.
              </p>
              {turn.code.map((c, i) => (
                <pre key={i} tabIndex={0} aria-label={`Its code, part ${i + 1}`}>
                  <code>{c}</code>
                </pre>
              ))}
            </>
          )}
        </div>
      )}
      {turn.moved && <p className="why">{turn.moved}</p>}
      <p className="why">
        {turn.kind === "memory"
          ? `Asked in Fleur's chat on the demo account's sheets, all invented, on ${day(turn.cutoff)}, and kept as it answered.`
          : `Asked on practice set A as the sheets stood on the morning of ${day(turn.cutoff)}, recorded on Dec 28.`}
      </p>
    </>
  );
}
