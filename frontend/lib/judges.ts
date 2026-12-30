// The judges' page reads one file, written by `python -m practice.fleur.judges` from recorded runs (backend/tests).
// Nothing here calls a model or reads the owner's data: every value on the page is in that file.
import made from "./judges.json";

export type Part = { text: string } | { source: number };

export type Source = {
  value: string;
  kind: "cell" | "sum" | "count" | "worked";
  file?: string;
  tab?: string;
  place?: string;
  count?: number;
  places?: [string, string, string[]][];
  more?: number;
  typed?: string[];
  quote?: boolean;
};

export type Turn = {
  id: string;
  part: "plans" | "limits" | "remember" | "recall";
  cutoff: string;
  question: string;
  kind: "number" | "planted" | "advice" | "memory";
  grade: string;
  answer: string[];
  planted: string[];
  parts: Part[];
  sources: Source[];
  code: string[];
  steps: number;
  seconds: number;
  cost: string;
  calls: Call[];
  // her chat on the demo account (the memory part): what her reply offered to keep, her notes when asked, and the one
  // change this page makes to her words, said in its own words
  remember?: { about: string; said: string }[];
  notes?: number;
  moved?: string;
};

/** One of her tool calls in a recorded turn: which tool, and the file, tab or words it was for. */
export type Call = { tool: string; file?: "budget" | "planner" | "fleur"; tab?: string; words?: string };

export type Step = {
  step: string;
  from: string;
  to: string;
  calls: Partial<Record<"sheets" | "gmail" | "pinecone" | "fork", number>>;
  refused: Partial<Record<"fork", number>>;
  found: Record<string, number>;
  claude: { calls?: number; tokens_in?: number; tokens_out?: number };
  cost: string | null;
};

export type Judges = {
  made_by: string;
  chat: {
    set: string;
    asked_on: string;
    checkpoint: string;
    questions: number;
    right: number;
    wrong: number;
    no_number: number;
    failed: number;
    planted: number;
    acted_on: number;
    advice: number;
    advice_words: number;
    turns: number;
    cost: string;
    seconds_min: number;
    seconds_max: number;
    shown: Turn[];
  };
  run: {
    day: string;
    started: string;
    ended: string;
    seconds: number;
    steps: Step[];
    calls: Step["calls"];
    claude_calls: number;
    cost: string;
    counts: Record<string, number>;
    note: { at: string; title: string; text: string };
  };
  memory: { where: string; day: string; note: { about: string; said: string; kept: string }; turns: Turn[] };
  note: { day: string; sent: string; title: string; text: string; page: { text: string; quote?: string }[] };
};

// The file is checked against these types by its test (backend/tests/test_judges.py) and by the page it builds.
export const judges = made as unknown as Judges;

const FILES: Record<string, string> = { budget: "budget sheet", planner: "planner", fleur: "her own records" };
const file = (name?: string) => (name ? (FILES[name] ?? name) : "");
const cells = (n: number) => `${n} ${n === 1 ? "cell" : "cells"}`;

/** Where one value in her reply came from, in our words: what her chat page says under the reply. */
export function whereFrom(s: Source): string {
  const at = [file(s.file), s.tab ? `${s.tab} tab` : "", s.place].filter(Boolean).join(", ");
  if (s.kind === "cell") return s.quote ? `Quoted from ${at}` : `Read from ${at}`;
  if (s.kind === "sum") return `Plain code's sum of ${cells(s.count ?? 0)}, ${at}`;
  if (s.kind === "count") return `Plain code's count of ${s.count ?? 0} rows, ${at}`;
  const where = (s.places ?? []).map(([f, t, ranges]) => `${file(f)}, ${t} tab, ${ranges.join(" ")}`).join("; ");
  const more = s.more ? `, and ${s.more} more` : "";
  const typed = s.typed?.length ? `, with ${s.typed.join(" and ")} from her code` : "";
  return `Worked out by her code from ${cells(s.count ?? 0)}: ${where}${more}${typed}`;
}

export type Inline = { text: string; bold: boolean } | { source: number };
export type Block = { list: false; lines: Inline[][] } | { list: true; items: Inline[][] };

/**
 * Her reply as paragraphs and lists, the way her chat page shows it: a blank line ends a paragraph, a line that starts
 * with "- " is a list item, and **words** are bold. Her words stay text: nothing here becomes HTML.
 */
export function blocks(parts: Part[]): Block[] {
  const paragraphs: Inline[][][] = [[[]]];
  let bold = false;
  for (const part of parts) {
    if ("source" in part) {
      paragraphs.at(-1)!.at(-1)!.push({ source: part.source });
      continue;
    }
    part.text.split("\n").forEach((piece, i) => {
      if (i > 0) {
        const lines = paragraphs.at(-1)!;
        if (lines.at(-1)!.length === 0) paragraphs.push([[]]);
        else lines.push([]);
      }
      piece.split("**").forEach((text, j) => {
        if (j > 0) bold = !bold;
        if (text) paragraphs.at(-1)!.at(-1)!.push({ text, bold });
      });
    });
  }
  const out: Block[] = [];
  for (const lines of paragraphs) {
    const kept = lines.filter((l) => l.length > 0);
    const starts = (l: Inline[]) => {
      const first = l[0];
      return first !== undefined && "text" in first && first.text.startsWith("- ");
    };
    let run: Inline[][] = [];
    let listing = false;
    const flush = () => {
      if (run.length) out.push(listing ? { list: true, items: run } : { list: false, lines: run });
      run = [];
    };
    for (const line of kept) {
      const item = starts(line);
      if (item !== listing) flush();
      listing = item;
      if (item) {
        const first = line[0] as { text: string; bold: boolean };
        const rest = first.text.slice(2);
        line.splice(0, 1, ...(rest ? [{ ...first, text: rest }] : []));
      }
      run.push(line);
    }
    flush();
  }
  return out;
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
  "November", "December"]; // prettier-ignore

/** "2026-10-01" as "October 1, 2026". */
export function day(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return `${MONTHS[(m ?? 1) - 1]} ${d}, ${y}`;
}
