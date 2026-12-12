"""Zieht einen Abschnitt aus brainmanager/api.py in eine eigene Datei (api_<bereich>.py).

    python scripts/teil_auslagern.py api_steuer "# ---- Steuerunterlagen" "# ---- Naechster Abschnitt" "Beschreibung fuer den Kopf der Datei" [name,der,im,kern,bleibt]
    NUR_ZEIGEN=1 python scripts/teil_auslagern.py ...     zeigt nur, was der Abschnitt vom Kern braucht und umgekehrt

Der Abschnitt reicht von der ersten Kopfzeile bis vor die zweite. Was er vom Kern braucht, holt er danach zur Laufzeit
ueber kern.<name>; der Kern, die anderen Teile und die Tests erreichen ihn ueber <modul>.<name>. Danach pruefen:
python scripts/pruefen.py --browser (tests/test_schnittstelle.py und tests/ablauf/routen.py fangen die typischen Fehler).
"""
import ast, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
P = str(ROOT / "brainmanager") + "/"
mod, start_mark, end_mark, doc = sys.argv[1:5]; stay = set(filter(None, (sys.argv[5] if len(sys.argv) > 5 else "").split(",")))
src = open(P + "api.py", encoding="utf-8").read(); lines = src.split("\n")
A = next(i for i, l in enumerate(lines) if l.startswith(start_mark)) + 1          # 1-basiert, erste Zeile des Abschnitts
B = next(i for i, l in enumerate(lines) if l.startswith(end_mark) and i + 1 > A) + 1   # erste Zeile danach
tree = ast.parse(src)
def names_of(node):
    if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)): return [node.name]
    if isinstance(node, ast.Assign): return [n.id for t in node.targets for n in ast.walk(t) if isinstance(n, ast.Name)]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name): return [node.target.id]
    if isinstance(node, (ast.Import, ast.ImportFrom)): return [(a.asname or a.name).split(".")[0] for a in node.names]
    return []
first = lambda n: min([n.lineno] + [d.lineno for d in getattr(n, "decorator_list", [])])
inside, outside, imports, import_nodes, stay_nodes = {}, {}, {}, [], []
for node in tree.body:
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        for n in names_of(node): imports[n] = node
        continue
    here = A <= first(node) < B
    if here and set(names_of(node)) & stay: stay_nodes.append(node); here = False
    for n in names_of(node): (inside if here else outside)[n] = node
in_nodes = [n for n in tree.body if A <= first(n) < B and n not in stay_nodes and not isinstance(n, (ast.Import, ast.ImportFrom))]
out_nodes = [n for n in tree.body if n not in in_nodes]
def loads(nodes): return [n for top in nodes for n in ast.walk(top) if isinstance(n, ast.Name)]
def bound(nodes):                                    # Namen, die irgendwo oertlich gebunden werden (Parameter, Zuweisung, Schleife)
    out = set()
    for top in nodes:
        for n in ast.walk(top):
            if isinstance(n, ast.arg): out.add(n.arg)
            elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n is not top: out.add(n.id)
    return out
top_in = {id(t) for n in in_nodes if isinstance(n, ast.Assign) for t in n.targets for t in ast.walk(t)}
need = sorted({n.id for n in loads(in_nodes) if n.id in outside and n.id not in inside})
back = sorted({n.id for n in loads(out_nodes) if n.id in inside})
clash = {n.id for n in loads(in_nodes) if isinstance(n.ctx, ast.Store) and id(n) not in top_in and n.id in need} | ({a.arg for top in in_nodes for a in ast.walk(top) if isinstance(a, ast.arg)} & set(need))
clash_out = (bound(out_nodes) & set(back))
print("braucht vom kern:", need); print("kern braucht:", back); print("oertlich ueberdeckt:", clash, clash_out)
if clash or clash_out: sys.exit("erst von Hand klaeren")
import os
if os.environ.get("NUR_ZEIGEN"): sys.exit(f"abschnitt {A}-{B}, {len(in_nodes)} bausteine")
used_imports = sorted({n.id for n in loads(in_nodes) if n.id in imports and n.id not in inside})
def col(lineno, offset): return len(lines[lineno - 1].encode("utf-8")[:offset].decode("utf-8"))
edits = []                                           # (zeile, spalte, vorsatz)
for n in loads(in_nodes):
    if n.id in need: edits.append((n.lineno, col(n.lineno, n.col_offset), "kern."))
for n in loads(out_nodes):
    if n.id in back: edits.append((n.lineno, col(n.lineno, n.col_offset), mod + "."))
new = list(lines)
for ln, c, pre in sorted(edits, reverse=True): new[ln - 1] = new[ln - 1][:c] + pre + new[ln - 1][c:]
stay_lines = set()
for node in stay_nodes: stay_lines |= set(range(first(node), node.end_lineno + 1))
part = [new[i - 1] for i in range(A + 1, B) if i not in stay_lines]
kept = [new[i - 1] for i in sorted(stay_lines)]
while part and not part[0].strip(): part.pop(0)
while part and not part[-1].strip(): part.pop()
# die Einfuhren des Kerns, soweit der Abschnitt sie braucht, in gleicher Form
imp_src = []
for node in dict.fromkeys(imports[n] for n in used_imports):
    if isinstance(node, ast.ImportFrom):
        got = [a for a in node.names if (a.asname or a.name) in used_imports]
        imp_src.append(f"from {'.' * node.level}{node.module or ''} import " + ", ".join(a.name + (f" as {a.asname}" if a.asname else "") for a in got))
    else:
        imp_src += [f"import {a.name}" + (f" as {a.asname}" if a.asname else "") for a in node.names if (a.asname or a.name).split(".")[0] in used_imports]
std = sorted(i for i in imp_src if not i.startswith("from .") and not i.startswith(("from fastapi", "from pydantic", "import psycopg", "import httpx")))
third = sorted(i for i in imp_src if i.startswith(("from fastapi", "from pydantic", "import psycopg", "import httpx")))
own = sorted(i for i in imp_src if i.startswith("from ."))
head = f'"""{doc}\n\nGehoert zur HTTP-Schnittstelle (api.py) und wird dort am Ende eingebunden. Was dieser Teil vom Kern braucht,\nholt er zur Laufzeit ueber kern.<name>; der Kern erreicht ihn ueber {mod}.<name>.\n"""\n\nfrom __future__ import annotations\n\n'
head += "\n".join(std) + ("\n\n" if std else "") + "\n".join(third) + ("\n\n" if third else "") + "from . import api as kern\n" + "\n".join(own) + "\n\n\n"
open(P + mod + ".py", "w", encoding="utf-8").write(head + "\n".join(part) + "\n")
title = lines[A - 1].strip("# -").strip()
note = [f"# ---- {title}: steht in {mod}.py und wird am Ende dieser Datei eingebunden ----", ""] + (kept + ["", ""] if kept else [""])
rest = new[:A - 1] + note + new[B - 1:]
text = "\n".join(rest).rstrip("\n") + "\n"
tail = f"from . import {mod}   # noqa: E402,F401  die Teile der Schnittstelle: melden ihre Endpunkte an der App oben an\n"
old_tail = [l for l in text.split("\n") if l.startswith("from . import api_")]
text = "\n".join(l for l in text.split("\n") if not l.startswith("from . import api_")).rstrip("\n") + "\n" + "".join(l + "\n" for l in old_tail)
if "# ---- Teile der Schnittstelle" not in text: text += "\n\n# ---- Teile der Schnittstelle (je Bereich eine Datei) -------------------------------------------\n"
open(P + "api.py", "w", encoding="utf-8").write(text + tail)
import glob, re as _re
moved = sorted(inside, key=len, reverse=True)
for other in glob.glob(P + "api_*.py"):
    if other.endswith(mod + ".py"): continue
    o = open(other, encoding="utf-8").read(); n = _re.sub(r"\bkern\.(" + "|".join(moved) + r")\b", "kern." + mod + r".\1", o)
    if n != o: open(other, "w", encoding="utf-8").write(n); print("mitgezogen:", other.split("/")[-1], len(_re.findall(r"kern\." + mod, n)))
for test in sorted(ROOT.glob("tests/**/*.py")):   # Tests greifen auf Funktionen der Schnittstelle zu (api._name): mitziehen
    o = test.read_text(encoding="utf-8"); n = _re.sub(r"\bapi\.(" + "|".join(moved) + r")\b", "api." + mod + r".\1", o)
    if n != o: test.write_text(n, encoding="utf-8"); print("Test mitgezogen:", test.relative_to(ROOT))
print("abschnitt", A, B, "->", mod + ".py", len(part), "zeilen | api.py", len(text.split(chr(10))))
