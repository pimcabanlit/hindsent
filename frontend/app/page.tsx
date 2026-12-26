import { Suspense } from "react";

import { Fleur } from "@/components/fleur";
import { Inbox } from "@/components/inbox";
import { Still } from "@/components/still";

export default function Page() {
  return (
    <main className="mx-auto flex min-h-dvh max-w-7xl flex-col gap-6 px-4 py-6 sm:px-8 lg:h-dvh lg:min-h-176">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div className="min-w-0 flex-1 basis-48">
          <h1 className="font-title text-3xl leading-tight font-extrabold sm:text-4xl">Fleur&rsquo;s practice inbox</h1>
          <p className="mt-2 max-w-prose sm:text-lg">
            Everyone in it is invented. Fleur will practise here before sorting anyone&rsquo;s real mail.
          </p>
        </div>
        <Still>
          <Fleur mood="all-clear" className="w-24 sm:w-28 [&>svg]:h-auto [&>svg]:w-full" />
        </Still>
      </header>
      <Suspense>
        <Inbox />
      </Suspense>
    </main>
  );
}
