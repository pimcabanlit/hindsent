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
OUTSIDE = {f"hindsent.infrastructure.{name}" for name in ("mail", "attic", "sprites")}

# Each way to change a mailbox has one owner. Also named before they exist.
ONE_USER = {"MailApplier": "hindsent.services.apply", "DemoLoader": "hindsent.services.load_demo"}
MAIL, MODEL = "hindsent.infrastructure.mail", "hindsent.infrastructure.model"
# Modules that may call Fly's gateway, and services that must never load the code that trashes
GATEWAY_USERS = {MAIL, MODEL, "hindsent.infrastructure.attic"}
NEVER_APPLY = ("hindsent.services.wake", "hindsent.services.public", "hindsent.services.rehearsal")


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
    """Files that use a mail power that isn't theirs, or that talk to the mail service or to Claude themselves."""
    bad = []
    for path in app.rglob("*.py"):
        module, found = name_of(path, app.parent), mentions(path)
        if module == MAIL:  # it may define the powers, but never hand one out
            bad += [(module, name) for name in ONE_USER if name in found]
            continue
        bad += [(module, name) for name, owner in ONE_USER.items() if name in found and module != owner]
        bad += [(module, text) for text in found if "GMAIL_" in text or "gateway/custom_api" in text]
        bad += [(module, name) for name in ("_modify", "_call") if name in found]
        if module != MODEL:
            bad += [(module, name) for name in found if name.split(".")[0] == "anthropic"]
        if module not in GATEWAY_USERS:
            bad += [(module, text) for text in found if "sprite.internal" in text]
    links = graph(app)
    return bad + [(w, "services.apply") for w in NEVER_APPLY if "hindsent.services.apply" in reach(w, links)]


class Layers(unittest.TestCase):
    def test_each_mail_power_has_one_user(self):
        self.assertEqual(misused(APP), [])

    def test_it_would_notice_a_borrowed_mail_power(self):
        for where, line in {
            "services/worker.py": "from hindsent.infrastructure.mail import MailApplier",
            "services/wake.py": "from hindsent.infrastructure import mail\nmail.MailApplier",
            "services/apply.py": "from hindsent.infrastructure.mail import DemoLoader as D",
            "services/owner.py": "action = 'GMAIL_SEND_EMAIL'",
            "services/undo.py": "client._modify(ids)",
            "services/page.py": "client._call('x', {})",
            "infrastructure/other.py": "url = f'http://sprite.internal/v1/{x}'",
            "services/rehearsal.py": "from anthropic import Anthropic",
            "services/rehearsal.py ": "import anthropic.types as t",
            "services/wake.py ": "from hindsent.services import apply",
            "services/wake.py  ": "import hindsent.services.apply",
            "infrastructure/mail.py": "def applier(): return MailApplier",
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

    def test_public_and_rehearsal_cannot_reach_the_mailbox(self):
        self.assertIn(
            "hindsent.infrastructure.db.practice.repository", reach("hindsent.services.public", GRAPH)
        )
        for service in ("public", "rehearsal"):  # the rehearsal is covered from the day its file appears
            self.assertEqual(forbidden(f"hindsent.services.{service}", GRAPH), set(), service)

    def test_it_would_notice(self):
        """Each way in is tried on a copy of the app that has a mail module."""
        for where, line in {
            "services/public.py": "from hindsent.infrastructure import mail",
            "services/rehearsal.py": "from hindsent.infrastructure.mail import trash",
            "infrastructure/__init__.py": "from . import mail",
            "infrastructure/db/engine.py": "def later():\n    from .. import mail",
        }.items():
            with self.subTest(where), tempfile.TemporaryDirectory() as folder:
                app = Path(folder) / "hindsent"
                shutil.copytree(APP, app, ignore=shutil.ignore_patterns("__pycache__"))
                (app / "infrastructure/mail.py").touch()
                with (app / where).open("a") as file:
                    file.write("\n" + line + "\n")
                service = "rehearsal" if "rehearsal" in where else "public"
                self.assertTrue(forbidden(f"hindsent.services.{service}", graph(app)))


if __name__ == "__main__":
    unittest.main()
