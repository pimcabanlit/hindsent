// Practice mailbox A belongs to an invented person in Manila, so its times are Manila times for every visitor.
const zone = { timeZone: "Asia/Manila" } as const;
const day = new Intl.DateTimeFormat("en-US", { ...zone, month: "short", day: "numeric" });
const dayAndYear = new Intl.DateTimeFormat("en-US", { ...zone, month: "short", day: "numeric", year: "numeric" });
const full = new Intl.DateTimeFormat("en-US", { ...zone, dateStyle: "full", timeStyle: "short" });
const year = new Intl.DateTimeFormat("en-US", { ...zone, year: "numeric" });

export function shortDate(iso: string, now = new Date()) {
  const date = new Date(iso);
  return (year.format(date) === year.format(now) ? day : dayAndYear).format(date);
}

export const fullDate = (iso: string) => `${full.format(new Date(iso))}, Manila time`;
