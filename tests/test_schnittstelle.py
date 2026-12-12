"""Die Teile der Schnittstelle (api_*.py) holen sich Funktionen des Kerns ueber kern.<name>. Ein Tippfehler
dort faellt erst beim Aufruf auf; dieser Test liest die Dateien und prueft, dass es jeden Namen gibt."""
import ast
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent / "brainmanager"


def top_names(path: Path) -> set[str]:
    names = set()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names |= {n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)}
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names |= {(a.asname or a.name).split(".")[0] for a in node.names}
    return names


PARTS = sorted(PKG.glob("api_*.py"))
KNOWN = {"api": top_names(PKG / "api.py")} | {p.stem: top_names(p) for p in PARTS}


def chains(tree: ast.AST, root: str):
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == root:
            yield node.attr, None
        elif (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute)
              and isinstance(node.value.value, ast.Name) and node.value.value.id == root and node.value.attr in KNOWN):
            yield node.value.attr, node.attr


def test_every_part_is_loaded_by_the_core():
    core = (PKG / "api.py").read_text(encoding="utf-8")
    assert PARTS and all(part.stem in core.split("# ---- Teile der Schnittstelle")[-1] for part in PARTS)


def test_parts_only_use_names_the_core_has():
    missing = []
    for part in PARTS:
        for first, second in chains(ast.parse(part.read_text(encoding="utf-8")), "kern"):
            if first not in KNOWN["api"] or (second and second not in KNOWN[first]):
                missing.append(f"{part.name}: kern.{first}" + (f".{second}" if second else ""))
    assert not missing, missing


def test_core_only_uses_names_the_parts_have():
    tree = ast.parse((PKG / "api.py").read_text(encoding="utf-8"))
    missing = [f"{part.stem}.{name}" for part in PARTS for name, _ in chains(tree, part.stem) if name not in KNOWN[part.stem]]
    assert not missing, missing
