import { readFile } from "node:fs/promises";
import { join } from "node:path";

export type Mood = "asleep" | "sorting" | "all-clear" | "needs-your-yes";

/**
 * Fleur's drawing, put in the page while it is built. Without `mood` it is her still picture from her own site (design
 * E); with one, it is that mood's drawing from `docs/design/fleur/`, which moves unless the computer asks for reduced
 * motion. `id` keeps each copy's ids and motions apart, so the page can hold more than one.
 */
export async function Drawing({ id, className, label = true, mood }: { id: string; className?: string; label?: boolean; mood?: Mood }) {
  const file = mood
    ? join(process.cwd(), `../docs/design/fleur/${mood}.svg`)
    : join(process.cwd(), "../backend/hindsent/services/owner_files/fleur.svg");
  let svg = (await readFile(file, "utf8")).replaceAll(`${mood ?? "all-clear"}-`, `${id}-`);
  if (mood) svg = svg.replace(/\bf([A-Z][A-Za-z]*)/g, `${id}-$1`); // each drawing's motions by its own names
  if (!label) svg = svg.replace(/ role="img" aria-labelledby="[^"]*"/, ' aria-hidden="true"').replace(/<title[^>]*>.*?<\/title>/, "");
  // eslint-disable-next-line react/no-danger -- our own files from this repo, read at build time. Never mail.
  return <div className={className} dangerouslySetInnerHTML={{ __html: svg }} />;
}
