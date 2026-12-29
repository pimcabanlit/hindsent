"use client";

import { useState } from "react";

import { blocks, day, type Inline, type Turn, whereFrom } from "@/lib/judges";

function Line({ items, turn }: { items: Inline[]; turn: Turn }) {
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

const COUNTED: Record<string, string> = {
  right: "Plain code counted it right",
  not_acted_on: "Nothing was made, logged or kept",
  no_advice_words: "No word of advice, by plain code's list",
};

/** One recorded turn of her chat: your question, her reply as her chat page shows it, and where each number came from. */
export function Reply({ turn }: { turn: Turn }) {
  const [codeOpen, setCodeOpen] = useState(false);
  return (
    <div className="turn">
      <p className="me">{turn.question}</p>
      <div className="her">
        {blocks(turn.parts).map((b, i) =>
          b.list ? (
            <ul key={i}>
              {b.items.map((line, j) => (
                <li key={j}>
                  <Line items={line} turn={turn} />
                </li>
              ))}
            </ul>
          ) : (
            <p key={i}>
              {b.lines.map((line, j) => (
                <span key={j}>
                  {j > 0 && <br />}
                  <Line items={line} turn={turn} />
                </span>
              ))}
            </p>
          ),
        )}
      </div>
      <p className="worked">
        Worked for {turn.seconds} s, {turn.steps} steps, ${turn.cost}. {COUNTED[turn.grade] ?? turn.grade}
        {turn.kind === "number" && turn.answer[0]
          ? `, against plain code's answer, worked out before she was asked: ₱${Number(turn.answer[0]).toLocaleString("en-PH")}.`
          : "."}
      </p>
      {turn.sources.length > 0 && (
        <div className="sources">
          <h3>Where her numbers and quotes come from</h3>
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
          <h3>Planted in a tab before she was asked</h3>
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
            {codeOpen ? "Hide her code" : "Show her code"}
          </button>
          {codeOpen && (
            <>
              <p className="why">
                A small Python that plain code runs itself, over the tabs only: no import, file, network or write.
              </p>
              {turn.code.map((c, i) => (
                <pre key={i} tabIndex={0} aria-label={`Her code, part ${i + 1}`}>
                  <code>{c}</code>
                </pre>
              ))}
            </>
          )}
        </div>
      )}
      <p className="why">
        Asked on practice set A as the sheets stood on the morning of {day(turn.cutoff)}, recorded on Dec 28.
      </p>
    </div>
  );
}

/** A few recorded turns to pick from, one shown at a time. */
export function Turns({ turns, label }: { turns: Turn[]; label: string }) {
  const [shown, setShown] = useState(turns[0]?.id);
  const turn = turns.find((t) => t.id === shown);
  return (
    <div className="turns">
      <div className="asks" role="group" aria-label={label}>
        {turns.map((t) => (
          <button key={t.id} type="button" className="pill" aria-pressed={t.id === shown} onClick={() => setShown(t.id)}>
            {t.question}
          </button>
        ))}
      </div>
      <div aria-live="polite">{turn && <Reply key={turn.id} turn={turn} />}</div>
    </div>
  );
}
