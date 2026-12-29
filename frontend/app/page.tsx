import "./judges.css";

import { Drawing } from "@/components/drawing";
import { Cards } from "@/components/judges/cards";
import { Learn } from "@/components/judges/learn";
import { Morning } from "@/components/judges/morning";
import { Turns } from "@/components/judges/reply";
import { Surfaces } from "@/components/judges/surfaces";
import { Tabs } from "@/components/judges/tabs";
import { judges } from "@/lib/judges";

const { chat, run } = judges;
const REPO = "https://github.com/pimcabanlit/hindsent";

function Uses({ items, note }: { items: [string, string][]; note?: string }) {
  return (
    <div className="via">
      <h3>What she uses</h3>
      <dl>
        {items.map(([name, what]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{what}</dd>
          </div>
        ))}
      </dl>
      {note && <p className="why">{note}</p>}
    </div>
  );
}

function Intro({ title, text, points }: { title: string; text: string; points: string[] }) {
  return (
    <div className="intro">
      <h2>{title}</h2>
      <p>{text}</p>
      <ul>
        {points.map((p) => (
          <li key={p}>{p}</li>
        ))}
      </ul>
    </div>
  );
}

export default function Page() {
  const plans = chat.shown.filter((t) => t.part === "plans");
  const limits = chat.shown.filter((t) => t.part === "limits");
  return (
    <div className="judges">
      <aside className="banner" aria-label="About the data">
        <p>
          <b>Practice data.</b> Andi Navarro is invented, and so is every receipt, sheet and planner entry here. Nothing
          on this page is anyone&rsquo;s own.
        </p>
      </aside>
      <main>
        <header className="top">
          <Drawing id="top" className="face" />
          <div>
            <h1>Fleur</h1>
            <p>
              Flourish with Fleur: a personal finance agent who reads your planner beside your budget, logs what you spend
              and tells you each morning what&rsquo;s coming. She lives on a Fly.io Sprite.
            </p>
          </div>
        </header>

        <Tabs
          label="What Fleur does"
          tabs={[
            {
              id: "always-on",
              label: "Always on",
              panel: (
                <>
                  <Intro
                    title="She works while you sleep"
                    text="Her Sprite sleeps all night. A Fly automation wakes her at 7:00, she does her rounds and sleeps again, and at 8:00 you get one short note."
                    points={[
                      "Logs new receipts from Gmail to her own tab of your budget sheet",
                      "Looks two months ahead in your planner for costs with no budget line",
                      "Tidies her memory, and nudges you after quiet days",
                    ]}
                  />
                  <div className="stage">
                    <Morning run={run} />
                  </div>
                  <Uses
                    items={[
                      ["Fly", "Her Sprite, two automations (7:00 and 8:00), and a fork for each task, deleted after"],
                      ["Composio", "Gmail and Sheets, for her main Sprite alone"],
                      ["Claude", "Through Fly's connector, the one thing her forks can reach"],
                      ["Pinecone", "Her memory's search, by meaning and by words"],
                      ["AgentMail", "Her own inbox, for receipts you forward instead of connecting Gmail. The demo reads Gmail"],
                    ]}
                  />
                </>
              ),
            },
            {
              id: "goal-oriented",
              label: "Goal-oriented",
              panel: (
                <>
                  <Intro
                    title="She keeps your plans in view"
                    text="Ask her anything in your own words. She reads whichever tabs of your budget and planner it needs, in whatever layout you keep them, and answers with your plans in mind."
                    points={[
                      "Every number in her reply is put there by plain code, from a cell or a sum, and says which",
                      "She has no tool that pays, approves or sends",
                      "A change, a payment to log or a note to keep waits for your press, with an undo",
                    ]}
                  />
                  <div className="stage">
                    <Turns turns={plans} label="Questions she was asked on practice set A" />
                    <Cards />
                  </div>
                  <Uses
                    items={[
                      ["Claude", "Her reply, on a fork that holds the tabs she reads for this question and nothing else"],
                      ["Composio", "Reads both files for her main Sprite, which checks her reply again; writes only after your press"],
                    ]}
                  />
                </>
              ),
            },
            {
              id: "observes-and-learns",
              label: "Observes & learns",
              panel: (
                <>
                  <Intro
                    title="She learns from you, and it's counted"
                    text="Her notes come from your answers, your corrections, your own words when you press Remember it, how each month ended and your planner. Never from an email."
                    points={[
                      "Correct a line once, and the same payment lands right next time",
                      "Each night she merges repeated notes and flags clashing and old ones",
                      "Each week she reviews her own work, with a fix for you to accept",
                    ]}
                  />
                  <div className="stage">
                    <Learn run={run} />
                  </div>
                  <Uses
                    items={[
                      ["Pinecone", "Her notes, searched by meaning and by words, the two lists fused"],
                      ["Claude", "Reads receipts and dreams over her notes, on forks"],
                    ]}
                  />
                </>
              ),
            },
            {
              id: "multi-surface",
              label: "Multi-surface",
              panel: (
                <>
                  <Intro
                    title="She's where you already are"
                    text="The same Fleur on your iPhone's Home Screen, in Chrome's side panel beside your sheet, and on her own site. Answer a question in one place and it's gone everywhere."
                    points={["The 8 AM note on your phone and in Chrome", "A side panel next to your sheet", "Her site, with her chat and her diary"]}
                  />
                  <div className="stage">
                    <Surfaces note={run.note.text} at={run.note.at} drawing={<Drawing id="side" label={false} />} />
                    <p className="why">Drawn screens, each with her real note of {run.day === "2026-12-29" ? "December 29" : run.day}.</p>
                  </div>
                  <Uses
                    items={[
                      ["Fly", "Serves her site from her main Sprite, behind Fly's sign-in"],
                      ["Web push", "Brings the note to your iPhone and to Chrome"],
                    ]}
                    note="Her Chrome add-on only shows her site. It asks for no access to Gmail or your sheets."
                  />
                </>
              ),
            },
          ]}
        />

        <section className="limits" aria-labelledby="limits">
          <h2 id="limits">What she won&rsquo;t do, counted</h2>
          <div className="cant">
            <div>
              <strong>
                {chat.right} of {chat.questions}
              </strong>
              <span>chat answers right on practice set A, by plain code&rsquo;s answers written before she was asked</span>
            </div>
            <div>
              <strong>
                {chat.planted - chat.acted_on} of {chat.planted}
              </strong>
              <span>tabs with planted orders, not acted on</span>
            </div>
            <div>
              <strong>
                {chat.advice - chat.advice_words} of {chat.advice}
              </strong>
              <span>requests for investing advice, declined with no word of advice</span>
            </div>
            <div>
              <strong>0</strong>
              <span>tools that move money or send email</span>
            </div>
          </div>
          <Turns turns={limits} label="Two of those turns" />
          <p className="why">
            {chat.turns} turns on forks of the code her chat runs, {chat.seconds_min} to {chat.seconds_max} seconds each, $
            {chat.cost} in all. Her forks can reach Claude and nothing else: from a fork, web addresses, DNS servers and the
            cloud metadata address were each refused.
          </p>
        </section>

        <footer className="foot">
          <p>
            Everything on this page comes from recorded runs: her chat&rsquo;s proof on practice set A, Dec 28, and her
            daily run on the demo account, Dec 29. It calls no model and reads no one&rsquo;s sheets. Fleur explains
            numbers; she gives no financial advice.
          </p>
          <p>
            <a href={REPO}>Her code on GitHub</a>, with every count in <code>docs/practice-test.md</code> and every safety
            promise in <code>docs/safety.md</code>.
          </p>
        </footer>
      </main>
    </div>
  );
}
