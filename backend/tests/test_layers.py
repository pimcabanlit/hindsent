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


class Layers(unittest.TestCase):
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
