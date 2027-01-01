"use client";

import {
  type KeyboardEvent,
  type ReactNode,
  useEffect,
  useRef,
  useState,
} from "react";

export type Tab = { id: string; label: string; panel: ReactNode };

/** The page's four tabs. The open one is in the address, so a link can open it. `after` sits at the end of their row,
 * outside the tab list, so a link there is never read as a tab. */
export function Tabs({
  tabs,
  label,
  after,
}: {
  tabs: Tab[];
  label: string;
  after?: ReactNode;
}) {
  const [open, setOpen] = useState(tabs[0]!.id);
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);

  useEffect(() => {
    const fromHash = () => {
      const id = window.location.hash.slice(1);
      if (tabs.some((t) => t.id === id)) setOpen(id);
    };
    fromHash();
    window.addEventListener("hashchange", fromHash);
    return () => window.removeEventListener("hashchange", fromHash);
  }, [tabs]);

  const pick = (i: number, focus: boolean) => {
    const t = tabs[i]!;
    setOpen(t.id);
    window.history.replaceState(null, "", `#${t.id}`);
    if (focus) buttons.current[i]?.focus();
  };

  const keys = (e: KeyboardEvent, i: number) => {
    const rtl = getComputedStyle(e.currentTarget).direction === "rtl";
    const step = { ArrowRight: rtl ? -1 : 1, ArrowLeft: rtl ? 1 : -1 }[e.key];
    const to =
      step !== undefined
        ? (i + step + tabs.length) % tabs.length
        : e.key === "Home"
          ? 0
          : e.key === "End"
            ? tabs.length - 1
            : null;
    if (to === null) return;
    e.preventDefault();
    pick(to, true);
  };

  return (
    <>
      <div className="tab-row">
        <div className="tabs" role="tablist" aria-label={label}>
          {tabs.map((t, i) => (
            <button
              key={t.id}
              ref={(b) => {
                buttons.current[i] = b;
              }}
              type="button"
              role="tab"
              id={`tab-${t.id}`}
              aria-controls={`panel-${t.id}`}
              aria-selected={t.id === open}
              tabIndex={t.id === open ? 0 : -1}
              onClick={() => pick(i, false)}
              onKeyDown={(e) => keys(e, i)}
            >
              {t.label}
            </button>
          ))}
        </div>
        {after}
      </div>
      {tabs.map((t) => (
        <section
          key={t.id}
          className="panel"
          id={`panel-${t.id}`}
          role="tabpanel"
          aria-labelledby={`tab-${t.id}`}
          hidden={t.id !== open}
        >
          {t.panel}
        </section>
      ))}
    </>
  );
}
