"use client";

import { type ReactNode, useEffect, useRef, useState } from "react";

import type { Judges, Step } from "@/lib/judges";

type Run = Judges["run"];
type Group = {
  steps: string[];
  says: (found: Record<string, number>, run: Run) => string;
};

const n = (x: number | undefined) => x ?? 0;
const many = (x: number, one: string, more = `${one}s`) =>
  `${x} ${x === 1 ? one : more}`;

// Her run's steps, as her trace names them, put together into what a person would call one thing she did
const GROUPS: Group[] = [
  {
    steps: ["wake", "settle"],
    says: () =>
      "Fly's 7:00 A.M. automation wakes Fleur's Sprite and starts its daily run.",
  },
  {
    steps: ["plan", "map", "corrections"],
    says: () =>
      "Reads the plan on your budget sheet, and the lines you corrected.",
  },
  {
    steps: ["mail"],
    says: (_f, r) =>
      `Looks for mail since its last run: ${n(r.counts.mail_new)} new.`,
  },
  {
    steps: ["read", "record"],
    says: (_f, r) =>
      n(r.counts.logged) > 0
        ? `Reads it on a fork that holds only that mail, and logs ${many(n(r.counts.logged), "expense")} to its tab.`
        : `Reads it on a fork that holds only that mail. ${n(r.counts.not_money) === 1 ? "It isn't" : "They aren't"} spending, so there's nothing to log.`,
  },
  {
    steps: ["planner", "planner_map"],
    says: (f) =>
      `Reads your planner, ${many(n(f.planner_map_tabs), "tab")} and ${n(f.planner_map_cells)} cells, and maps it on a fork. The map waits for your yes before anything is read by it.`,
  },
  {
    steps: ["memory", "followups", "reach_out", "site_copy"],
    says: (_f, r) =>
      `Checks its follow-ups, counts ${many(n(r.counts.quiet_days), "quiet day")} since a sheet changed, and saves the month for its budget page.`,
  },
  {
    steps: ["review"],
    says: (f) =>
      `Reviews last week: ${many(n(f.issues), "issue")}, each with one fix for you to accept or turn down.`,
  },
  {
    steps: ["look_ahead"],
    says: (f, r) =>
      `Looks two months ahead: ${n(f.entries)} planner entries, each searched in its memory. ${many(n(r.counts.coming), "cost")} ${n(r.counts.coming) === 1 ? "has" : "have"} no budget line.`,
  },
  {
    steps: ["dream"],
    says: (f, r) =>
      `Dreams over its ${n(f.looked)} notes for repeats, clashes and old ones. ${
        n(r.counts.dream_changed) === 0
          ? "None needs changing."
          : `It changes ${n(r.counts.dream_changed)}.`
      }`,
  },
];

type Shown = {
  from: string;
  to: string;
  says: string;
  calls: Step["calls"];
  refused: number;
  cost: number;
  claude: number;
};

function grouped(run: Run): Shown[] {
  return GROUPS.flatMap((g) => {
    const steps = run.steps.filter((s) => g.steps.includes(s.step));
    if (steps.length === 0) return [];
    const calls: Step["calls"] = {};
    const found: Record<string, number> = {};
    let refused = 0;
    let cost = 0;
    let claude = 0;
    for (const s of steps) {
      for (const [k, v] of Object.entries(s.calls))
        calls[k as keyof Step["calls"]] =
          n(calls[k as keyof Step["calls"]]) + n(v);
      for (const [k, v] of Object.entries(s.found)) found[k] = n(found[k]) + v;
      refused += n(s.refused.fork);
      cost += Number(s.cost ?? 0);
      claude += n(s.claude.calls);
    }
    return [
      {
        from: steps[0]!.from,
        to: steps.at(-1)!.to,
        says: g.says(found, run),
        calls,
        refused,
        cost,
        claude,
      },
    ];
  });
}

// A time of day as people read it, with A.M. or P.M.: "07:00:05" is 7:00:05 A.M.
const hm = (t: string) => {
  const [h, ...rest] = t.split(":");
  const hour = Number(h);
  return `${hour % 12 || 12}:${rest.join(":")} ${hour < 12 ? "A.M." : "P.M."}`;
};

function Uses({ s }: { s: Shown }) {
  const tags: string[] = [];
  if (s.calls.sheets) tags.push(`Sheets ×${s.calls.sheets}`);
  if (s.calls.gmail) tags.push(`Gmail ×${s.calls.gmail}`);
  if (s.calls.pinecone) tags.push(`Pinecone ×${s.calls.pinecone}`);
  if (s.calls.fork) tags.push(`${many(s.calls.fork, "fork")}`);
  if (s.claude) tags.push(`Claude $${s.cost.toFixed(2)}`);
  if (tags.length === 0) return null;
  return (
    <span className="tags">
      {tags.map((t) => (
        <span key={t} className="tag">
          {t}
        </span>
      ))}
    </span>
  );
}

/** Fleur in each part of her morning: asleep, at work, and as her note finds her. */
export type Moods = {
  asleep: ReactNode;
  working: ReactNode;
  note: ReactNode;
  noteMood: string;
};

/** Her daily run of one morning, as her trace kept it, step by step, and the note it made. */
export function Morning({ run, moods }: { run: Run; moods: Moods }) {
  const shown = grouped(run);
  const last = shown.length + 2; // asleep before, her steps, back to sleep, then the note
  const [at, setAt] = useState(0);
  const awake = at >= 1 && at <= shown.length;
  const clock =
    at === 0
      ? hm("06:59")
      : at <= shown.length
        ? hm(shown[at - 1]!.from)
        : at === last - 1
          ? hm(run.ended)
          : hm(run.note.at);
  const box = useRef<HTMLDivElement>(null);
  // the box keeps its size: what she did scrolls inside it, the newest line in view
  useEffect(() => {
    box.current?.scrollTo({ top: box.current.scrollHeight });
  }, [at]);
  const state =
    at === 0
      ? "Asleep. A Sprite that sleeps runs nothing and costs nothing."
      : at <= shown.length
        ? shown[at - 1]!.says
        : at === last - 1
          ? `Done in ${run.seconds} seconds. Back to sleep.`
          : "Its note goes to your phone.";
  const refused = shown.reduce((a, s) => a + s.refused, 0);
  const [face, mood] = awake
    ? [moods.working, "Working"]
    : at === last
      ? [moods.note, moods.noteMood]
      : [moods.asleep, "Asleep"];
  const slide = (
    <div className="slide" dir="ltr">
      <label htmlFor="morning">Step through its morning (Drag the slide)</label>
      <input
        id="morning"
        type="range"
        min={0}
        max={last}
        step={1}
        value={at}
        aria-valuetext={`${clock}. ${mood}. ${state}`}
        onChange={(e) => setAt(Number(e.target.value))}
      />
      <div className="ticks" aria-hidden="true">
        <span>Asleep</span>
        <span>{hm("07:00")}</span>
        <span>{hm(run.ended)}</span>
        <span>{hm("08:00")}</span>
      </div>
    </div>
  );
  return (
    <div className="morning">
      {slide}
      <div className={`sky ${awake || at === last ? "day" : "night"}`}>
        <div>
          <p className="clock" aria-hidden="true">
            {clock}
          </p>
          <p className="state">{state}</p>
          <div
            className="logbox"
            ref={box}
            tabIndex={0}
            role="region"
            aria-label="What it has done so far"
          >
            <ol className="log">
              {shown.slice(0, Math.min(at, shown.length)).map((s) => (
                <li key={s.from + s.says}>
                  <time>{hm(s.from)}</time>
                  <span>
                    {s.says} <Uses s={s} />
                  </span>
                </li>
              ))}
              {at >= last - 1 && (
                <li>
                  <time>{hm(run.ended)}</time>
                  <span>Back to sleep.</span>
                </li>
              )}
              {at === last && (
                <li>
                  <time>{hm(run.note.at)}</time>
                  <span>
                    Its note, from the 8:00 A.M. automation.{" "}
                    <span className="tags">
                      <span className="tag">Web push</span>
                    </span>
                  </span>
                </li>
              )}
            </ol>
          </div>
        </div>
        <div
          className={at === last ? "phone noted" : "phone"}
          role="img"
          aria-label={
            at === last
              ? `A phone with Fleur ${mood.toLowerCase()}, showing its note: ${run.note.text}`
              : `A phone with Fleur ${mood.toLowerCase()}, and no note yet`
          }
        >
          <div className="screen">
            <p className="t" aria-hidden="true">
              {clock.replace(/^(\d+:\d+):\d+/, "$1")}
            </p>
            <div className="mood" aria-hidden="true">
              {face}
              <span>{mood}</span>
            </div>
            {at === last && (
              <p className="push" aria-hidden="true">
                <b>{run.note.title}</b>
                {run.note.text}
              </p>
            )}
          </div>
        </div>
      </div>
      <p className="why">
        Its real run on the demo account,{" "}
        {run.day === "2026-12-29" ? "December 29" : run.day}, from{" "}
        {hm(run.started)} to {hm(run.ended)}, as its diary kept it:{" "}
        {run.calls.sheets ?? 0} calls to Sheets and {run.calls.gmail ?? 0} to
        Gmail through Composio, {run.calls.pinecone ?? 0} searches in Pinecone,{" "}
        {many(run.calls.fork ?? 0, "fork")}, each deleted after, and ${run.cost}{" "}
        of Claude.
        {refused > 0 &&
          ` Fly allows three Sprites, so its last fork waited for one to go: Fly turned it down ${many(refused, "time")} first.`}
      </p>
    </div>
  );
}
