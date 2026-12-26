"""Inner folders never import outer ones, and the public site can't reach the code that touches a real mailbox."""

import ast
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


def name_of(path: Path) -> str:
    parts = path.relative_to(ROOT).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def imports(path: Path) -> set[str]:
    """Every module a file imports from this repo, at the top or inside a function."""
    package = name_of(path).split(".")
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


GRAPH = {name_of(p): imports(p) for p in APP.rglob("*.py")}


def reach(start: str) -> set[str]:
    seen, waiting = set(), [start]
    while waiting:
        module = waiting.pop()
        if module not in seen:
            seen.add(module)
            waiting += GRAPH.get(module, ())
    return seen


class Layers(unittest.TestCase):
    def test_inner_never_imports_outer(self):
        for module, found in GRAPH.items():
            layer = module.split(".")[1] if "." in module else ""
            for other in found:
                parts = other.split(".")
                self.assertNotEqual(parts[0], "practice", f"{module} imports the answers' code")
                if layer and len(parts) > 1:
                    self.assertIn(parts[1], MAY_IMPORT[layer], f"{module} imports {other}")

    def test_public_cannot_reach_the_mailbox(self):
        reached = reach("hindsent.services.public")
        self.assertIn("hindsent.infrastructure.db.practice.repository", reached)
        self.assertEqual({r for r in reached for o in OUTSIDE if r == o or r.startswith(o + ".")}, set())


if __name__ == "__main__":
    unittest.main()
