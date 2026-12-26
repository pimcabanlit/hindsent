"use client";

import { Pause, Play } from "lucide-react";
import { type ReactNode, useSyncExternalStore } from "react";

import { Button } from "@/components/ui/button";

const KEY = "fleur-still";
const EVENT = "fleur-still-changed";

function subscribe(changed: () => void) {
  window.addEventListener(EVENT, changed);
  window.addEventListener("storage", changed);
  return () => {
    window.removeEventListener(EVENT, changed);
    window.removeEventListener("storage", changed);
  };
}

// Some browsers refuse storage. Then the choice lasts until the page closes.
let choice = false;
let refused = false;
function read() {
  if (refused) return choice;
  try {
    choice = localStorage.getItem(KEY) === "yes";
  } catch {}
  return choice;
}
function save(still: boolean) {
  choice = still;
  try {
    localStorage.setItem(KEY, still ? "yes" : "no");
    refused = false;
  } catch {
    refused = true;
  }
  window.dispatchEvent(new Event(EVENT));
}

/** Holds Fleur and the "Keep Fleur still" button. */
export function Still({ children }: { children: ReactNode }) {
  const still = useSyncExternalStore(subscribe, read, () => false);
  return (
    <div data-still={still} className="flex flex-col items-center">
      {children}
      <Button variant="ghost" aria-pressed={still} onClick={() => save(!still)} className="px-3 text-sm motion-reduce:hidden">
        {still ? <Play aria-hidden /> : <Pause aria-hidden />}
        <span className="max-sm:sr-only">Keep Fleur still</span>
      </Button>
    </div>
  );
}
