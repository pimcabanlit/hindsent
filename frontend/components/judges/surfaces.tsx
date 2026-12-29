import type { ReactNode } from "react";

/** Her three surfaces, drawn, each showing that morning's note. Her own pages sit behind Fly's sign-in. */
export function Surfaces({ note, at, drawing }: { note: string; at: string; drawing: ReactNode }) {
  return (
    <div className="devs">
      <figure className="dev">
        <figcaption className="bar">Chrome, with her side panel beside a budget sheet</figcaption>
        <div className="browser">
          <div className="sheet" aria-hidden="true">
            {Array.from({ length: 18 }, (_, i) => (
              <span key={i} className={i < 3 ? "h" : ""} />
            ))}
          </div>
          <div className="side">
            <div className="mark">{drawing}</div>
            <p className="mini">{note}</p>
          </div>
        </div>
      </figure>
      <figure className="dev">
        <figcaption className="bar">iPhone, from her site on the Home Screen</figcaption>
        <div className="lock">
          <p className="t" aria-hidden="true">
            {at.replace(/^0/, "")}
          </p>
          <p className="push">
            <b>Fleur</b>
            {note}
          </p>
        </div>
      </figure>
      <figure className="dev site">
        <figcaption className="bar">Her own site, behind Fly&rsquo;s sign-in</figcaption>
        <div className="sitebody">
          <ul className="col" aria-label="Her site's pages">
            <li aria-current="page">Ask me</li>
            <li>Your budget</li>
            <li>What&rsquo;s coming</li>
            <li>My questions</li>
            <li>My diary</li>
            <li>What I remember</li>
            <li>Changes to your sheet</li>
            <li>My limits</li>
          </ul>
          <div className="sitemain">
            <p>
              <b>Her chat,</b> with a card under her reply for each change, payment or note that waits for your press.
            </p>
            <p>
              <b>Her diary,</b> every step, call and refusal of each run, in counts, and the proof page of what was
              approved and what was refused, each with why.
            </p>
          </div>
        </div>
      </figure>
    </div>
  );
}
