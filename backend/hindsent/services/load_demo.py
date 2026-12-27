"""Loads invented mail into the demo Gmail: `python -m hindsent.services.load_demo DIR`, on the main Sprite only.

DIR is what `python -m practice.fleur.make` wrote. Only `mail/index.jsonl` and the email files it lists are read, never
the answer key beside them. Each email goes in exactly as written, with its own date, and then into the inbox and its
Gmail category. Nothing is sent. Which emails went in is saved in `DIR/loaded.json` as each one goes, so a stopped run
can carry on without adding any email twice; an email whose insert may or may not have worked stops the run until
someone looks.

`--read-back` then reads the whole mailbox through the mail module, the way Fleur will, and writes
`DIR/read-back.jsonl`: for each email that went in, what the module read (sender, subject, date, category and text).
The mail module's settings come from `HINDSENT_MAIL_*`, or from `--settings FILE` with the same names. One job may make
500 calls (docs/architecture.md, Limits), and set A's load and read-back take 504, so its settings file names its own
`calls_max`, 600.
"""

import argparse
import hashlib
import json
from pathlib import Path

from hindsent.infrastructure.mail import DemoLoader, MailSettings, Refused, sprite_gateway

LABELS = {
    "primary": "CATEGORY_PERSONAL",
    "updates": "CATEGORY_UPDATES",
    "promotions": "CATEGORY_PROMOTIONS",
    "social": "CATEGORY_SOCIAL",
    "forums": "CATEGORY_FORUMS",
}
PENDING = "?"  # saved before an insert, and replaced by Gmail's ID once it worked


class NeedsALook(Exception):
    """An insert may or may not have worked. Look in the mailbox before running again."""


def load(folder: Path, client: DemoLoader) -> dict[str, str]:
    index = [json.loads(line) for line in (folder / "mail" / "index.jsonl").read_text().splitlines()]
    record = folder / "loaded.json"
    loaded: dict[str, str] = json.loads(record.read_text()) if record.exists() else {}
    unsure = sorted(name for name, number in loaded.items() if number == PENDING)
    if unsure:
        raise NeedsALook(f"emails that may or may not have gone in: {len(unsure)}, the first {unsure[0]}")
    for row in index:
        if row["file"] in loaded:
            continue
        raw = (folder / "mail" / row["file"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != row["sha256"]:
            raise ValueError(f"{row['file']} isn't the email the index hashed")
        loaded[row["file"]] = PENDING
        record.write_text(json.dumps(loaded, indent=1))
        try:
            loaded[row["file"]] = client.insert_raw(raw)
        except (
            Refused,
            ValueError,
        ):  # a clear no: it didn't go in. Anything else may have, so it stays unsure
            del loaded[row["file"]]
            raise
        finally:
            record.write_text(json.dumps(loaded, indent=1))
    for category in sorted({row["category"] for row in index}):
        ids = [loaded[row["file"]] for row in index if row["category"] == category]
        client.add_labels(ids, ["INBOX", LABELS[category]])
    return loaded


def read_back(folder: Path, client: DemoLoader) -> tuple[list[dict], list[str]]:
    """What the mail module reads for each email that went in, and the IDs of any it couldn't read."""
    loaded = json.loads((folder / "loaded.json").read_text())
    file_of = {number: name for name, number in loaded.items()}
    copy = client.copy()
    rows = []
    for live in copy.messages:
        m = live.message
        if m.id in file_of:
            rows.append(
                {
                    "file": file_of[m.id],
                    "id": m.id,
                    "from": m.sender.address,
                    "name": m.sender.name,
                    "subject": m.subject,
                    "received_at": m.received_at.isoformat(),
                    "category": m.category,
                    "text": m.text,
                    "attachments": [a.name for a in m.attachments],
                }
            )
    rows.sort(key=lambda r: r["file"])
    return rows, [number for number in copy.unreadable if number in file_of]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--settings", type=Path, help="a JSON file of the mail module's settings")
    parser.add_argument("--read-back", action="store_true", help="read the mailbox back after loading")
    args = parser.parse_args()
    settings = (
        MailSettings(_env_file=None, **json.loads(args.settings.read_text()))
        if args.settings
        else MailSettings()
    )
    client = DemoLoader(settings, sprite_gateway(settings))
    loaded = load(args.folder, client)
    print(f"{len(loaded)} emails in the demo mailbox, {client.calls} calls")
    if args.read_back:
        rows, unreadable = read_back(args.folder, client)
        with (args.folder / "read-back.jsonl").open("w") as out:
            for row in rows:
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"{len(rows)} read back, {len(unreadable)} unreadable, {client.calls} calls in all")


if __name__ == "__main__":
    main()
