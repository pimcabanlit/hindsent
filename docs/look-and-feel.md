# Look and feel

How Hindsent looks, and what Fleur says at every moment. Fleur's drawing, moods and movement are in
[build-plan.md](build-plan.md#how-fleur-looks). This page adds the screens and the words, and the build follows it.

Every number, sender and subject below is an example. On the site each comes from a real run, and the page names its mailbox.

## The main screen: Santa's list

Pim picked this on Dec 26, from [three mockups](https://claude.ai/artifact/1BUrK7vVG8mvp8GYKaAUFY#page-main) (private).

![An open book. The left page says Nice, 1,148 stay. The right page says Naughty, 212 go, with four letters Fleur is least sure about at the top](design/main-screen-1280.png)

An open book with two pages. From top to bottom:

| Part | Holds |
|---|---|
| **Fleur and one sentence** | The mood, and the one thing to know. A second line says what to look at first |
| **Nice**, left | How many stay, and why, in groups. The stamp and the test result sit at the foot, next to "See the proof" |
| **Naughty**, right | How many go. The letters Fleur is least sure about come first, each with the reason to doubt it and a "Move to Nice" button. Then the rest, in one line for each rule |
| **The button** | It names the act and the count. Beside it: the full list, and how long it can be undone |
| **The diary line** | The last wake-up and the next one |

**When a letter moves,** both totals, the button and the first sentence change together. A letter moved to Nice stays in view there with an
"Undo" button, so a slip is easy to fix.

**On a phone** the pages stack. Nice folds to its total, so the letters that need a look come up sooner. In Chrome's side panel the
layout is the phone's.

**The stamp** has three states, and it is never decoration:

| Stamp | When |
|---|---|
| **Checked twice** | The history test passed, and the check of today's inbox finished |
| **Not yet** | The history test failed, or there was not enough to test |
| None | A check couldn't finish |

**One idea from the mockups that weren't picked:** the patches on Fleur's sweater, each with its story, are the "What I learned" page.
The knitted background and the one-letter-at-a-time desk are left out.

## Colours

One theme, and it is light. The page takes the mood's tint. The book stays the same in every mood.

| Use | Colour | Contrast at its worst |
|---|---|---|
| Text, borders, the main button | `#1E1B2E` | 11.2 on the pink tint |
| Small print | `#575266` | 5.0 on the pink tint |
| **Nice**: heading and rule, on `#F1FAF4` | `#1F6B45` | 6.1 |
| **Naughty**: heading, rule and stamp, on `#FFF4F6` | `#A3163F` | 7.1 |
| Ring around the control in focus | `#A3195B` | 4.9 on the pink tint |
| Lines between rows | `#D8D3E3` | Not needed to read anything |

WCAG AA asks for 4.5 for text and 3 for large text and controls. The green is for the Nice page only: on the pink tint it is 4.3. The
mockup had no faults in an automated check (axe) and nothing cut off at 1280 and 390 pixels.

**Colour is never the only sign.** The pages have names, the mood has a sentence, and "Move to Nice" has words and an arrow.

## Type, shape and controls

- **Grandstander** (800) for titles, counts in a title and the stamp. **Nunito Sans** for everything else. No text under 16 pixels, and body
  text at 17 or more. Numbers line up in columns.
- Thick ink outlines (4 pixels around the book, 3 on buttons), round corners and flat colour. No shadows, gradients or glass.
- Buttons are pills at least 44 pixels high, and the main one 52. One solid button on a screen. The rest are outlined, or links.
- Icons are drawn as SVG in one line weight. No emoji.
- Fleur is on every screen except errors, once. The knit belongs to Fleur's sweater, not to the page.

## Its site: the calm companion (design E)

Pim picked this on Dec 28, from the fifth direction on [the interface canvas](https://claude.ai/artifact/QbbpJa4CbgCEYpVCXRki9A)
(private), which borrows from Claude Duet, OpenAI's Dots and Meta's Muse and is less tacky than the four before it. It
dresses its own site (every page in `services/owner.py`, the iPhone page and the add-on's panel) and the add-on's own
screens. The Santa's list book above stays the plan for a main screen; the rules on this page still hold unless this
section says otherwise.

![Its chat on a wide screen: its name, its pages and its latest daily runs in a shaded column at the left with My records at its foot; its drawing at the top middle; yesterday's and this morning's notes among the messages, each under its day and time; the slim message box at the foot](design/site-e/chat-1280.png)

<img src="design/site-e/chat-375.png" width="300" alt="The same chat on a phone: its name and the My records button across the top, its pages in a row of pills under them, its drawing, then the chat with the notes in it and the message box at the foot"> <img src="design/site-e/menu-375.png" width="300" alt="On a phone, My records open: its five records, then its latest daily runs as sessions">

![On a wide screen, My records open upward from the foot of the column, over its sessions](design/site-e/menu-1280.png)

![On a wide screen with the column folded: a slim column of icons at the left, with the panel button, its three pages and its records' menu, and the chat in the middle of the window](design/site-e/chat-folded-1280.png)

| Part | How it looks |
|---|---|
| **Fleur and its pages** | On a wide screen (60rem and up), a column at the left that stays in view, on its own shade (`#F3F0EA`) with a line (`#D9D3C9`) between it and the page, as Claude Duet's and Grok's columns are (Pim, Dec 28): its name in Grandstander, small and close to its pages, with the button that folds the column away beside it, as Gemini's and ChatGPT's are (Pim, Dec 28), then Ask me, What's coming, My questions and What I remember (Pim, Jan 1), each with its icon, the open one a shade darker (`#E6E1D8`). On a phone, its name across the top on the same shade, and those four in one row of pills to slide along |
| **Folding the column** | On a wide screen, a button with a panel icon at the top right of the column folds it to a slim column of icons, as in ChatGPT and Gemini (Pim, Dec 28; icons kept, Pim, Dec 29): the same button at the top to bring it back, its three pages' icons, each named on hover and for a screen reader, and its records' menu at its foot, which opens to the side. Its name and its sessions wait until it opens. It stays folded from page to page and while the chat loads again, until you open it. Its name, "Side column", says open or folded to a screen reader. A small script of its site's own does it (`owner_files/site.js`), before the page is drawn, and keeps the one word "folded" in this browser while it is folded; without the script the column stays and the button is hidden. A phone has no button: its column is the bar across the top |
| **Its drawing** | At the top of the page, in the middle, on its own with no circle, 64 pixels wide (Pim, Dec 29; a white ring with a thin edge from Dec 28), no longer in the column (Pim, Dec 28). In its chat it stays there as the chat scrolls under it, as Claude Duet's does, on a band of the page's colour |
| **Sessions** | Its latest five daily runs under its pages, as Claude Duet lists its sessions (Pim, Dec 28): "My daily run" beside a clock icon, then when and how it ended ("Today, 7:00 AM · done") smaller and grey under it, each a whole row to that run's steps on its diary. On a wide screen the column's type and spacing follow Claude's own side panel (Pim, Dec 29): its pages and its runs in regular weight, the page open shown by its shade alone, names and the "Sessions" label at the label size (14) and the time line at the caption size (12), with air above the label, and the list scrolls in its own space; on a phone it is in the records menu, under its records |
| **My records** | Your budget, My limits, Changes to your sheet and My diary (What I remember moved to the pages at the top, after My questions, Pim, Jan 1), in a menu that opens from a button, as Grok's account menu does (Pim, Dec 28): at the foot of the column on a wide screen, opening upward, and at the top right on a phone, opening downward. It is a plain disclosure (`details`), so it works with no script, by keyboard and by a screen reader, and the button is on warm grey while one of those pages is open |
| **The page** | Its title and the line under it, then its parts on white cards with a thin edge, in a column at most 680 pixels wide. Its chat is wider, at most 800 (960 until Pim asked for it a little narrower, Dec 28), and its title is for a screen reader only, since the column names the page |
| **The chat** | Your messages on the right on a quiet warm grey (`#ECE7DF`, ink on it 13.6:1), fully rounded with no tail, as ChatGPT's (Pim, Dec 29), with 40 pixels before its reply and 24 after its reply's icons, its own on the left with no box at all, its words on the page itself, as in Gemini and ChatGPT (Pim, Dec 28: the ink was too much). Who said it is named for a screen reader. A change to approve, a payment to log or a note to keep is a card of its own under its message, white with a light 1 pixel edge, as Claude's own cards (Pim, Dec 29: the ink outline was too much), never words in its message. A change waiting on its changes page has the same card. What it can do, the old card at the top, is its first message in an empty chat and gone once you write (Pim, Dec 28) |
| **The message box** | One slim white field, fully round, "Message Fleur" in it and an arrow to send on a quiet grey circle that turns ink once you write, as in ChatGPT and Gemini (Pim, Dec 28); its light edge stays light on a hover and in the box, with no ring and no shadow, the caret showing where you write (Pim, Dec 29: first the pink ring, then a dark edge, was too much), always at the foot of the window as the chat scrolls, as Claude Duet's is (Pim, Dec 28). Enter sends it and Shift+Enter starts a new line, and it grows with what you write where the browser can; your message shows in the chat the moment you send it, with its working line under it (Pim, Dec 29: it took a few seconds), and without its chat's script (`owner_files/chat.js`) the arrow still sends. While it answers it stays in view, greyed, with "I'm answering your message", and the chat looks again every second and changes in place until its answer is in, so the tab never spins and its drawing keeps moving (Pim, Dec 29); with no script, the page loads again by itself instead. Its name, "Your message", and the button's, "Send", are for a screen reader. Its drawing and the box stay in view only where the window is at least 480 pixels tall; zoomed in or on a phone on its side they scroll with the chat, so the chat keeps its room. A message reached by a link or by Tab stops clear of both, and typing in the box never moves the chat: scrolled up to read, it stays where you left it (Pim, Dec 29: "the scroll down is happening every time i type") |
| **Scrollbars** | Thin and light (`#D8D3E3`), on the page, its sessions and its records menu (Pim, Dec 28, after ChatGPT's) |
| **Its note in the chat** | Each morning's note is its message in the chat, at the time it reached your phone (or when it made it, if no phone took it), under a small centred line with the day and time, as Claude Duet puts its morning greeting in the chat (Pim, Dec 28). The notes from the day of the first chat turn shown, at most seven, sit among the turns in time order, and a new day before a turn gets its own line. The note is the same note, with the same fixed sentences, as on the iPhone page |
| **Its note** | Its message, in warm grey, on the iPhone page and in the panel |

**Colours.** Page `#FBFAF7`, cards `#FFFFFF`, its messages, a hover and the open page `#F2EFEA`, lines between parts
`#ECE8E1` and the edge of a control `#D8D3E3`. Ink, small print, focus, Nice and Naughty as in Colours above; a month
over budget shows its "over" in Naughty's red as well as in words. Every text colour passes AA: small print is 6.5 on
warm grey, Naughty 7.3 on the page. The edge of a pill is light on purpose (1.5); each pill is named by its words.

**Type and shape.** Nunito Sans 400 and 700 for everything, Grandstander 800 only for its name (and for Nice and Naughty
once they show). One scale for every page (Pim, Dec 29, after Pim's typography guide in `ui-guide/typography.md`): five sizes in rem, each a named token in `iphone.css` and no other size anywhere (`test_site_column.py`, OneTypeScale): headline 22 for a page's title and its name, title 18 for a section, body 16 for anything read as sentences (as ChatGPT's), label 14 for the side column, times, counts, sources and small print, and caption 12 for a run's time under its name. Line heights are named too: 1.25 for titles, 1.5 for text, 1.625 for its replies. Bold marks a state or a priority only: titles, the page open on a phone, its numbers and its own bold words, the one solid button and a form's labels; links, menu items and pills are regular. Its replies and a card's sentences stop at about 70 characters a line, and a page's title balances its lines. Messages have an 18 pixel radius with 4 at the tail; pills are fully round, 44
pixels high, white with a thin edge; the one solid button is ink, 48 to 52 high. Both fonts are served by its own site
(`owner_files/fonts/`, OFL, with their licences), because its pages' policy loads nothing from anywhere else.

**Fleur.** At the top of its pages it moves (Pim, Dec 29, as approved on Dec 26): it all-clear loop, blinking,
glancing, a small hop and its flowers swaying, drawn in the page (`owner_files/fleur-moving.svg`, made from
`docs/design/fleur/all-clear.svg`) with its motion in `site.css`, because its pages' policy refuses styles written into
a page. Drawn in the page, a computer set to reduce motion keeps it still. Its mood's other loops wait until its site
knows its mood from its real state. The iPhone page and the panel keep its still picture (`owner_files/fleur.svg`). The ring stays neutral until its site
knows its mood from its real state; then it takes the mood's tint. Since Dec 28 it sits at the top of each page, not in
the column (Its drawing, above).

**Rules kept from the canvas.** No glows, gradients, sparkles, emoji icons, coloured side borders, eyebrow pills or live
dots. Colour only where it means something. One solid button on a screen, named for the action. Every control at least
44 pixels high, every size from the one scale (Type and shape, above), and no sideways scroll at 375, 812 on
its side, 1280, or 200% and 400% zoom.

**Not built yet from the canvas:** the right-hand column beside the chat (what it did this morning, what it is
watching in the planner, the month's Nice and Naughty totals), the status line under its name and the message box with a
microphone. Each needs content or a state its site doesn't have yet.

### Fleur's page for judges (Dec 29)

On this page Fleur is "it", never "she" or "her" (Pim, Dec 30), in every line a visitor reads.

The public site's front page (`frontend/app/page.tsx`, `app/judges.css`) wears design E too: the same colours, Fleur's
drawing from `owner_files/fleur.svg`, Nunito Sans with Grandstander for its name alone, and the type scale of its site
(22, 18, 16, 14 and 12 in rem), with one size more for its name in the header. Its layout follows Pim's ui-guide
(layout, interaction and usability): one pane under 840px, and from 840px each tab's demo beside a fixed pane of words,
360px wide (412px from 1200px), 24px apart; margins of 16px, 24px from 600px; every control at least 48px high; lines
of at most 60 characters; logical sides throughout. The open tab and the chosen question are a tint with a dark edge
and a check mark, not a filled button. Hover is a light tint and a darker edge, faded in; a press is stronger, at once,
with a slight shrink, and none of it moves for reduced motion. A card's buttons stay pressable for a visitor and say
what they would do on the owner's own site, instead of sitting greyed out. Its overnight sky is the one dark surface.
The header says "Flourish with Fleur" in Grandstander, over Pim's one line, and each tab opens with Pim's words for it, and
nothing more (Pim, Dec 29). After the last tab, in the same row but outside the tab list, a pill filled in ink, "Try
Fleur's own site →", links to its public copy at `/try/` (Pim, Jan 1; Its public copy, below). The morning's slider, "Step through its morning (Drag the slide)", sits above the sky,
and the phone beside it shows Fleur in each moment's mood from `docs/design/fleur/`: asleep, sorting while it works,
asleep again, and all clear when the note arrives (needs your yes when the note has a question waiting), with the
mood's name in words under it. The sky and the phone keep one size from 6:59 to 8:00: what it did scrolls inside the
sky, the newest line in view, and every time of day says A.M. (Pim, Dec 29). "What it uses" puts each service's
mark beside its name: Fly and Claude from Simple Icons (CC0), Pinecone, Composio and AgentMail from their own websites,
in `frontend/lib/logos.json`. The small print under a demo runs the demo's full width, with no 60-character limit, so
no empty space sits beside it (Pim, Dec 29).

Goal-oriented is Fleur's chat as the tab's one box (Pim, Dec 29: "live" but seeded), as tall as Always on's from 600px
wide, measured from it, and 600px on a phone: three questions it was asked on practice set A, the phone first, and a
read-only box to type in. A question picked is typed into the box and sent; three dots then name each tool call its
recording holds, in its order ("Reading Vietnam trip in your planner"); its reply comes a paragraph at a time with
"Typing"; "How Fleur worked it out" opens the time, steps, cost and every number's source. It is a recorded answer,
played faster than it ran, and the box says so when a visitor tries to type. The newest line stays in view until the
answer fills the box, then the question stays at its top. With reduced motion, the answer shows at once. Observes &
learns is the same box (Pim, Dec 29), playing two turns of Fleur's chat on the demo account in order: "I'm saving for
a laptop next year, remember that", its reply with its "Remember it" card as its site shows it, which the visitor
presses, and then "what are my plans next year?", whose answer names the laptop. Its words are shown as it gave them
but for one move, which the page says under "How Fleur worked it out": the laptop line first under Goals, so a judge
sees what it remembered.

Multi-surface is the same size of box (Pim, Dec 29), with a switch for where you see Fleur: Fleur's site, opened
first, then iPhone and Chrome (Pim, Dec 30). Each is drawn as that surface really looks, at its own size and scaled to fit, and each shows the same
note, its real 8 AM note of December 29 on the demo account, as its daily run kept it
(`backend/tests/brief_demo_2026-12-29.json`; a test fails if it differs from the run's note). iPhone is the lock
screen at 8:00 with the note's notification beside its web app open on the note, with its "My records" button and its
three tabs; on a phone, the app alone, with the notification dropping in. Chrome is a sheet with its side panel beside
it, the note and "My pages", and Chrome's own notification rising at the corner. Fleur's site is its sidebar with the
daily run under Sessions, and the note in its chat. Both notifications carry its app icon, as its real ones do. The
notification shows once for each switch, and not at all with reduced motion. The box says each is drawn.

### Its public copy (Jan 1)

For the link in its public post (Pim, Jan 1, after Grok's docs bot): its own site, as it looks, read-only, at `/try/`
(architecture.md, Its public copy). Its chat opens at its latest morning note, with its sessions at the side. Under
the note, "Ask me one I've answered" and seven of its real questions as pills, one under another, in their own words
as the owner typed them. A pill sends the question as yours, its step lines show one after another as in its chat
(one line, still, with reduced motion), then its reply, and the pills come back under it, less the one asked. "I'm
saving for a laptop next year, remember that" offers "what are my plans next year?" once played. Under the message
box, in small print: "These are replays of my real answers, on a sample household's sheets." and "Join the waitlist".
A question of your own gets a fixed line, then the waitlist's dialog: its title, one line, the email field, what is
kept, "Join the waitlist" (its one filled button) and "Not now". The email field, focused, shows its own edge in pink
with a thin ring on it, no gap (Pim, Jan 1: the thicker ring was too heavy).

Its sessions are days (Pim, Jan 1): "Sessions" with a + at its end, as in Claude's own side panel, which starts a new
chat, then its latest five days, newest first, each named by its first question ("what are my top 3 biggest…") with
"Tue, Dec 29 · 9 chats" under it, or "My 8 AM note" and the day when no chat followed. A day opens with that day's
note, then each chat as it happened, its cards replaying what happened then. The pages at the top are "Ask me",
"What's coming", "My questions" and "What I remember", in that order (Pim, Jan 1), all open to read; on a phone, the
open one is scrolled into view in their row. "Nothing to add", "Forget" and settling a clash open the waitlist with "That
button changes your own Fleur. Join the waitlist to try it on your sheets." Its other records open the waitlist with
"That page shows your own sheets. Join the waitlist to see yours." axe finds nothing at 375 and 1280 on any of its
pages, and nothing scrolls sideways.

## Its app icon

A lantana cluster on oatmeal: magenta florets at the edge, coral inside them and a yellow middle, the way lantana opens
from the edge in, with two leaves below. It is flat colour with no outline and no words, so it reads at Home Screen size.
Pim saw it on an iPhone's Home Screen on Dec 27 and chose to keep it. The files are in `docs/design/icon/`: 1024, 512,
192 and 180 pixels, all scaled from one drawing that `draw.py` makes again, with the Chrome add-on's 16, 32, 48 and 128
in `extension/`. The iPhone web app, the website's tab and the Chrome add-on use it.

## How Fleur writes

- First person, short, warm and a little dry. One or two sentences.
- **Letters**, not emails or messages, wherever Fleur speaks. **Trash**, not delete: nothing is gone for 30 days.
- **A mistake** is a strong regret, and **a maybe** is a weak one. Both are always given with how many letters were cleared: "0 mistakes and 5
  maybes in 1,140 letters". Maybes are left out only when there are none.
- **Counts are exact,** never "about" or "over". Never a percentage for safety. Up to nine in words inside a sentence, except beside another
  figure, and always figures in totals and buttons.
- Say what happened, then what happens next. Own a mistake with the number and the proof.
- Never: begging, flattery, feelings about the owner, exclamation marks, "Oops", "safe", "guaranteed", or pretending to be human.
- **An email's words are never part of Fleur's sentence.** A sender or subject is shown beside it as quoted plain text, cut to a fixed length.
  That is why a line says "your flight booking" only when code knows the kind, and "a letter you needed" when it doesn't.

## The lines

Templates in code (`domain/fleur.py`). `{n}` is a count from a real run. Each has a form for one: "1 letter", "this one".

### With Fleur's voice

| Moment | Mood | Fleur says |
|---|---|---|
| First visit | All clear | "I'm Fleur. I sort your letters into Nice and Naughty. First let me practise on your old mail, where I can't break anything." |
| Nothing to do | All clear | "Nothing needs you this morning." (or "this afternoon", "tonight") |
| Asleep | Asleep | "Back at {time}." |
| Copying the mail | Sorting | "Making a copy to practise on. Your real letters stay put." |
| Reading the past | Sorting | "It's {date} in here. I can't see what came next." |
| Counting regrets | Sorting | "Now for what came next. Let's see what I got wrong." |
| Mistakes while learning | Got one wrong | "I'd have trashed {n} letters you went on to need. Here is each one, with the proof." |
| No mistake while learning | All clear | "Nothing you needed was in my {n}." |
| Trying again | Sorting | "Same letters, better rules. Reading each one twice." |
| Rules frozen | Sorting | "My rules are fixed now. One last test, on {n} days I haven't seen." |
| **Test passed** | All clear | "{n} letters cleared, 0 mistakes. I'm ready to look at today's." |
| **Test failed** | Got one wrong | "I missed {n} things you needed, so I'm not ready to trash anything. I can archive instead." |
| **Not enough to test** | All clear | "You needed only {n} old letters in those 90 days. That's too few to trust me on, so I'll only archive." |
| Learning didn't help | All clear | "I did no better for all that studying. Here are both results." |
| Reading today's | Sorting | "Now today's letters, on a copy." |
| A list is ready | Needs your yes | "{n} letters to trash. Nothing moves until you say so." |
| Least sure | Needs your yes | "I'm least sure about the {n} at the top of the Naughty page, so please look at those first." |
| Nothing to trash | All clear | "I read them all, and I'd leave every one where it is." |
| The owner moves a letter to Nice | Needs your yes | "Nice it is. I'll remember that." |
| **Put back** | Got one wrong | "I was wrong about this one. I trashed it on {day}, and today its number came up again. It's back in your inbox." |
| Put back after a reply | Got one wrong | "I was wrong about this one. I trashed it on {day}, and you've just written back. It's back in your inbox." |
| A better rule | Needs your yes | "I'd like to change one rule. On your old mail it makes {n} fewer mistakes." |
| A worse rule | All clear | Nothing. In the diary: "Tried a new rule. It did worse on your old mail, so I dropped it." |
| What I learned, empty | All clear | "No patches yet. I haven't been caught out." |
| What I learned | All clear | "{n} mistakes, sewn on. I check for them every time now." |
| Paused | Asleep | "Paused. I won't wake up until you switch me on." |
| Its own question, before an entry | Needs your yes | "This is on {days}. Have you paid for anything for it yet, such as a deposit or a gift? I only see what reaches your email." The entry is quoted beside it |
| Its own question, after an entry | Needs your yes | "This was on {days}. What did it cost you, cash included? I only see what reaches your email." The entry is quoted beside it |
| Its question about a row the owner changed (`why_changed`) | Needs your yes | "You changed a payment I logged on {day}. What made it different? I'll keep your reason with what I learned from it." The shop is quoted beside it |
| Its question about a budget line the owner changed | Needs your yes | "You changed this budget line. What made you change it? I'll keep your reason with what I learned from it." The line is quoted beside it |
| Three quiet days (`nudge`) | Needs your yes | "I haven't seen a change in your sheets or heard from you in {n} days." Then, when any wait, "{n} of my questions are waiting for you." Then "If you spent anything I can't see in your email, tell me and I'll log it." Sent once a quiet stretch |
| **The 8 AM note** (`note`, `brief`) | All clear, or Needs your yes when a question waits | "Good morning." Then, each only when its count isn't 0: what went wrong, the nudge, "I logged {n} expenses since my last note, ₱{sum} in all." ("{n} of them were in another currency, so they aren't in that sum."), "I wasn't sure of {n} receipts, so I didn't log them.", "{n} costs in your planner for the next two months have no budget line.", "{n} of my questions are waiting for you." With nothing new: "I logged nothing new since my last note." and "Nothing needs you this morning." The notification is these lines, cut to 300 characters at a sentence, with no planner title |
| The note's page | Same | The lines above, then each cost coming: the planner entry first, as typed, in bold on a line of its own, then "On {days}. No budget line yet." with "You typed ₱{n} for it.", "Something like ₱{n}, from what a similar time cost you." or "I have nothing yet to go on for what it may cost." (Pim, Dec 28: the entry after the sentence read as if it belonged to the next one). Then "{n} more costs like these in the next two months.", and each question due, as its own question above |

**Diary lines,** one for each wake-up: "Woke at {time}. {n} new letters. Nothing needed me." · "Woke at {time}. Put one letter back." ·
"Woke at {time}, {n} hours late. All caught up." · "Slept through. You had paused me."

### In plain words

Its public copy (`fleur.TRY_*`): "Ask me one I've answered"; "These are replays of my real answers, on a sample
household's sheets."; to a question of the visitor's own, "I can only replay answers I've already given here, on a
sample household. To ask me about your own money, join the waitlist."; on a page of its own, "That page shows your own
sheets. Join the waitlist to see yours."; under a card pressed, "This replays what happened then. With your own sheets,
the yes is yours."; the waitlist, "Try Fleur on your own sheets", "Fleur isn't open to everyone yet. Leave your email
and you'll get an invite when a place opens.", "Only your email and when you joined are kept, and only to invite you.
To be taken off, reply to the invite.", then "Thanks, you're on the list. You'll get an invite when a place opens."

Approval, undo, errors, limits and safety. No joke, no mood on an error, and the fact comes first. These lines can still say "I".

| Moment | The screen says |
|---|---|
| The button | "Trash {n} letters". After a failed test: "Archive {n} letters" |
| Under it | "You can undo this for 30 days." |
| Asking once more, over 1,000 letters | "This moves {n} letters to Gmail's Trash. Gmail empties it after 30 days." |
| The list changed after approval | "This list changed after you approved it, so nothing was moved. Please look at it again." |
| The approval is over a day old | "This approval is more than 24 hours old, so nothing was moved. Please approve the list again." |
| Moving | "Moving letters: {n} of {total}. You can close this page." |
| Done | "{n} letters are in Trash. You can undo this until {date}." |
| Some left alone | "{n} letters were left alone, because they had already moved or changed." |
| Stopped halfway | "This stopped after {n} of {total} letters. You can finish it or undo it." |
| Undoing | "Putting letters back: {n} of {total}." |
| Undone | "All {n} letters are back where they were." |
| Undone, with gaps | "{n} of {total} letters are back. {missing} could not be put back, and they are listed here." |
| Too late to undo | "Gmail emptied its Trash on {date}. {n} letters are in the attic and can be restored from there." |
| The attic refused a copy | "{n} letters could not be copied to the attic, so they were not trashed." |
| One-time codes | "{n} letters hold a one-time code or a password reset. They were never shown to the AI, and they are here for you to handle." |
| **Couldn't read all the mail** | "I couldn't read all your mail, so I changed nothing." |
| Claude refused, or answered badly | "The check could not finish, so there is no result. Nothing was changed." |
| Gmail can't be reached | "Gmail didn't answer. Nothing was changed. The next try is at {time}." |
| Three wake-ups failed | "The last {n} wake-ups failed, since {time}. Your mail has not been changed." |
| The spending limit | "Today's spending limit is reached. New checks start again on {date}." |
| What went wrong, in the 8 AM note | One line, first: "I couldn't read your email this morning, so I logged nothing new." · "I couldn't read your sheets this morning, so I changed nothing after that." · "I couldn't read your planner this morning, so I didn't look ahead." · "Part of my reading didn't finish this morning. What I didn't get to waits for tomorrow's run." · "I reached today's limit on what I may spend thinking, so some of my work waits for tomorrow's run." · "I reached my hourly limit on what I may spend thinking, so some of my work waits for tomorrow's run." · "I reached today's limit on calls to your email and sheets, so I stopped there and changed nothing more." · "You paused me, so I did no more of this morning's work. My limits page turns me back on." (first of all, and its tap opens the limits page, as each limit's line does) · "I couldn't finish writing your log this morning, so I stopped there and changed nothing more." · "Part of this morning's work didn't finish, so I changed nothing after it." · "I haven't been told where to start reading your email yet, so I logged nothing." · When only its dream, the last step, didn't finish: "I didn't finish tidying my notes this morning. Nothing else waited on it, and I'll try again tomorrow." · With no run: "I didn't get to this morning's work, so nothing is new since my last note." |
| The iPhone page, signing up | "Done. My next morning note comes to this phone." |
| The iPhone page, turning notes off | Button "Turn notifications off", outlined, shown in place of "Allow notifications" once the phone is set up. "Done. No more notes come to this phone. You can turn them on again here." · Its Sprite refused or didn't answer: "Fleur didn't turn them off ({status}). Nothing changed, so please try again." · Turned off in Settings: "Notifications are off for Fleur in Settings, so I deleted this phone's push address." · The small print: "I keep this phone's push address on my Sprite, and nothing else. Turning notifications off here deletes it, so no note can come. Removing the icon from the Home Screen stops them too." |
| A visitor in the queue | "One check runs at a time. {n} ahead of you." |
| A recorded run | "Live checks are off for now: {reason}. This run was recorded on {date}." |
| Forget a lesson | "Forget this lesson? The rule it changed goes back to how it was, and the history test runs again." |
| The memory page (`fleur.MEMORY_*`) | Title "What I remember". "Everything I remember is here, as I use it. If you forget a note, I stop using it at once." Then "{n} notes in use, {n} set aside, {n} repeats folded in, {n} forgotten." (each part only when it isn't 0). With no notes: "I have no notes yet. They come from your planner, the changes you make to what I log, and how each month ends." Each note is its own sentence (`notes.text_of`), with what the owner typed in quotes, then where it came from ("From your planner", "From a change you made", "From your answer", "From plain code's count of a month"), when it was made and last used, "{n} repeats of this note are folded into it." and "I haven't used this one in a while." |
| The questions page (`fleur.CHECKIN*`) | Title "My questions", under it "What I'd like to know from you". "{n} questions are waiting. An answer here clears it everywhere I'd ask it." or, with none, "No questions are waiting. I ask when your email and your sheets can't tell me something." Each question in the note's words (`why_changed`, `follow_up`), the nudge as "I hadn't seen a change in your sheets or heard from you for a few days. If you spent anything I can't see in your email, I'd like to know.", and one it can't show as "One of my questions is waiting, but I can't show it until I can read your planner." Under a nudge or a follow-up: "To tell me an amount, add it as a row on my tab, Fleur, in your budget sheet. I count it at my next run." Controls: "Your reason, in up to 100 characters", "Keep my reason", "No reason", "Nothing to add". After: "I kept your reason with what I learned, and cleared the question.", "I cleared that question.", "That question was already answered or cleared, so nothing changed." Refused: "I never keep a reason that holds a code, a password or a long number, so nothing changed.", "A reason is at most 100 characters, so nothing changed.", "I couldn't keep that reason with what I learned, so nothing changed and the question still waits.", and the memory page's two refusals, with "Back to my questions" |
| Its chat (`fleur.CHAT*`, Pim, Dec 28) | Title "Ask me", under it "Anything about your budget and your plans". "Ask me anything about your budget sheet, your planner or the receipts in your email, in your own words. I read the tabs and emails your question needs, and every number I give you says where it came from." Each message under "You" and each reply under "Fleur": its reply is its own words (the one place they aren't a template, `CLAUDE.md`, Guardrails), each number in bold, with no small number beside it (Pim, Dec 29: it read like a thesis) and never in italics, its **words** in bold with no stars showing, its lines starting with a dash or a number as a list with dots, a heading's #s dropped and *words* shown plain (Pim, Dec 29: "not user friendly at all"); only its escaped words are shaped, so nothing but paragraphs, lists and bold is ever made, and under it a row of quiet icons, as in Gemini and ChatGPT, each named for a screen reader and on hover: "Copy", which puts its reply's words on the clipboard and turns to a tick with "Copied" for a moment, shown only where the browser can copy, and, when the reply has numbers, "Where these come from", which opens under the row each value with "Cell {cell} of the {tab} tab, in your budget sheet" or "Added up {n} numbers in {first} to {last} of the {tab} tab, in your planner" ("Counted" for a count), "in my own records" for a tab of its own (Memory, Months, Lines, Coming, and Mail found for the emails a search found; part 3, Dec 28), or, for a value its code worked out, "Worked out by my code from {n} cells: {ranges} of the {tab} tab, in your planner; ..." with "and {n} more ranges" past four a tab or four tabs, "I put in {numbers or dates} myself." when it typed any, and "Rounded to two places." when it was, then a link to its cells in Google Sheets, "Open in your sheet", or "Open the {tab} tab" for each tab when it came from more than one. Its diary's run page of a chat turn adds "The code I ran", with "To answer you in our chat, I ran this code on your tabs: in my fork, then again here, before you saw my answer. It is a small Python that can only read your tabs, and it is kept with our chat, not in my diary, as it can name your tabs and words from them.", each piece under "Result {n}", and "Some of my code is too long to keep, and isn't shown." when some was left out. While it works, as in ChatGPT (Pim, Dec 29: "rather than displaying everything maybe just show the streaming"): one grey line from the moment you send, never a dot alone (Pim, Dec 29: "the dot was showing for more than 5 seconds without saying anything"), the step it is taking now, in place of the one before, with a band of ink passing over it (still where motion is reduced): "Getting started", "Waiting for my workspace to be free" (when Fly turns its fork away for now), "Opening your budget sheet and planner", "Getting ready to answer", "Thinking about your question", "Reading {where}", "Looking for words in {where}", "Adding up cells of {where}", "Running my code on your tabs", "Putting a change to your plan on a card", "Putting the edits on a card", "Noting what you paid", "Noting what you told me", "Searching your email", "Checking my answer again" or "Working on it". Once it answers, "Worked for {24s, 1m 5s}" (from your message to its answer) sits quiet and folded just above its reply, and opens to a line a step: "I read the {tab} tab, in your planner.", "I looked for words in {the tab, the file or your sheets}.", "I added up cells of {...}.", "I ran my code on your tabs.", "I put a change to your plan on a card for you.", "I noted what you paid, to write it to my log.", "I wrote my answer, and I'm checking it again.", "I searched your email.", or "I took another step." Its card, under a reply that suggests a change: "A change I suggest to your budget", "Nothing moves until you say so. You can undo it here afterwards.", each line as on the changes page ("From {before} to {amount} a month:" with the line's name), and "Yes, change {n} lines" and "Not now"; once answered, the changes page's lines ("I'm making this change now. This page shows it once it's done.", applied with Undo, stopped with Finish it and Undo, undone, not now, refused), "A newer change to your plan took this one's place, so this one no longer waits for your yes.", and when none could be made, "I couldn't put that change on a card: your plan tab doesn't read as it did, so nothing was suggested.", "I couldn't put that change on a card, as I've used today's reads of your sheets.", "I couldn't put that change on a card, as I couldn't read your plan tab just now." or "I couldn't put that change on a card, so nothing was suggested." After a yes or a not now the chat shows the changes page's thanks at the top. What the owner told it they paid, under a reply that logs it: "What you told me you paid", each as "{Dec 28}, {₱250}, {line or "no line"}:" with the shop and what it was, the owner's own words, as its quote, then "Nothing is logged until you say so. You can undo it here afterwards." with "Log it" (and after it, at the top, "Thank you. I'm writing it to my log now."), "I'm writing it to my log on your budget sheet now.", "It's in my log, the Fleur tab of your budget sheet. You can undo it here." with "Undo", "It was in my log already, so I didn't write it again.", "I couldn't write it to my log just now. Look at the Fleur tab before you tell me again.", and after Undo, "I'm taking it out of my log now." (also as the thanks at the top), "I took it out of my log." with "I left {1 row} as you changed {it} since." when the owner had, or "I couldn't take it out of my log just now. You can undo the day's logging on your changes page." What the owner told it to remember, under a reply that keeps it: "What you told me to remember", each as "About {about}:" with the owner's own words as its quote, then "Nothing is remembered until you say so. You can forget it on my memory page afterwards." with "Remember it" (and after it, at the top, "Thank you. I'll remember it."), "I'll remember it. You can forget it on my memory page." with a link, "My memory page", "You had me forget it on my memory page.", "That was more than a day ago, so it can't be kept from here. Tell me again if you'd like me to." and "My memory is full, so nothing was kept. Forget a few notes on my memory page first."; while it works, "I noted what you told me, to remember it."; on the memory page, "What you told me in our chat" and "From our chat"; in its diary, "Remembering what you told me" ("{n} notes kept, {n} kept already.") with "You told me in our chat, in your own words, and pressed Remember it, so I kept it.". Its diary's lines for the worker's jobs: "Logging what you told me you paid" ("{n} rows written, {n} in my log already."), "Undoing what I logged from our chat" ("{n} rows cleared, {n} left as you made them."), with "You told me in our chat, with the amount in your own words, so I wrote it to my log." or "My reply held nothing I could write as a row of my log, so nothing was written.". Its edit card (Pim, Dec 29): "Edits I'd make to your sheets", each edit in fixed words with the tab's own name ("Change B3:C3 of Expenses, in your budget sheet:", "Put 2 new rows in at row 4 of ..., moving the rows from there down:", "Take out row 2 of ..., moving the rows under them up:", "Make a new tab, Classpass, in your budget sheet:"), a table of "Cell", "Now" and "Would be" (or "Row" for rows, "(empty)" for an empty cell), "Nothing is written until you say yes. You can undo it here afterwards.", and when rows are taken out "Undo puts back what the rows I take out held, as typed, but not their colours, and a formula elsewhere that read them stays as Sheets leaves it."; "Yes, make this edit" or "Yes, make these {n} edits" and "Not now"; then "I'm making these edits now.", "I made these edits. You can undo them here.", "I stopped partway: {done} of {total} made. Undo puts back what I made.", "Undo", "I'm putting your sheets back now.", "I put back what these edits changed." with "I left {n} edits as you changed them since.", or "I couldn't put everything back just now. Look at your sheet before you press Undo again."; refused, "A tab changed after I made this card, so nothing was written. Ask me again and I'll look afresh.", "This yes was more than 24 hours old, so nothing was written.", "This yes was already used, so nothing more was written." or "I couldn't check your sheet when you said yes, so nothing was written."; a card not made, "I couldn't put those edits on a card" with why (`fleur.CHAT_EDIT*`). Controls: "Your message", "Send". Refused: "I never take a message that holds a code, a password or a PIN, so I didn't send it.", "There was nothing to send.", "I'm still answering your last message. Ask again once I've answered it.", with "Back to our chat". A turn with no reply says why in fixed words: paused, a day's or an hour's spend reached, the day's reads of the sheets used, sheets it couldn't read or doesn't have, sheets too large, its morning run, a stop halfway, "I couldn't search your email just now, so I didn't answer. Try again in a minute.", "I've used today's reads of your email and sheets, so I couldn't search. I can again tomorrow.", or "My answer didn't pass my own checks, so I'm not showing it. Try asking another way." |
| What's coming (`fleur.COMING_*`, `coming_*`) | Title "What's coming", under it "Your next two months, as I last read them". "{n} costs in those days have no budget line." or "Nothing in those days needs money without a budget line.", then "I read your planner on {Dec 28} at {7:04 AM}, for the days up to {Feb 28}. A change you made since shows after my next look." Each cost as on the note's page (`coming_said`): the entry's title first, in bold, then "On {Jan 16 to Jan 17}. No budget line yet." and "Something like ₱{n}, from what a similar time cost you.", "You typed ₱{n} for it." or "I have nothing yet to go on for what it may cost." Past the 50 kept: "{n} more costs like these in the next two months." (`coming_more`). Before any look: "I haven't looked ahead yet. I read your planner for the next two months each morning at 7:00." |
| The diary page (`fleur.DIARY_*`, `diary_*`) | Title "My diary", under it "Every run, in counts", then "Each thing I did, when, what started it and what it cost. Counts only, never what an email or a sheet said." Each day as "Monday, Dec 28", each line as "{7:00 AM} · {My daily run / A task on a fork / Dreaming / How a month ended / My weekly self-review / My memory's sync / The 8 AM note / My pause / Back to work}, {on its schedule / by you / by a follow-up}: {done / nothing needed you / didn't start / couldn't finish / stopped on an error}.", a month's end with "in budget", "over budget" or "unsure" Under it the counts in figures ("4 new emails, 3 expenses logged, 1 task.", a task as "4 receipts.", a month's end as "2 lines, 1 over, 41 rows, 3 logged after the month ended.", and a run that settled one adds "1 month settled"; a week's review as "2 issues from 812 lines and 3 corrections.", or "More lines than one review reads, 50,000 at most.", and a run that reviewed one adds "2 issues from my week's review"), its cost ("$0.06, 12,345 tokens in and 678 out.", or "Under $0.01, …") and "Every count", folded, with each count's name from the code. Before any run: "Nothing yet. My first line comes with my first run." Links "Newer" and "Older" Each run's line links "Follow this run step by step" to its own page: title "One run, step by step", under it "Every step, call and question, in order", then "Each step of this run in the order I took it: every call to your mail, your sheets, my memory and my forks, every call to Claude, and every question for you. Counts and IDs only, never what an email or a sheet said." and "Back to my diary", then its lines numbered in order: "A step of my run" ("Reading your mail.", or "Settling how last month ended." on a morning a month is settled, or "Reviewing my week." on a Monday), "A tool call" ("gmail_fetch_emails: answered 200, 3,072 bytes back, 140 ms.", or "hand_in, on a fork, step 2."), "A call to Claude" ("Step 2, stopped for tool_use, 1 tool call, 830 ms.") and "A question for you" ("nudge."), each "started", "asked", "answered" or "dropped" where it applies, a call that was refused as "refused", and a step or a call without what started it ("7:00 AM · A tool call: done."), which the run's own line says. Tool, stop and kind names are the code's, as under "Every count" Under "Every count", a line's IDs as "IDs". A line that ended for a reason says why under its summary, marked by a rule at its side, each with "Safety rule {7}: {its name in safety.md}." after it where one applies (`fleur.DIARY_WHY`, `diary_why`): on a yes, "You said yes to this exact change: its fingerprint is the last ID under Every count. Nothing is written unless your sheet still matches it."; from the worker, "Your sheet still held what you said yes to, cell for cell, so I wrote it.", "I put back what each cell held, apart from any you had changed since.", "What you said yes to had changed since you saw it, so nothing was written.", "A cell held a formula, which I never write over, so nothing was written.", "That yes had been used already, so nothing was written.", "That yes was more than a day old, so nothing was written.", "You had answered it already, so nothing changed.", "That change wasn't stopped halfway, so there was nothing to finish.", "That change was never applied, so there was nothing to undo.", "I couldn't read your plan tab, so I changed nothing.", "I stopped on an error partway, so the rest waits for you to finish or undo.", "A cell didn't come back as I wrote it, so I stopped there.", "A cell didn't come back as it was, so I stopped there.", or "It stopped on {mail_error}, so I changed nothing more."; for a call, "Fly's list for that connector doesn't hold this call, so Fly refused it.", "The Sprite that asked lacks the label that connector needs, so Fly refused it.", "The call's path tried to step around Fly's list, so Fly refused it.", "The service itself said no.", "Today's calls to your email and sheets were used, so I didn't send it.", "Today's calls to the receipts you forward me were used, so I didn't send it.", "Today's calls to my memory were used, so I didn't send it and went on without it." or "Plain code refused what I handed in, so nothing of it was kept."; for a form, "It didn't come from my own page, so nothing changed.", "It wasn't one of my forms as my page sends it, so nothing changed." or "Its page was open too long, or it was sent twice, so nothing changed."; for a run, "You paused me, so I did no more.", "Held back by {each limit, as on the limits page}.", "I didn't read an email that held a one-time code or a password reset.", "I didn't read an email that held a full card or account number.", "Another job held my log, so I didn't start." or "I haven't been told where to start reading your email, so I didn't start." New lines in the diary: "Your yes" and "Your not now" ("A change of 1 cell."), "Applying your yes" and "Finishing a change" ("1 of 1 cell written."), "Undoing a change" ("1 of 1 cell put back, 0 left as you made them."), "Undoing a day of my log" ("2 writes: 3 rows cleared, 0 left as you made them."), and "Something I refused" ("The call sheets_batch_get." or "The form changes_approve."), each refused as "refused", a refused form as "sent to my site". The diary links "Only what you approved and what I refused" to the proof's page: title "What you approved and what I refused", under it "Each yes and not now, and each refusal, with why", then "Every yes and not now you gave on my changes page and what I did with each, every call and form that I or Fly refused, and every run a limit or your pause held back, each with why and the safety rule behind it. Counts and IDs only, never what an email or a sheet said.", "I keep at most 50 refused forms a day in my diary, so one flood of them can't bury the rest." and "Back to my diary"; before any: "Nothing yet: no yes, no not now, and nothing refused." |
| The limits page (`fleur.LIMITS_*`, `limits_*`) | Title "My limits", under it "What I may spend and call, and my pause". Under "My pause": "I'm working. Each morning at 7:00 I read your new receipts, log them and look ahead." with the button "Pause me", or "I'm paused. You paused me {from this page / with a command on my Sprite} on {Dec 28} at {9:30 AM}." with "Turn me back on"; then "Paused, my 7:00 run reads no email, logs nothing, calls nothing and spends nothing until you turn me back on. A run already going stops before its next step. My 8 AM note still comes, to say I'm paused." and "Pausing stops only what I do on my own. Your changes page still works: a yes you give is applied, and an undo still undoes." After a press: "Paused. My next run does nothing until you turn me back on.", "I'm working again, from my next run at 7:00." or "It was already so, so nothing changed." Under "Today, so far": "Thinking today: {$0.05} of my {$5.00} a day.", "Thinking in the last hour: {$0.05} of my {$4.00} an hour.", "Calls to your email and sheets today: {12} of {300}." and "Calls to my memory today: {4} of {300}.", and on a day it called the inbox you forward receipts to, "Calls to the receipts you forward me today: {6} of {300}.", then "A task on a fork starts only when both leave room for the most it may cost. Otherwise it waits for my next run." and "A new day starts at midnight in Manila. What you ask on my changes page counts here too, but a limit never stops it, so an undo always works." Then where the numbers come from: "These were last set on my Sprite on {Dec 29} at {11:20 AM}. A change there counts from my next call, with no restart.", "These are the limits I started with. A change to them on my Sprite counts from my next call, with no restart." or, when the file on its Sprite isn't one it trusts, "My Sprite's file of limits isn't one I can trust, so these are the limits I started with." Under "When a limit last stopped me", up to five runs: "My run on {Dec 28} at {7:00 AM} was held back by {your pause / my daily limit on what I may spend thinking / my hourly limit on what I may spend thinking / my daily limit on calls to your email and sheets / my daily limit on calls to my memory, so I went on without it / my daily limit on calls to the receipts you forward me}", a dream or a map adding ", before dreaming" or ", before mapping your sheet", with "See that run step by step"; or "No limit or pause has stopped a run of mine yet." In the diary, a turn of the switch is "My pause" or "Back to work", with "From my site." or "From a command on my Sprite." The form refusals are the memory page's |
| Its weekly self-review (`fleur.review_*`, printed by `review show`) | Each issue in one sentence of counted numbers, a shop and its lines quoted as the sheet has them: "I put "GrabMart" on "Eating out" and you moved it to "Groceries", twice: once after you had shown me.", "The call gmail_fetch_emails to Gmail failed 3 times, in 2 runs.", "A receipt task on a fork stopped twice for fault_too_slow, in 2 runs." or "My daily run couldn't finish, for mail_error, on 2 mornings." Then "Fix: " and its one fix: "Put every receipt from "GrabMart" on "Groceries", however its name is written: spaces, dots, dashes and capitals aside.", "Check that its connector still allows gmail_fetch_emails, and that its account is still signed in.", "Look at those runs in my diary, step by step, and tell me which of the task's limits to change." or "Look at those mornings in my diary, step by step: each run's page shows where it stopped." Answered: "Accepted. From the next receipt, that shop goes on that line. To take it back: review undo, with its ID.", "Accepted. This one changes nothing by itself: it is yours to look at. I won't raise it again for four weeks.", "Declined. I won't raise it again for four weeks.", "Taken back. That shop is read as before." or "Nothing to take back with that ID." No jokes |
| The budget page (`fleur.BUDGET_*`, `budget_*`) | Title "Your budget", under it "This month, as I last counted it". The month in one sentence: "{Month} is in budget so far.", "{Month} is over budget on {n} lines." ("…, and on spending with no line", or "on spending with no line" alone), or, when a cell couldn't be read, "I can't tell whether this month is in budget: part of your sheet couldn't be read, so I counted nothing." Then "I counted {Month} on {Dec 28} at {7:03 AM}, from your sheet as it was then. A change you made since shows after my next run." The table's headings "Line", "A month", "Spent", "Left", a line over showing "₱{n} over", the row "No line", and "Your lines take ₱{n} a month of your ₱{n} pay." (", ₱{n} more than it" when they take more). Before any count: "I haven't counted a month yet. I count this month each morning at 7:00, from your sheet." A month never counted: "I have no count for that month." Each line's name is the owner's, shown as text beside these |
| A clash to settle | "These two say different things. I'm using the newer one until you choose." Buttons "Keep this one" and "Use this one instead". When the other is gone: "I set this note aside because it said something different from another note, which is gone now." with "Use it again" and "Forget it" |
| Forget a note | "Forget this note? I stop using it now, and it leaves my search at my next run. Reading your planner again won't bring it back." Buttons "Forget it" and "Keep it" |
| After a change | "Forgotten. I've stopped using it, and it leaves my search at my next run, at 7:00." · "Settled. I'm using the note you chose, and I've forgotten the other." · "Settled. I've forgotten that note, and I keep using the other." · "That note changed after you opened the page, so nothing changed. Here is how it is now." |
| A form refused | "This didn't come from my page, so nothing changed." · "This page was open too long, or was sent twice, so nothing changed. Please try again." |
| Signed out in the panel | "Sign in on Fleur's page to see your list." Buttons "Open my page" and "Try again" |
| The panel can't reach its site | "I couldn't reach my page just now. Try again in a minute." |
| The add-on's setup | "Paste the address of my private site on Fly. Chrome asks you once to let this add-on reach it, and no other site." Then "I keep this address and when each 8 AM note came, here in Chrome. Never the note." A wrong address: "That isn't a Fly Sprite address. It looks like https://name.sprites.app" |
| The add-on's panel page (`/panel`) | The note, then "My pages", a link to each, and "Each opens in a new tab." At the foot of the panel: "Next note {day} 8:00 AM" and "Change address" |
| The changes page (`fleur.CHANGES_*`, `change_*`, `log_day`, `undo_day_ask`) | Title "Changes to your sheet", under it "Nothing changes until you say yes". A change waiting: "One change to your budget. Nothing moves until you say so.", then each line as "From {3,000} to {₱4,500} a month:", the amount before as the sheet shows it, with the line's name beside it as a quote, then the button "Yes, change {n} lines" ("Yes, change 1 line"), "Not now" and "You can undo it here afterwards." With none: "No change to your plan is waiting for you." After a yes the sheet couldn't be read for: "I couldn't read your sheet when you said yes, so nothing changed. Say yes again when you like." Under "Changes you answered": "I'm making this change now. This page shows it once it's done." (or "I'm working on…"), "Changed {n} lines on {Dec 28}. You can undo it here." with "Undo", "This stopped after {n} of {total} lines. You can finish it or undo it." with "Finish it" and "Undo", "Put back as it was: {n} of {total} lines." with " 1 you changed since, so I left it as you made it." when one was, "You said not now on {Dec 28}, so nothing changed.", and each refusal: "This change no longer fits your sheet, so nothing was changed. A cell or a line changed after I proposed it.", "One of these cells is worked out by a formula now, so nothing was changed.", "This approval is more than 24 hours old, so nothing was changed.", "This approval was already used, so nothing more was changed.", "I couldn't find your plan in your sheet, so nothing was changed." or "This change was refused, so nothing was changed." Under "What I logged, by day": "Each day's rows in my tab of your sheet. Undoing a day clears only the rows I wrote that day.", each day as "{Dec 28}: {n} rows I logged." with "Undo this day's logging", or "I haven't logged anything in the last 7 days." Asking once more: "This clears the {n} rows I logged on {Dec 28} from my tab of your sheet, and nothing else. A row you changed since stays as you made it. I won't log those receipts again." Buttons "Undo this day's logging" and "Keep it". After: "Thank you. I'm making the change now, and this page shows it once it's done.", "I left your plan as it is.", "I'm finishing the change now.", "I'm putting the change back now.", "I'm clearing that day's rows now." or "That change had already moved on, so nothing changed. Here is how it stands now.", with "Back to changes" and the memory page's two refusals. Each line's name is the owner's, shown as text |

**In Gmail:** nothing is ever written there. Its email is read-only (Pim, Dec 27).

## Limits on the fun

- Santa's list is the theme, never a reason to hide a fact. "Naughty" is the pile, not a judgement of a sender: a friend's letter on that page
  says "older than a year", not "naughty".
- Every joke is dry enough to read twice, and at most one is on a screen.
- Anything a patch, a stamp or a mood says is also written in words nearby, and the table behind it is one click away.
- "Keep Fleur still" is always in reach, and nothing moves for anyone who asked their computer for less motion.
