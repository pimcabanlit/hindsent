"use client";

import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";

import { blocks, type Call, type Turn } from "@/lib/judges";

import { Paragraph, Proof } from "./reply";

// Her chat, played from her recorded turns: a question is typed and sent, she reads the tabs her recording says she
// read, in that order, and her reply comes a paragraph at a time. Faster than she ran, and nothing new is asked.

type Live = { id: string; phase: "typing" | "working" | "answering"; n: number };

const FILE = { budget: "your budget sheet", planner: "your planner" } as const;

/** What she is doing during one of her recorded tool calls, in words. */
function doing(c: Call): string {
  if (c.tool === "read_range" && c.tab) return `Reading ${c.tab} in ${c.file ? FILE[c.file] : "your sheets"}`;
  if (c.tool === "find_words" && c.words) return `Looking for “${c.words}” in ${c.file ? FILE[c.file] : "both files"}`;
  if (c.tool === "add_up" && c.tab) return `Adding up ${c.tab}`;
  if (c.tool === "run_code") return "Working it out with her own code";
  return "Working";
}

function still(): boolean {
  return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function Asked({ turn }: { turn: Turn }) {
  return (
    <div className="said">
      <p className="me">{turn.question}</p>
      <div className="her">
        {blocks(turn.parts).map((b, i) => (
          <Paragraph key={i} block={b} turn={turn} />
        ))}
      </div>
      <details className="how">
        <summary>How she worked it out, in {turn.seconds} seconds</summary>
        <Proof turn={turn} />
      </details>
    </div>
  );
}

/** Her chat box, with the questions she was asked on practice data, each played back as she answered it. */
export function Chat({ turns, big, like }: { turns: Turn[]; big: ReactNode; like: string }) {
  const [asked, setAsked] = useState<string[]>([]);
  const [live, setLive] = useState<Live | null>(null);
  const [hint, setHint] = useState(false);
  const log = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const [tall, setTall] = useState<number | null>(null);
  const turn = turns.find((t) => t.id === live?.id);

  // the same size as another tab's box (Pim, Dec 29), measured with no paint between, from 600px wide; under that, its
  // own size, since the other box stacks taller than a phone's screen
  useLayoutEffect(() => {
    const me = box.current;
    if (!me) return;
    const measure = () => {
      if (window.innerWidth < 600) return setTall(null);
      const other = document.querySelector<HTMLElement>(like);
      const panel = other?.closest<HTMLElement>("[hidden]") ?? null;
      if (!other) return;
      if (panel) panel.hidden = false;
      const h = other.getBoundingClientRect().height;
      if (panel) panel.hidden = true;
      setTall(h > 0 ? Math.round(h) : null);
    };
    measure();
    void document.fonts?.ready.then(measure);
    const watch = new ResizeObserver(measure);
    watch.observe(me.parentElement ?? me);
    return () => watch.disconnect();
  }, [like]);

  useEffect(() => {
    if (!live || !turn) return;
    const parts = blocks(turn.parts).length;
    const step = (next: Live | null, ms: number) => {
      const t = setTimeout(() => {
        if (next) setLive(next);
        else {
          setLive(null);
          setAsked((a) => [...a, turn.id]);
        }
      }, ms);
      return () => clearTimeout(t);
    };
    if (live.phase === "typing")
      return live.n < turn.question.length
        ? step({ ...live, n: live.n + 1 }, 22)
        : step({ ...live, phase: "working", n: 0 }, 300);
    if (live.phase === "working") {
      const each = Math.min(700, Math.max(350, 3200 / Math.max(1, turn.calls.length)));
      return live.n < turn.calls.length - 1 ? step({ ...live, n: live.n + 1 }, each) : step({ ...live, phase: "answering", n: 1 }, each);
    }
    return live.n < parts ? step({ ...live, n: live.n + 1 }, 650) : step(null, 400);
  }, [live, turn]);

  useEffect(() => {
    const box = log.current;
    if (!box) return;
    // follow her as she answers, until her answer fills the box: then the question stays at its top
    const said = box.querySelectorAll<HTMLElement>(".said");
    const last = said[said.length - 1];
    const bottom = box.scrollHeight - box.clientHeight;
    const question = last ? box.scrollTop + last.getBoundingClientRect().top - box.getBoundingClientRect().top - 16 : bottom;
    box.scrollTo({ top: Math.max(0, Math.min(bottom, question)) });
  }, [asked, live]);

  const ask = (id: string) => {
    if (live) return;
    setHint(false);
    if (still()) setAsked((a) => [...a, id]);
    else setLive({ id, phase: "typing", n: 0 });
  };
  const left = turns.filter((t) => !asked.includes(t.id) && t.id !== live?.id);
  const typed = live?.phase === "typing" && turn ? turn.question.slice(0, live.n) : "";

  return (
    <div className="stage chat" ref={box} style={tall ? { blockSize: tall } : undefined}>
      <div className="chat-log" ref={log} role="log" aria-label="Her chat" tabIndex={0}>
        {asked.length === 0 && !live && (
          <div className="chat-empty">
            <span className="chat-big" aria-hidden="true">
              {big}
            </span>
            <p className="chat-hello">Ask me about Andi&rsquo;s budget and plans.</p>
            <p className="why">Each question below was asked on practice data. Pick one and watch her answer it.</p>
            <ul className="chat-picks">
              {turns.map((t) => (
                <li key={t.id}>
                  <button type="button" onClick={() => ask(t.id)}>
                    {t.question}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {asked.map((id) => {
          const t = turns.find((x) => x.id === id);
          return t && <Asked key={id} turn={t} />;
        })}
        {live && turn && live.phase !== "typing" && (
          <div className="said">
            <p className="me">{turn.question}</p>
            {live.phase === "working" ? (
              <p className="busy">
                <span className="dots" aria-hidden="true">
                  <i />
                  <i />
                  <i />
                </span>
                {turn.calls[live.n] ? doing(turn.calls[live.n]!) : "Working"}
              </p>
            ) : (
              <>
                <div className="her">
                  {blocks(turn.parts)
                    .slice(0, live.n)
                    .map((b, i) => (
                      <Paragraph key={i} block={b} turn={turn} />
                    ))}
                </div>
                <p className="busy">
                  <span className="dots" aria-hidden="true">
                    <i />
                    <i />
                    <i />
                  </span>
                  Typing
                </p>
              </>
            )}
          </div>
        )}
      </div>
      {!live && asked.length > 0 && (
        <div className="chat-more" role="group" aria-label="Ask her another">
          {left.length > 0 ? (
            left.map((t) => (
              <button key={t.id} type="button" className="pill" onClick={() => ask(t.id)}>
                {t.question}
              </button>
            ))
          ) : (
            <button type="button" className="pill" onClick={() => setAsked([])}>
              Start over
            </button>
          )}
        </div>
      )}
      <div className="chat-box">
        <input
          readOnly
          value={typed}
          placeholder={live ? "" : "Pick a question above"}
          aria-label="Your question"
          onClick={() => !live && setHint(true)}
        />
        <button type="button" className="send" aria-label="Send" onClick={() => !live && setHint(true)}>
          <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <path d="M12 19V5M5 12l7-7 7 7" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
      </div>
      <p className="why chat-hint" role="status">
        {hint
          ? "This page plays her recorded answers, so it can't send a question of your own. Pick one of hers above."
          : ""}
      </p>
    </div>
  );
}
