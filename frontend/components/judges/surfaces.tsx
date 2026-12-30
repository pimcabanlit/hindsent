"use client";

import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";

import icon from "./icon-192.png";

// Her three surfaces, drawn as they look (Pim, Dec 29), each with the note her daily run kept on December 29, in her
// own words as that surface shows it: her site's page, the iPhone web app's page under its push, and her side panel in
// Chrome beside a sheet under Chrome's notification. One site serves all three, so they show the same note.

export type Note = { day: string; sent: string; title: string; text: string; page: { text: string; quote?: string }[] };
type Where = "site" | "iphone" | "chrome";

const WHERE: { id: Where; label: string }[] = [
  { id: "iphone", label: "iPhone" },
  { id: "chrome", label: "Chrome" },
  { id: "site", label: "Fleur’s site" },
];

const SAYS: Record<Where, string> = {
  iphone: "From Fleur’s site on the Home Screen: the note comes as a notification at 8:00 A.M., and opens in its chat.",
  chrome: "Fleur's Chrome add-on opens its side panel beside your sheet, and the note comes as Chrome's own notification.",
  site: "Fleur's own site, on a laptop: the note opens its chat, with each of its daily runs beside it.",
};

function Lines({ note, face }: { note: Note; face: ReactNode }) {
  return (
    <div className="nt">
      <span className="nt-face" aria-hidden="true">
        {face}
      </span>
      <p className="nt-when">Today, 8:00 AM</p>
      {note.page.map((s, i) =>
        s.quote ? (
          <p key={i}>
            <b>{s.quote}</b>
            <br />
            {s.text}
          </p>
        ) : (
          <p key={i}>{s.text}</p>
        ),
      )}
    </div>
  );
}

/** A notification that drops in as the surface opens, as the note's push does at 8:00. */
function Push({ note, where, shown }: { note: Note; where: Where; shown: boolean }) {
  return (
    <div className={`toast toast-${where}${shown ? " in" : ""}`} aria-hidden={!shown}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img className="push-icon" src={icon.src} alt="" width={32} height={32} />
      {where === "chrome" ? <span className="push-app">Google Chrome</span> : <b>{note.title}</b>}
      <span className="push-now">now</span>
      {where === "chrome" && <b>{note.title}</b>}
      <span className="push-text">{note.text}</span>
    </div>
  );
}

const ICON = {
  chat: "M4 5h16v11H8l-4 4z",
  cal: "M4 6h16v14H4zM4 10h16M8 3v5M16 3v5",
  ask: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6M12 17h.01",
  clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2",
  grid: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM17 14v6M14 17h6",
};

function Icon({ d }: { d: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d={d} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function Iphone({ note, face, push }: { note: Note; face: ReactNode; push: boolean }) {
  return (
    <div className="iph" role="img" aria-label="Fleur's note on an iPhone, drawn">
      <div className="iph-screen">
        <div className="iph-status" aria-hidden="true">
          <span>{note.sent.replace(/^0/, "")}</span>
          <span className="iph-bat" />
        </div>
        <Push note={note} where="iphone" shown={push} />
        <div className="iph-top">
          <b className="wordmark">Fleur</b>
          <span className="ghost-pill">
            <Icon d={ICON.grid} /> My records
          </span>
        </div>
        <div className="iph-tabs" aria-hidden="true">
          <span className="on">Ask me</span>
          <span>What&rsquo;s coming</span>
          <span>My questions</span>
        </div>
        <div className="iph-body">
          <Lines note={note} face={face} />
        </div>
        <div className="iph-input" aria-hidden="true">
          <span>Message Fleur</span>
          <i />
        </div>
      </div>
    </div>
  );
}

const SHEET: [string, string, string][] = [
  ["Line", "Planned", "Spent"],
  ...Array.from({ length: 11 }, () => ["", "", ""] as [string, string, string]),
];

function Chrome({ note, face, push }: { note: Note; face: ReactNode; push: boolean }) {
  return (
    <div className="win" role="img" aria-label="Fleur's side panel in Chrome beside a budget sheet, drawn">
      <div className="win-bar" aria-hidden="true">
        <i />
        <i />
        <i />
        <span className="win-tab">Budget</span>
      </div>
      <div className="win-body">
        <div className="sh" aria-hidden="true">
          <div className="sh-cols">
            <span />
            <span>A</span>
            <span>B</span>
            <span>C</span>
          </div>
          {SHEET.map((row, r) => (
            <div key={r} className="sh-row">
              <span>{r + 1}</span>
              {row.map((c, i) => (
                <span key={i} className={r === 0 ? "h" : "c"}>
                  {r === 0 ? c : <i style={{ inlineSize: `${30 + ((r * 7 + i * 13) % 50)}%` }} />}
                </span>
              ))}
            </div>
          ))}
        </div>
        <div className="pn">
          <div className="pn-head">
            <span className="pn-face" aria-hidden="true">
              {face}
            </span>
            <div>
              <b className="wordmark">Fleur</b>
              <span>This morning&rsquo;s note for Dec 29</span>
            </div>
          </div>
          <div className="pn-note">
            {note.page.map((s, i) =>
              s.quote ? (
                <p key={i}>
                  <b>{s.quote}</b> {s.text}
                </p>
              ) : (
                <p key={i}>{s.text}</p>
              ),
            )}
          </div>
          <div className="pn-pages" aria-hidden="true">
            <b>My pages</b>
            <span>Ask me</span>
            <span>Your budget</span>
            <span>What&rsquo;s coming</span>
          </div>
        </div>
      </div>
      <Push note={note} where="chrome" shown={push} />
    </div>
  );
}

function Site({ note, face, ran }: { note: Note; face: ReactNode; ran: string }) {
  return (
    <div className="win" role="img" aria-label="Fleur's own site on a laptop, drawn">
      <div className="win-bar" aria-hidden="true">
        <i />
        <i />
        <i />
        <span className="win-tab">Fleur</span>
      </div>
      <div className="st">
        <div className="st-side" aria-hidden="true">
          <b className="wordmark">Fleur</b>
          <span className="on">
            <Icon d={ICON.chat} /> Ask me
          </span>
          <span>
            <Icon d={ICON.cal} /> What&rsquo;s coming
          </span>
          <span>
            <Icon d={ICON.ask} /> My questions
          </span>
          <small>Sessions</small>
          <span className="run">
            <Icon d={ICON.clock} />
            <span>
              My daily run
              <em>Today, {ran} · done</em>
            </span>
          </span>
          <span className="rec">
            <Icon d={ICON.grid} /> My records
          </span>
        </div>
        <div className="st-main">
          <Lines note={note} face={face} />
          <div className="iph-input" aria-hidden="true">
            <span>Message Fleur</span>
            <i />
          </div>
        </div>
      </div>
    </div>
  );
}

/** A surface drawn at its real size (w by h), scaled to fit the room it has, as a screenshot would be. */
function Fit({ w, h, children }: { w: number; h: number; children: ReactNode }) {
  const room = useRef<HTMLDivElement>(null);
  const [k, setK] = useState(0);
  useLayoutEffect(() => {
    const el = room.current;
    if (!el) return;
    const fit = () => {
      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) setK(Math.min(r.width / w, r.height / h, 1.15));
    };
    fit();
    const watch = new ResizeObserver(fit);
    watch.observe(el);
    return () => watch.disconnect();
  }, [w, h]);
  return (
    <div className="fit" ref={room}>
      <div className="fit-box" style={{ inlineSize: w * k, blockSize: h * k, visibility: k ? "visible" : "hidden" }}>
        <div className="fit-real" style={{ inlineSize: w, blockSize: h, transform: `scale(${k})` }}>
          {children}
        </div>
      </div>
    </div>
  );
}

/** The iPhone's lock screen at 8:00, with her note's notification on it. */
function Lock({ note, push }: { note: Note; push: boolean }) {
  return (
    <div className="iph lockphone" role="img" aria-label="Fleur's note as a notification on an iPhone's lock screen, drawn">
      <div className="iph-screen lock-screen">
        <p className="lock-day" aria-hidden="true">
          Tuesday, December 29
        </p>
        <p className="lock-time" aria-hidden="true">
          {note.sent.replace(/^0/, "")}
        </p>
        <div className={`lock-note${push ? " in" : ""}`}>
          {/* her app icon, as her notifications show it (sw.js, background.js) */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img className="lock-icon" src={icon.src} alt="" width={36} height={36} />
          <div>
            <span className="lock-head">
              <b>{note.title}</b>
              <span>now</span>
            </span>
            <span>{note.text}</span>
          </div>
        </div>
      </div>
    </div>
  );
}

function still(): boolean {
  return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Her surfaces in one box as tall as another tab's, one at a time, each opened by its notification. */
export function Surfaces({
  note,
  ran,
  faces,
  like,
}: {
  note: Note;
  ran: string;
  faces: Record<Where, ReactNode>;
  like: string;
}) {
  const [where, setWhere] = useState<Where>("iphone");
  const [push, setPush] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const [tall, setTall] = useState<number | null>(null);
  const [narrow, setNarrow] = useState(false);

  // as tall as Always on's box from 600px wide (Pim, Dec 29), measured as her chat's box is
  useLayoutEffect(() => {
    const me = box.current;
    if (!me) return;
    const measure = () => {
      setNarrow(me.getBoundingClientRect().width < 520);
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

  // each surface opens with the note's notification, which then steps aside; with reduced motion, none moves
  useEffect(() => {
    if (still() || where === "site") return;
    const show = setTimeout(() => setPush(true), 350);
    const hide = setTimeout(() => setPush(false), 4200);
    return () => {
      clearTimeout(show);
      clearTimeout(hide);
    };
  }, [where]);

  return (
    <div className="stage surf" ref={box} style={tall ? { blockSize: tall } : undefined}>
      <div className="surf-pick" role="group" aria-label="Where you see Fleur">
        {WHERE.map((w) => (
          <button
            key={w.id}
            type="button"
            aria-pressed={w.id === where}
            onClick={() => {
              setPush(false);
              setWhere(w.id);
            }}
          >
            {w.label}
          </button>
        ))}
      </div>
      <div className={`surf-scene ${where}`}>
        {where === "iphone" &&
          (narrow ? (
            <Fit w={260} h={500}>
              <Iphone note={note} face={faces.iphone} push={push} />
            </Fit>
          ) : (
            <Fit w={556} h={500}>
              <div className="phones">
                <Lock note={note} push={push} />
                <Iphone note={note} face={faces.iphone} push={false} />
              </div>
            </Fit>
          ))}
        {where === "chrome" && (
          <Fit w={narrow ? 420 : 720} h={narrow ? 560 : 440}>
            <Chrome note={note} face={faces.chrome} push={push} />
          </Fit>
        )}
        {where === "site" && (
          <Fit w={narrow ? 380 : 720} h={narrow ? 560 : 440}>
            <Site note={note} face={faces.site} ran={ran} />
          </Fit>
        )}
      </div>
      <p className="why surf-says" aria-live="polite">
        {SAYS[where]} Drawn, with its real note of December 29.
      </p>
    </div>
  );
}
