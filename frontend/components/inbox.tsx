"use client";

import { ArrowLeft, ChevronLeft, ChevronRight, Paperclip } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Fragment, type ReactNode, useEffect, useRef } from "react";

import { Button, buttonVariants } from "@/components/ui/button";
import { CATEGORIES, type Category, type InboxPage, type Message, type MessageLine, type Problem, useApi } from "@/lib/api";
import { fullDate, shortDate } from "@/lib/dates";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 50;
const LABELS: Record<Category, string> = {
  primary: "Primary",
  promotions: "Promotions",
  social: "Social",
  updates: "Updates",
  forums: "Forums",
};

type View = { category?: Category; page: number; message?: string };

// What is open lives in the address, so Back works and a link can be shared. The address is typed by anyone, so check it.
function readView(params: URLSearchParams): View {
  const page = Number(params.get("page"));
  return {
    category: CATEGORIES.find((c) => c === params.get("category")),
    page: Number.isInteger(page) && page >= 1 && page <= 1000 ? page : 1,
    message: params.get("message")?.match(/^[\w-]{1,64}$/)?.[0],
  };
}

function address({ category, page, message }: View) {
  const params = new URLSearchParams();
  if (category) params.set("category", category);
  if (page > 1) params.set("page", String(page));
  if (message) params.set("message", message);
  return `/?${params}`;
}

export function Inbox() {
  const view = readView(new URLSearchParams(useSearchParams()));
  const { category, page, message } = view;
  const query = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String((page - 1) * PAGE_SIZE) });
  if (category) query.set("category", category);
  const inbox = useApi<InboxPage>(`/practice/messages?${query}`);

  // On a phone the message takes the list's place. Start it at the top, and return to the same row afterwards,
  // unless the reader has already moved on to something else.
  const list = useRef<HTMLElement>(null);
  const opened = useRef<string>(undefined);
  useEffect(() => {
    if (message) window.scrollTo(0, 0);
    else if (opened.current && document.activeElement === document.body) {
      (document.getElementById(opened.current) ?? list.current)?.focus();
    }
    opened.current = message;
  }, [message]);

  // "Older" and "Newer" go away with their page, so start the next one at its top and keep the keyboard there.
  const turned = useRef(false);
  useEffect(() => {
    if (!turned.current || !list.current) return;
    turned.current = false;
    if (list.current.getBoundingClientRect().top < 0) list.current.scrollIntoView();
    list.current.focus({ preventScroll: true });
  }, [category, page]);

  return (
    <div className="grid min-h-0 flex-1 overflow-hidden rounded-2xl border-4 border-primary bg-card max-lg:grid-cols-[minmax(0,1fr)] max-lg:grid-rows-[auto_1fr] lg:grid-cols-[11rem_minmax(0,1fr)_minmax(0,1.1fr)]">
      <nav aria-label="Kinds of mail" className={cn("p-3 lg:border-r", message && "max-lg:hidden")}>
        <ul className="flex flex-wrap gap-1 lg:flex-col">
          {[undefined, ...CATEGORIES].map((c) => (
            <li key={c ?? "all"}>
              <Link
                href={address({ category: c, page: 1 })}
                prefetch={false}
                aria-current={c === category ? "page" : undefined}
                className="flex min-h-11 items-center rounded-full px-4 transition-colors hover:bg-accent aria-[current]:bg-accent aria-[current]:font-bold"
              >
                {c ? LABELS[c] : "All mail"}
              </Link>
            </li>
          ))}
        </ul>
      </nav>

      <section
        ref={list}
        tabIndex={-1}
        aria-label={category ? LABELS[category] : "All mail"}
        className={cn(
          "flex min-h-0 flex-col outline-none [overflow-anchor:none] max-lg:border-t lg:border-r",
          message && "max-lg:hidden",
        )}
      >
        <List
          key={address({ category, page })}
          view={view}
          data={inbox.data}
          problem={inbox.problem}
          retry={() => {
            list.current?.focus({ preventScroll: true });
            inbox.retry();
          }}
          onTurn={() => (turned.current = true)}
        />
      </section>

      <section aria-label="Open message" className={cn("min-h-0 lg:overflow-y-auto", !message && "max-lg:hidden")}>
        {message ? (
          <Reader key={message} id={message} back={address({ category, page })} />
        ) : (
          <Note>Choose a message to read it here.</Note>
        )}
      </section>
    </div>
  );
}

type ListProps = { view: View; data?: InboxPage; problem?: Problem; retry: () => void; onTurn: () => void };

function List({ view, data, problem, retry, onTurn }: ListProps) {
  if (problem) return <Trouble problem={problem} retry={retry} what="The inbox" />;
  if (!data) return <Loading rows={9} what="the inbox" />;
  if (data.messages.length === 0) {
    return (
      <Note>
        <p>{data.total > 0 ? "This page is past the end of the list." : "There is no mail here."}</p>
        <Link href="/" className={buttonVariants({ variant: "outline" })}>
          Show all mail
        </Link>
      </Note>
    );
  }
  const first = (view.page - 1) * PAGE_SIZE + 1;
  const last = first + data.messages.length - 1;
  return (
    <>
      <ul className="min-h-0 flex-1 divide-y lg:overflow-y-auto">
        {data.messages.map((line) => (
          <li key={line.id}>
            <Row line={line} view={view} />
          </li>
        ))}
      </ul>
      <nav aria-label="Pages" className="flex items-center justify-between gap-2 border-t p-2">
        <Turn to={view.page > 1 ? address({ ...view, message: undefined, page: view.page - 1 }) : undefined} label="Newer" onTurn={onTurn}>
          <ChevronLeft aria-hidden />
        </Turn>
        <p role="status" className="text-center text-sm text-muted-foreground tabular-nums">
          {first.toLocaleString("en-US")} to {last.toLocaleString("en-US")} of {data.total.toLocaleString("en-US")}
        </p>
        <Turn to={last < data.total ? address({ ...view, message: undefined, page: view.page + 1 }) : undefined} label="Older" onTurn={onTurn}>
          <ChevronRight aria-hidden />
        </Turn>
      </nav>
    </>
  );
}

function Turn({ to, label, onTurn, children }: { to?: string; label: string; onTurn: () => void; children: ReactNode }) {
  const look = cn(buttonVariants({ variant: "ghost" }), "px-3");
  const inside = label === "Newer" ? [children, label] : [label, children];
  if (!to) {
    return (
      <span aria-hidden className={cn(look, "invisible")}>
        {inside[0]}
        {inside[1]}
      </span>
    );
  }
  return (
    <Link href={to} prefetch={false} scroll={false} onNavigate={onTurn} className={look}>
      {inside[0]}
      {inside[1]}
    </Link>
  );
}

function Row({ line, view }: { line: MessageLine; view: View }) {
  const open = line.id === view.message;
  return (
    <Link
      id={line.id}
      href={address({ ...view, message: line.id })}
      prefetch={false}
      scroll={false}
      aria-current={open ? "true" : undefined}
      className="block px-4 py-3 transition-colors -outline-offset-3 not-aria-[current]:hover:bg-accent/60 aria-[current]:bg-accent"
    >
      <span className="flex items-baseline justify-between gap-3">
        <span className="truncate font-bold">{line.sender.name || line.sender.address}</span>
        <time dateTime={line.received_at} className="shrink-0 text-sm text-muted-foreground">
          {shortDate(line.received_at)}
        </time>
      </span>
      <span className="block truncate">{line.subject || "(no subject)"}</span>
      <span className="block truncate text-sm text-muted-foreground">{line.preview}</span>
    </Link>
  );
}

function Reader({ id, back }: { id: string; back: string }) {
  const { data, problem, retry } = useApi<Message>(`/practice/messages/${encodeURIComponent(id)}`);
  const subject = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (data) subject.current?.focus({ preventScroll: true });
  }, [data]);

  return (
    <div className="flex min-h-full flex-col">
      <Link href={back} prefetch={false} scroll={false} className={cn(buttonVariants({ variant: "ghost" }), "m-2 self-start px-3 lg:hidden")}>
        <ArrowLeft aria-hidden />
        Back to the list
      </Link>
      {problem ? (
        <Trouble problem={problem} retry={retry} what="This message" />
      ) : !data ? (
        <Loading rows={3} what="the message" />
      ) : (
        <article className="p-4 sm:p-6">
          <h2 ref={subject} tabIndex={-1} className="font-title text-2xl leading-snug font-bold wrap-anywhere outline-none">
            {data.subject || "(no subject)"}
          </h2>
          <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 border-b pb-4 text-sm">
            <Detail name="From">
              {/* bdi keeps a trick in the name from rearranging the address beside it */}
              <strong>
                <bdi>{data.sender.name}</bdi>
              </strong>{" "}
              <bdi>{data.sender.address}</bdi>
            </Detail>
            <Detail name="To">
              {data.to.map((p, index) => (
                <Fragment key={index}>
                  {index > 0 && ", "}
                  <bdi>{p.name || p.address}</bdi>
                </Fragment>
              ))}
            </Detail>
            <Detail name="Date">
              <time dateTime={data.received_at}>{fullDate(data.received_at)}</time>
            </Detail>
          </dl>
          {/* Plain text, always. Links in it stay text, so a trick in a message can't be clicked. */}
          <p className="mt-4 max-w-prose leading-relaxed wrap-anywhere whitespace-pre-wrap">{data.text}</p>
          {data.attachments.length > 0 && (
            <ul aria-label="Attachments" className="mt-6 flex flex-wrap gap-2">
              {data.attachments.map((file, index) => (
                <li key={index} className="flex items-center gap-2 rounded-lg border px-3 py-2 text-sm wrap-anywhere">
                  <Paperclip aria-hidden className="size-4 shrink-0" />
                  <bdi>{file.name}</bdi>
                </li>
              ))}
            </ul>
          )}
        </article>
      )}
    </div>
  );
}

function Detail({ name, children }: { name: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-muted-foreground">{name}</dt>
      <dd className="wrap-anywhere">{children}</dd>
    </>
  );
}

const Note = ({ children }: { children: ReactNode }) => (
  <div className="flex min-h-48 flex-1 flex-col items-center justify-center gap-4 p-8 text-center text-muted-foreground lg:h-full">
    {children}
  </div>
);

function Loading({ rows, what }: { rows: number; what: string }) {
  return (
    <div role="status" className="flex-1 space-y-6 overflow-hidden p-4">
      <span className="sr-only">Loading {what}</span>
      {Array.from({ length: rows }, (_, row) => (
        <div key={row} aria-hidden className="animate-pulse space-y-2">
          <div className="h-4 w-2/5 rounded bg-accent" />
          <div className="h-4 w-4/5 rounded bg-accent" />
        </div>
      ))}
    </div>
  );
}

function Trouble({ problem, retry, what }: { problem: Problem; retry: () => void; what: string }) {
  return (
    <Note>
      <p role="alert">
        {problem === "not-found"
          ? "There is no such message."
          : problem === "not-loaded"
            ? "The practice mailbox isn’t loaded yet."
            : `${what} didn’t load. Nothing was changed.`}
      </p>
      {problem !== "not-found" && (
        <Button variant="outline" onClick={retry}>
          Try again
        </Button>
      )}
    </Note>
  );
}
