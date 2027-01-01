"""Inner folders never import outer ones, and the public site and the rehearsal can't reach a real mailbox."""

import ast
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "hindsent"
MAY_IMPORT = {
    "core": {"core"},
    "domain": {"core", "domain"},
    "infrastructure": {"core", "domain", "infrastructure"},
    "services": {"core", "domain", "infrastructure", "services"},
}
# Named here before they exist, so the rule is already waiting for them.
OUTSIDE = {
    f"hindsent.infrastructure.{name}"
    for name in ("mail", "memory", "attic", "sprites", "db.owner", "db.migrate")
}
# Ways to the owner's database that an import rule can't see: its place by name, and imports made while running.
OWNER_WAYS = ("owner_db", "importlib", "import_module", "__import__")

# The one way to change a mailbox, adding invented mail to the demo account, has one owner. Writing to her log has
# three: the log's own code, and the daily run and the worker, which hand it on.
ONE_USER = {"DemoLoader": "hindsent.services.load_demo"}
FEW_USERS = {
    "LogWriter": {"hindsent.services.logbook", "hindsent.services.wake", "hindsent.services.worker"},
    # writing an approved change to the plan: the code that applies it, and the worker that hands it on
    "PlanWriter": {"hindsent.services.apply", "hindsent.services.worker"},
    # writing an edit card the owner approved in the chat: the code that writes it, and the worker that hands it on
    "SheetEditor": {"hindsent.services.edit_apply", "hindsent.services.worker"},
}
# Fleur's mail is read-only (Pim, Dec 27). The inbox cleaner's ways to change mail are gone, and stay gone everywhere
GONE = ("MailApplier", "put_back", "put_back_in_inbox", "add_labels", "labels_now")
MAIL, MODEL, MEMORY = (
    "hindsent.infrastructure.mail",
    "hindsent.infrastructure.model",
    "hindsent.infrastructure.memory",
)
# Modules that may call Fly's gateway, and services that must never load the code that applies an approved change
GATEWAY_USERS = {MAIL, MODEL, MEMORY, "hindsent.infrastructure.attic"}
# the public front door on the Sprite fleur may name one internal address: the public site's, never a connector's
FRONT, FRONT_TARGET = "hindsent.services.front", "public--hindsent-main.sprite.internal"
NEVER_APPLY = (
    "hindsent.services.wake", "hindsent.services.public", "hindsent.services.rehearsal", "hindsent.services.owner",
    "hindsent.services.chat",
)  # fmt: skip


def name_of(path: Path, root: Path) -> str:
    parts = path.relative_to(root).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def imports(path: Path, root: Path) -> set[str]:
    """Every module a file imports from this repo, at the top or inside a function."""
    package = name_of(path, root).split(".")
    if path.name != "__init__.py":
        package = package[:-1]
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else []
            module = ".".join([*base, *([node.module] if node.module else [])])
            found |= {module, *(f"{module}.{a.name}" for a in node.names)}
    return {f for f in found if f.split(".")[0] in ("hindsent", "practice")}


def graph(app: Path) -> dict[str, set[str]]:
    return {name_of(p, app.parent): imports(p, app.parent) for p in app.rglob("*.py")}


GRAPH = graph(APP)


def reach(start: str, graph: dict[str, set[str]]) -> set[str]:
    """Everything that loads with `start`. Importing a.b.c also runs a/__init__.py and a/b/__init__.py."""
    seen, waiting = set(), [start]
    while waiting:
        module = waiting.pop()
        if module not in seen:
            seen.add(module)
            waiting += graph.get(module, ())
            if "." in module:
                waiting.append(module.rpartition(".")[0])
    return seen


def forbidden(start: str, graph: dict[str, set[str]]) -> set[str]:
    return {r for r in reach(start, graph) for o in OUTSIDE if r == o or r.startswith(o + ".")}


def mentions(path: Path) -> set[str]:
    """Every name a file uses or imports, and every piece of text in it."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        match node:
            case ast.Name(id=name) | ast.Attribute(attr=name) | ast.alias(name=name):
                found.add(name)
            case ast.ImportFrom(module=str(name)):
                found.add(name.split(".")[0])
            case ast.Constant(value=str(text)):
                found.add(text)
    return found


def misused(app: Path) -> list[tuple[str, str]]:
    """Files that use a mail power that isn't theirs, or that talk to the mail service or to Claude themselves, and
    code loaded by the public site or the rehearsal that names the owner's database or imports while it runs."""
    bad, links = [], graph(app)
    near = reach("hindsent.services.public", links) | reach("hindsent.services.rehearsal", links)
    for path in app.rglob("*.py"):
        module, found = name_of(path, app.parent), mentions(path)
        if module in near and any(n.split(".")[0] in OWNER_WAYS or "owner.db" in n for n in found):
            bad.append((module, "a way to owner.db"))
        bad += [(module, name) for name in GONE if name in found]
        if module == MAIL:  # it may define the powers, but never hand one out
            bad += [(module, name) for name in ONE_USER if name in found]
            continue
        bad += [(module, name) for name, owner in ONE_USER.items() if name in found and module != owner]
        bad += [
            (module, name) for name, owners in FEW_USERS.items() if name in found and module not in owners
        ]
        bad += [
            (module, text)
            for text in found
            if "GMAIL_" in text or "GOOGLESHEETS_" in text or "gateway/custom_api" in text
        ]
        bad += [(module, name) for name in ("_modify", "_call") if name in found]
        if module != MODEL:
            bad += [(module, name) for name in found if name.split(".")[0] == "anthropic"]
        if module != MEMORY:  # Pinecone's calls, by their addresses
            bad += [
                (module, text)
                for text in found
                if "records/namespaces" in text or "vectors/" in text or "/documents/" in text
            ]
        if module not in GATEWAY_USERS:
            bad += [
                (module, text)
                for text in found
                if "sprite.internal" in text and not (module == FRONT and text == FRONT_TARGET)
            ]
    writers = ("hindsent.services.apply", "hindsent.services.edit_apply")
    return bad + [(w, "a writer of a yes") for w in NEVER_APPLY if any(x in reach(w, links) for x in writers)]


class Layers(unittest.TestCase):
    def test_each_mail_power_has_one_user(self):
        self.assertEqual(misused(APP), [])

    def test_it_would_notice_a_borrowed_mail_power(self):
        for where, line in {
            "services/worker.py": "from hindsent.infrastructure.mail import MailApplier",
            "services/wake.py": "from hindsent.infrastructure import mail\nmail.MailApplier",
            "services/apply.py": "from hindsent.infrastructure.mail import DemoLoader as D",
            "services/owner.py": "action = 'GMAIL_SEND_EMAIL'",
            "services/owner.py ": "action = 'GOOGLESHEETS_VALUES_UPDATE'",
            "services/public.py   ": "from hindsent.infrastructure.mail import LogWriter",
            "services/apply.py ": "from hindsent.infrastructure import mail\nmail.LogWriter",
            "services/undo.py": "client._modify(ids)",
            "services/wake.py   ": "client.put_back(saved)",
            "services/page.py": "client._call('x', {})",
            "infrastructure/other.py": "url = f'http://sprite.internal/v1/{x}'",
            "services/front.py": "TARGET = 'composio--gateway.sprite.internal'",
            "services/memory.py": "path = f'records/namespaces/{ns}/upsert'",
            "services/wake.py    ": "send('vectors/delete', b'{}')",
            "services/dreaming.py": "send(f'namespaces/{ns}/documents/delete', 'application/json', b'{}')",
            "services/rehearsal.py": "from anthropic import Anthropic",
            "services/rehearsal.py ": "import anthropic.types as t",
            "services/wake.py ": "from hindsent.services import apply",
            "services/owner.py  ": "from hindsent.services import worker",
            "services/wake.py     ": "from hindsent.infrastructure.mail import PlanWriter",
            "services/wake.py  ": "import hindsent.services.apply",
            "infrastructure/mail.py": "def applier(): return MailApplier",
            "services/public.py": "def owner(settings): return open_db(settings.owner_db)",
            "core/settings.py": "def owner(s): return s.owner_db",
            "services/public.py ": "def owner(c): return open_db(c.data_dir / 'owner' / 'owner.db')",
            "infrastructure/db/engine.py": "import importlib",
            "services/public.py  ": "from importlib import import_module as load",
            "services/rehearsal.py  ": "def later(): return __import__('hindsent.infrastructure.db.owner')",
        }.items():
            with self.subTest(where), tempfile.TemporaryDirectory() as folder:
                app = Path(folder) / "hindsent"
                shutil.copytree(APP, app, ignore=shutil.ignore_patterns("__pycache__"))
                (app / "services/apply.py").touch()
                with (app / where.strip()).open("a") as file:
                    file.write("\n" + line + "\n")
                self.assertEqual(len(misused(app)), 1)

    def test_inner_never_imports_outer(self):
        for module, found in GRAPH.items():
            layer = module.split(".")[1] if "." in module else ""
            for other in found:
                parts = other.split(".")
                self.assertNotEqual(parts[0], "practice", f"{module} imports the answers' code")
                if layer and len(parts) > 1:
                    self.assertIn(parts[1], MAY_IMPORT[layer], f"{module} imports {other}")

    def test_public_and_rehearsal_cannot_reach_the_mailbox_or_the_owners_data(self):
        self.assertIn(
            "hindsent.infrastructure.db.practice.repository", reach("hindsent.services.public", GRAPH)
        )
        for service in ("public", "rehearsal"):  # the rehearsal is covered from the day its file appears
            self.assertEqual(forbidden(f"hindsent.services.{service}", GRAPH), set(), service)

    def test_only_the_worker_applies_a_yes(self):
        """Her site writes a job and nothing else; the daily run never loads the code that applies a change; only the
        worker does (build plan, Phase 8, task 3)."""
        users = {
            m for m, found in GRAPH.items() if any(f.startswith("hindsent.services.apply") for f in found)
        }
        self.assertEqual(users, {"hindsent.services.worker"})
        editors = {
            m
            for m, found in GRAPH.items()
            if any(f.startswith("hindsent.services.edit_apply") for f in found)
        }
        self.assertEqual(editors, {"hindsent.services.worker"})
        for service in NEVER_APPLY:
            self.assertNotIn("hindsent.services.apply", reach(service, GRAPH), service)
            self.assertNotIn("hindsent.services.edit_apply", reach(service, GRAPH), service)
            self.assertNotIn("hindsent.services.worker", reach(service, GRAPH), service)

    def test_the_owners_site_reaches_no_mail_model_fork_push_or_index(self):
        """Her site on the main Sprite reads her own tables and nothing else; only the 8:00 sender signs a push, and a
        note forgotten on the memory page leaves Pinecone at the next sync, never from the site."""
        cut = ("mail", "model", "sprites", "attic", "push", "memory")
        loaded = reach("hindsent.services.owner", GRAPH)
        self.assertIn("hindsent.infrastructure.db.owner.repository", loaded)
        self.assertEqual({m for m in loaded if m.split(".")[-1] in cut and ".infrastructure." in m}, set())
        users = {m for m, found in GRAPH.items() if "hindsent.infrastructure.push" in found}
        self.assertEqual(users, {"hindsent.services.note"})
        for line in (
            "from hindsent.infrastructure import push",
            "from hindsent.infrastructure.model import ask",
            "from hindsent.infrastructure.memory import Memory",
        ):
            with self.subTest(line=line), tempfile.TemporaryDirectory() as folder:
                app = Path(folder) / "hindsent"
                shutil.copytree(APP, app, ignore=shutil.ignore_patterns("__pycache__"))
                with (app / "services/owner.py").open("a") as file:
                    file.write("\n" + line + "\n")
                found = reach("hindsent.services.owner", graph(app))
                self.assertTrue({m for m in found if m.split(".")[-1] in cut and ".infrastructure." in m})

    def test_it_would_notice(self):
        """Each way in is tried on a copy of the app that has a mail module."""
        for where, line in (
            ("services/public.py", "from hindsent.infrastructure import mail"),
            ("services/rehearsal.py", "from hindsent.infrastructure.mail import trash"),
            ("infrastructure/__init__.py", "from . import mail"),
            ("infrastructure/db/engine.py", "def later():\n    from .. import mail"),
            ("services/public.py", "from hindsent.infrastructure.db.owner.repository import Diary"),
            ("services/rehearsal.py", "from hindsent.infrastructure.db import owner"),
            ("infrastructure/db/practice/repository.py", "from ..owner import tables"),
            ("services/public.py", "from hindsent.infrastructure.db.migrate import upgrade"),
        ):
            with self.subTest(where=where, line=line), tempfile.TemporaryDirectory() as folder:
                app = Path(folder) / "hindsent"
                shutil.copytree(APP, app, ignore=shutil.ignore_patterns("__pycache__"))
                (app / "infrastructure/mail.py").touch()
                with (app / where).open("a") as file:
                    file.write("\n" + line + "\n")
                service = "rehearsal" if "rehearsal" in where else "public"
                self.assertTrue(forbidden(f"hindsent.services.{service}", graph(app)))


if __name__ == "__main__":
    unittest.main()
