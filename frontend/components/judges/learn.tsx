// Counted by plain code on practice set A (docs/practice-test.md: A correction on set A, Her July on set A, The plain
// rules on set A, and the recall test in Set A's planner). Andi, the landlord and every payment are invented.

const STEPS: [string, string][] = [
  [
    "She logs it",
    "Andi pays rent by bank transfer to the landlord, CORA VENTURA. Nothing in the email says rent, so she logs it with no line.",
  ],
  [
    "Andi corrects it once",
    "Andi moves it to Rent. She keeps one note of it: the owner puts payments to “CORA VENTURA” on the line “Rent”.",
  ],
  ["The next ones land right", "Every later rent payment goes on Rent, with no one asking."],
];

/** What she learns, told by one correction, with three of plain code's counts beside it. */
export function Learn() {
  return (
    <div className="learn">
      <ol className="story">
        {STEPS.map(([title, text], i) => (
          <li key={title}>
            <span className="n" aria-hidden="true">
              {i + 1}
            </span>
            <h3>{title}</h3>
            <p>{text}</p>
          </li>
        ))}
      </ol>
      <div className="split">
        <div>
          <strong>0 of 11</strong>
          <span>later rent payments on Rent, before the correction</span>
        </div>
        <div>
          <strong>11 of 11</strong>
          <span>after it</span>
        </div>
      </div>
      <ul className="counts">
        <li>
          <b>158 of 162</b> other expenses kept the line they had, with none changed by the note
        </li>
        <li>
          <b>0 of 32</b> July receipts missed. Plain rules with no AI missed 12 of 31
        </li>
        <li>
          <b>28 of 33</b> planner entries found by her memory&rsquo;s search in Pinecone
        </li>
      </ul>
      <p className="why">Counted by plain code on practice set A, against an answer key she never sees.</p>
    </div>
  );
}
