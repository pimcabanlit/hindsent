import { readFile } from "node:fs/promises";
import { join } from "node:path";

/**
 * Fleur's drawing from her own site (design E), put in the page while it is built. `id` keeps each copy's ids apart,
 * so the page can hold more than one.
 */
export async function Drawing({ id, className, label = true }: { id: string; className?: string; label?: boolean }) {
  const file = join(process.cwd(), "../backend/hindsent/services/owner_files/fleur.svg");
  let svg = (await readFile(file, "utf8")).replaceAll("all-clear-", `${id}-`);
  if (!label) svg = svg.replace(/ role="img" aria-labelledby="[^"]*"/, ' aria-hidden="true"').replace(/<title[^>]*>.*?<\/title>/, "");
  // eslint-disable-next-line react/no-danger -- our own file from this repo, read at build time. Never mail.
  return <div className={className} dangerouslySetInnerHTML={{ __html: svg }} />;
}
