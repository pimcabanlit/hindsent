import { readFile } from "node:fs/promises";
import { join } from "node:path";

type Mood = "all-clear" | "asleep" | "sorting" | "got-one-wrong" | "needs-your-yes";

/** Fleur's drawing, put in the page while it is built. It must be inline for reduced motion to work (docs/build-plan.md). */
export async function Fleur({ mood, className }: { mood: Mood; className?: string }) {
  const svg = await readFile(join(process.cwd(), "../docs/design/fleur", `${mood}.svg`), "utf8");
  // eslint-disable-next-line react/no-danger -- our own file from this repo, read at build time. Never mail.
  return <div className={className} dangerouslySetInnerHTML={{ __html: svg }} />;
}
