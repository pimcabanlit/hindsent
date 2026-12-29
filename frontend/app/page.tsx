import "./judges.css";

import { Drawing } from "@/components/drawing";
import { Chat } from "@/components/judges/chat";
import { Morning } from "@/components/judges/morning";
import { Turns } from "@/components/judges/reply";
import { Surfaces } from "@/components/judges/surfaces";
import { Tabs } from "@/components/judges/tabs";
import { judges } from "@/lib/judges";
import logos from "@/lib/logos.json";

const { chat, run, memory, note } = judges;
const REPO = "https://github.com/pimcabanlit/hindsent";

type Logo = { box: string; fill: string; d: string[]; evenodd?: boolean };

/** A service's mark, beside its name, so a judge who doesn't know the mark still reads the name. */
function Name({ name }: { name: string }) {
  const logo = (logos as Record<string, Logo>)[name];
  return (
    <>
      {logo && (
        <svg viewBox={logo.box} aria-hidden="true" focusable="false" fill={logo.fill}>
          {logo.d.map((d) => (
            <path key={d.slice(0, 24)} d={d} fillRule={logo.evenodd ? "evenodd" : undefined} />
          ))}
        </svg>
      )}
      {name}
    </>
  );
}

function Uses({ items, note }: { items: [string, string][]; note?: string }) {
  return (
    <div className="via">
      <h3>What she uses</h3>
      <dl>
        {items.map(([name, what]) => (
          <div key={name}>
            <dt>
              <Name name={name} />
            </dt>
            <dd>{what}</dd>
          </div>
        ))}
      </dl>
      {note && <p className="why">{note}</p>}
    </div>
  );
}

function Intro({ title, text, points = [] }: { title: string; text: string[]; points?: string[] }) {
  return (
    <div className="intro">
      <h2>{title}</h2>
      {text.map((t) => (
        <p key={t}>{t}</p>
      ))}
      {points.length > 0 && (
        <ul>
          {points.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default function Page() {
  // the phone question first: it shows her reading both files and weighing a plan against it
  const plans = chat.shown
    .filter((t) => t.part === "plans")
    .sort((a, b) => Number(/afford/i.test(b.question)) - Number(/afford/i.test(a.question)));
  const limits = chat.shown.filter((t) => t.part === "limits");
  const asks = /waiting for you/.test(run.note.text); // her note's mood: a question waiting, or all clear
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
            <h1>Flourish with Fleur</h1>
            <p>Fleur is your companion to stay on top of your finances and life decisions.</p>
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
                    title="Working while you sleep"
                    text={[
                      "Fleur works quietly in the background, checking your finances, planning ahead and keeping you on track. She checks in every morning with a short update, so you don't have to.",
                    ]}
                  />
                  <div className="stage">
                    <Morning
                      run={run}
                      moods={{
                        asleep: <Drawing id="m-asleep" mood="asleep" label={false} />,
                        working: <Drawing id="m-working" mood="sorting" label={false} />,
                        note: <Drawing id="m-note" mood={asks ? "needs-your-yes" : "all-clear"} label={false} />,
                        noteMood: asks ? "Needs your yes" : "All clear",
                      }}
                    />
                  </div>
                  <Uses
                    items={[
                      ["Fly", "Her Sprite, two automations (7:00 A.M. and 8:00 A.M.), and a fork for each task, deleted after"],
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
                    title="Keeps your plans in view"
                    text={[
                      "Ask anything. She understands your budget and planner, gives grounded answers, and helps you stay ahead without taking action without your approval.",
                      "Every number is traceable to your sheets. Every change waits for your confirmation, with an undo.",
                    ]}
                  />
                  <Chat
                    turns={plans}
                    big={<Drawing id="chat-big" label={false} />}
                    like="#panel-always-on .stage"
                    hello="Ask me about Andi’s budget and plans."
                    about="Each question below was asked on practice data. Pick one and watch her answer it."
                  />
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
                    title="Learns what matters to you"
                    text={["She learns from your corrections, notes and habits, getting better with time."]}
                  />
                  <Chat
                    turns={memory.turns}
                    big={<Drawing id="memory-big" label={false} />}
                    like="#panel-always-on .stage"
                    hello="Tell me something to remember."
                    about="Two turns of her chat on the demo account, with invented sheets. Ask the first, press Remember it, then ask the next."
                    inOrder
                  />
                  <Uses
                    items={[
                      ["Pinecone", "Her notes, searched by meaning and by words, before each reply"],
                      ["Claude", "Her reply, on a fork. She can offer to keep a note, never keep one herself"],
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
                    title="She's wherever you are"
                    text={["One Fleur, available across your devices and workflows. Your conversations and updates stay in sync."]}
                    points={["Morning updates on your phone and Chrome", "A side panel beside your sheets", "Her own space for chat and diary"]}
                  />
                  <Surfaces
                    note={note}
                    ran={`${Number(run.ended.slice(0, 2)) % 12 || 12}:${run.ended.slice(3, 5)} ${Number(run.ended.slice(0, 2)) < 12 ? "AM" : "PM"}`}
                    faces={{
                      iphone: <Drawing id="s-iphone" label={false} />,
                      chrome: <Drawing id="s-chrome" label={false} />,
                      site: <Drawing id="s-site" label={false} />,
                    }}
                    like="#panel-always-on .stage"
                  />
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
