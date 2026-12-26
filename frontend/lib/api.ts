"use client";

import { useEffect, useState } from "react";

// The shapes that backend/hindsent/services/public.py sends.

export const CATEGORIES = ["primary", "promotions", "social", "updates", "forums"] as const;
export type Category = (typeof CATEGORIES)[number];

export type Person = { name: string; address: string };

export type MessageLine = {
  id: string;
  received_at: string;
  sender: Person;
  subject: string;
  preview: string;
  category: string;
};

export type InboxPage = { owner: string; sha256: string; total: number; messages: MessageLine[] };

export type Message = Omit<MessageLine, "preview"> & {
  to: Person[];
  text: string;
  attachments: { name: string; type: string }[];
};

export type Problem = "not-found" | "not-loaded" | "failed";

const problemFor = (status: number): Problem =>
  status === 404 ? "not-found" : status === 503 ? "not-loaded" : "failed";

type Answer<T> = { key: string; data?: T; problem?: Problem };

/** Reads one address. With `null` it reads nothing. An answer to an earlier address is never shown for a later one. */
export function useApi<T>(path: string | null) {
  const [answer, setAnswer] = useState<Answer<T>>();
  const [tries, setTries] = useState(0);
  const key = `${tries} ${path}`;

  useEffect(() => {
    if (path === null) return;
    const stop = new AbortController();
    fetch(`/api/v1${path}`, { signal: stop.signal })
      .then(async (response) =>
        setAnswer(response.ok ? { key, data: await response.json() } : { key, problem: problemFor(response.status) }),
      )
      .catch(() => stop.signal.aborted || setAnswer({ key, problem: "failed" }));
    return () => stop.abort();
  }, [path, key]);

  const current = answer?.key === key ? answer : undefined;
  return { data: current?.data, problem: current?.problem, retry: () => setTries(tries + 1) };
}
