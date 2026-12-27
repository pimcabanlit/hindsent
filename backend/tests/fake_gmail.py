"""Stands in for Composio and Gmail. The answers copy the shapes that the real ones gave on Dec 26, 2026, on
invented messages in the demo mailbox, with their long IDs shortened."""

import base64
import json
from email import message_from_bytes, policy
from email.utils import parsedate_to_datetime

NOT_FOUND = '{\n  "error": {\n    "code": 404,\n    "message": "Requested entity was not found."\n  }\n}\n'
SKIPPED = (
    "Batch modify request accepted for {} message(s). Note: Gmail does not confirm per-message status. "
    "If any message IDs were invalid, they were silently skipped."
)


def ok(data):
    return 200, {}, json.dumps({"data": data, "successful": True, "error": None, "log_id": "log_1"}).encode()


def failed(code, message):
    """Composio answers 200 and puts Gmail's code inside."""
    data = {"http_error": f"{code} Client Error", "message": message, "status_code": code}
    return 200, {}, json.dumps({"data": data, "successful": False, "error": message}).encode()


FLY_REFUSES = (403, {}, b"endpoint is not in allowed list")
TOO_FAST = (429, {"x-ratelimit-reset": "50"}, b'{"error": "rate limit"}')


class FakeGmail:
    def __init__(self, address="demo@example.com"):
        self.address = address
        self.mail: dict[str, dict] = {}
        self.labels = {
            "INBOX": "INBOX",
            "TRASH": "TRASH",
            "UNREAD": "UNREAD",
            "STARRED": "STARRED",
            "SPAM": "SPAM",
        }
        self.labels |= {
            f"CATEGORY_{c}": f"CATEGORY_{c}"
            for c in ("PERSONAL", "PROMOTIONS", "UPDATES", "SOCIAL", "FORUMS")
        }
        self.unloadable: set[str] = set()  # left out of a page without a word, as Composio does
        self.next: list = []  # answers to give before the normal ones
        self.asked: list[tuple[str, dict]] = []
        self.slept: list[float] = []

    def send(self, action, body):
        body = json.loads(body)
        assert set(body) == {"connected_account_id", "user_id", "arguments"}
        self.asked.append((action, body["arguments"]))
        if self.next:
            answer = self.next.pop(0)
            if isinstance(answer, Exception):
                raise answer
            if answer is not None:
                return answer
        return getattr(self, action)(body["arguments"])

    def actions(self):
        return [a for a, _ in self.asked]

    def add(self, raw_email: bytes, *labels):
        number = f"{len(self.mail) + 1:016x}"
        mail = message_from_bytes(raw_email, policy=policy.default)
        when = parsedate_to_datetime(mail["Date"])
        self.mail[number] = {"mail": mail, "labels": set(labels), "when": when}
        return number

    # The actions

    def GMAIL_GET_PROFILE(self, _):
        return ok({"emailAddress": self.address, "messagesTotal": len(self.mail), "historyId": "2101"})

    def GMAIL_LIST_LABELS(self, _):
        return ok({"labels": [{"id": i, "name": n, "type": "user"} for i, n in self.labels.items()]})

    def GMAIL_CREATE_LABEL(self, a):
        for number, name in self.labels.items():
            if name == a["label_name"]:
                return ok({"id": number, "name": name})
        self.labels[f"Label_{len(self.labels)}"] = a["label_name"]
        return self.GMAIL_CREATE_LABEL(a)

    def GMAIL_INSERT_MESSAGE(self, a):
        assert a["internalDateSource"] == "dateHeader"
        number = self.add(base64.urlsafe_b64decode(a["raw"]))
        return ok({"id": number, "threadId": number})

    def GMAIL_FETCH_EMAILS(self, a):
        size = a["max_results"]
        assert 1 <= size <= 500
        assert set(a) <= {
            "query", "max_results", "page_token", "ids_only", "include_payload", "include_spam_trash",
        }  # fmt: skip
        query = a.get("query", "").split()
        assert all(q == "-in:drafts" or q.startswith("after:") for q in query)
        after = max((int(q.removeprefix("after:")) for q in query if q.startswith("after:")), default=0)
        hidden = set() if a.get("include_spam_trash") else {"TRASH", "SPAM"}
        hidden |= {"DRAFT"} if "-in:drafts" in query else set()
        ids = [
            i
            for i, m in sorted(self.mail.items(), key=lambda x: x[1]["when"], reverse=True)
            if m["when"].timestamp() > after and not hidden & m["labels"]
        ]
        start = int(a.get("page_token") or 0)
        page, more = ids[start : start + size], start + size < len(ids)
        if a.get("ids_only"):
            found = [{"messageId": i, "threadId": i, "display_url": "x"} for i in page]
        else:
            found = [self.full(i, a["include_payload"]) for i in page if i not in self.unloadable]
        data = {
            "messages": found,
            "nextPageToken": str(start + size) if more else "",
            "resultSizeEstimate": 201,
        }
        return ok(data)

    def GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID(self, a):
        number = a["message_id"]
        if number not in self.mail:
            return failed(404, NOT_FOUND)
        if a["format"] == "minimal":
            labels = sorted(self.mail[number]["labels"])
            return ok({"display_url": "x", "labelIds": labels, "messageId": number, "threadId": number})
        return ok(self.full(number, True))

    def GMAIL_BATCH_MODIFY_MESSAGES(self, a):
        add, remove = set(a.get("addLabelIds", ())), set(a.get("removeLabelIds", ()))
        assert a["messageIds"] and (add or remove)
        if (add | remove) - self.labels.keys():
            return failed(400, '{"error": {"code": 400, "message": "labelId not found"}}')
        for number in a["messageIds"]:
            if number in self.mail:
                kept = self.mail[number]["labels"]
                # Seen for real: Inbox and Trash push each other out, and leaving Trash doesn't bring Inbox back
                kept -= {"INBOX"} if "TRASH" in add else set()
                kept -= {"TRASH"} if "INBOX" in add else set()
                self.mail[number]["labels"] = (kept | add) - remove
        return ok({"display_url": "x", "message": SKIPPED.format(len(a["messageIds"])), "success": True})

    def full(self, number, payload):
        mail = self.mail[number]["mail"]
        files = [p for p in mail.walk() if p.get_filename()]
        found = {
            "attachmentList": [
                {"attachmentId": "A", "filename": p.get_filename(), "mimeType": p.get_content_type()}
                for p in files
            ],
            "display_url": "x",
            "labelIds": sorted(self.mail[number]["labels"]),
            "messageId": number,
            "messageText": "not used",
            "messageTimestamp": self.mail[number]["when"].astimezone().isoformat(),
            "sender": str(mail["From"]),
            "subject": str(mail["Subject"]),
            "threadId": number,
            "to": str(mail["To"]),
        }
        return found | ({"payload": self.part(mail)} if payload else {})

    def part(self, part):
        body = {"size": 0}
        if part.get_filename():
            body = {"attachmentId": "A", "size": 17}
        elif not part.is_multipart():
            words = part.get_payload(decode=True)
            try:  # Gmail turns every alphabet into UTF-8, and leaves the message's own claim as it was
                words = words.decode(part.get_content_charset() or "utf-8").encode()
            except (LookupError, UnicodeError, IndexError):
                pass
            body = {"data": base64.urlsafe_b64encode(words).decode().rstrip("="), "size": len(words)}
        made = {
            "body": body,
            "filename": part.get_filename() or "",
            "headers": [{"name": k, "value": str(v)} for k, v in part.items()],
            "mimeType": part.get_content_type(),
        }
        return made | ({"parts": [self.part(p) for p in part.get_payload()]} if part.is_multipart() else {})
