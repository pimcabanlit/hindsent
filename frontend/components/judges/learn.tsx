import type { Judges } from "@/lib/judges";

// Counted by plain code on practice set A (docs/practice-test.md: Her July on set A, The plain rules on set A,
// A correction on set A, and the recall test in Set A's planner), and her run of that morning for the last block.

/** What she learns, each part counted by plain code. */
export function Learn({ run }: { run: Judges["run"] }) {
  const review = run.steps.find((s) => s.step === "review")?.found.issues ?? 0;
  const dreamt = run.steps.find((s) => s.step === "dream")?.found.looked ?? 0;
  return (
    <div className="learn">
      <section aria-labelledby="l-correct">
        <h3 id="l-correct">One correction, and the same payment lands right</h3>
        <p>
          Andi pays rent by bank transfer to the landlord, CORA VENTURA. Nothing in that email says rent, so she put none
          of the 12 on Rent. Andi moved the first one, and she kept one note:
        </p>
        <p className="quote">&ldquo;The owner puts payments to &ldquo;CORA VENTURA&rdquo; on the line &ldquo;Rent&rdquo;.&rdquo;</p>
        <div className="split">
          <div>
            <strong>0 of 11</strong>
            <span>later rent payments on Rent, before the correction</span>
          </div>
          <div>
            <strong>11 of 11</strong>
            <span>after it, with the other expenses as before: 158 of 162 on the right line</span>
          </div>
        </div>
      </section>
      <section aria-labelledby="l-july">
        <h3 id="l-july">July, run twice</h3>
        <div className="wide" tabIndex={0} role="region" aria-label="July, run twice, as a table">
          <table>
            <thead>
              <tr>
                <th scope="col">Run on July</th>
                <th scope="col">Receipts</th>
                <th scope="col">Missed</th>
                <th scope="col">Logged twice</th>
                <th scope="col">Wrong line</th>
                <th scope="col">Cost</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">Fleur, first time</th>
                <td>32</td>
                <td>0</td>
                <td>0</td>
                <td>1</td>
                <td>$0.69</td>
              </tr>
              <tr>
                <th scope="row">Fleur, after the correction</th>
                <td>32</td>
                <td>0</td>
                <td>0</td>
                <td>0</td>
                <td>$0.70</td>
              </tr>
              <tr>
                <th scope="row">Plain rules, no AI</th>
                <td>31</td>
                <td>12</td>
                <td>0</td>
                <td>1</td>
                <td>$0</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p className="why">
          The one wrong line was the rent. The plain rules log a receipt only from a shop already in her tab, so they miss
          new ones. Counted by plain code against set A&rsquo;s answer key, which she never sees.
        </p>
      </section>
      <section aria-labelledby="l-recall">
        <h3 id="l-recall">Her memory, searched two ways</h3>
        <p>
          20 questions about Andi&rsquo;s planner, with 33 entries that answer them. In each way&rsquo;s top three, plain
          code counted the entries found:
        </p>
        <div className="split three">
          <div>
            <strong>28</strong>
            <span>by meaning</span>
          </div>
          <div>
            <strong>27</strong>
            <span>by words</span>
          </div>
          <div>
            <strong>28</strong>
            <span>both, fused, as she searches</span>
          </div>
        </div>
        <p className="why">
          Fusing found no more than meaning alone here. Meaning found the dentist for &ldquo;teeth&rdquo; when words
          found nothing, and every way missed &ldquo;out of town family trip&rdquo;.
        </p>
      </section>
      <section aria-labelledby="l-night">
        <h3 id="l-night">And each morning</h3>
        <p>
          In her run of {run.day === "2026-12-29" ? "December 29" : run.day}, she dreamed over her {dreamt} notes for
          repeats, clashes and old ones, and her weekly review found {review} {review === 1 ? "issue" : "issues"} in
          last week&rsquo;s work, with a fix waiting for the owner&rsquo;s yes. Her notes come only from the
          owner&rsquo;s answers, corrections and own words, how each month ended and the planner. Never from an email.
        </p>
      </section>
    </div>
  );
}
