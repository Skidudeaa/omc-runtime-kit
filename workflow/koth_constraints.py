"""Static slot contracts; only the scorer executes the smoke and metric commands.

Named Python definitions/call edges and module paths are concrete anchors, not
proof of an abstract architectural claim. Import checks cover Python and literal
JS/TS module identifiers; unsupported anchors rotate away.
Attempts are zero-based. Mechanism identity is the normalized declaration.
"""
from __future__ import annotations

import ast
import hashlib
import math
from pathlib import Path
import re
import unicodedata

import koth_git as kg


KINDS = ("half_lines", "no_new_dependency", "remove_layer", "invert_dataflow", "double_primary")
JS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
DATA = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".lock"}
IMPORT = re.compile(r'''(?:\b(?:import|export)\s+(?:[^;\n]*?\s+from\s*)?|\b(?:require|import)\s*\()\s*["']([^"']+)["']''')
JS_LITERAL = re.compile(r'''//[^\n]*|/\*[\s\S]*?\*/|(["'`])(?:\\.|(?!\1)[\s\S])*?\1''')


def fingerprint(mechanism: str) -> str:
    if not isinstance(mechanism, str) or not mechanism.strip():
        raise ValueError("mechanism must be a nonempty declaration")
    normalized = " ".join(unicodedata.normalize("NFKC", mechanism).casefold().split())
    return hashlib.sha256(normalized.encode()).hexdigest()


def _sources(contract, commit):
    root = Path(contract["workspace"])
    result = {}
    for entry in kg.git(root, "ls-tree", "-r", "-z", commit, "--", *contract["scope"]).split(b"\0"):
        if not entry:
            continue
        head, raw_path = entry.split(b"\t", 1)
        mode, kind, blob = head.split()
        path = raw_path.decode("utf-8")
        if kind != b"blob" or mode not in {b"100644", b"100755"}:
            raise ValueError("scoped source is not a regular file: " + path)
        raw = kg.git(root, "cat-file", "blob", blob.decode())
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if "\0" not in text:
            result[path] = text
    return result


def _python(text):
    try:
        return ast.parse(text)
    except SyntaxError:
        return None


def _imports(sources):
    names = set()
    supported = False
    for path, text in sources.items():
        suffix = Path(path).suffix
        if suffix == ".py":
            tree = _python(text)
            if tree is None:
                return None
            supported = True
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names.update(a.name for a in node.names)
                elif isinstance(node, ast.ImportFrom):
                    prefix = "." * node.level
                    names.update([prefix + node.module] if node.module else [prefix + a.name for a in node.names])
        elif suffix in JS:
            covered = [(m.start(), m.end()) for m in JS_LITERAL.finditer(text)]
            def code(match):
                return not any(start <= match.start() < end for start, end in covered)
            if any(code(m) and m.group(1) not in {"'", '"'} for m in re.finditer(r"\b(?:require|import)\s*\(\s*(\S)", text)):
                return None
            supported = True
            names.update(m.group(1) for m in IMPORT.finditer(text) if code(m))
        elif suffix not in DATA:
            return None
    return sorted(names) if supported or not sources else None


def _anchors(sources):
    layers, flows = [], []
    for path, text in sorted(sources.items()):
        if Path(path).suffix != ".py" or (tree := _python(text)) is None:
            continue
        definitions = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        layers.extend({"path": path, "name": n.name, "definition": type(n).__name__} for n in definitions)
        functions = {n.name: n for n in definitions if not isinstance(n, ast.ClassDef)}
        edges = set()
        for name, node in functions.items():
            body, stack = [], list(node.body)
            bound = {a.arg for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)}
            if node.args.vararg:
                bound.add(node.args.vararg.arg)
            if node.args.kwarg:
                bound.add(node.args.kwarg.arg)
            while stack:
                child = stack.pop()
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    bound.add(child.name)
                    continue
                body.append(child)
                stack.extend(ast.iter_child_nodes(child))
                if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                    bound.add(child.id)
                if isinstance(child, (ast.Import, ast.ImportFrom)):
                    bound.update(a.asname or a.name.split(".")[0] for a in child.names)
            edges.update((name, n.func.id) for n in body if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                         and n.func.id in functions and n.func.id not in bound and n.func.id != name)
        flows.extend({"path": path, "caller": a, "callee": b} for a, b in sorted(edges) if (b, a) not in edges)
    return layers, flows


def choose(contract, champion_commit, champion_score, slot: int, attempt: int) -> dict:
    seed = _sources(contract, contract["seed"])
    king = _sources(contract, champion_commit)
    layers, flows = _anchors(seed)
    imports = _imports(seed)
    lines = sum(bool(line.strip()) for text in king.values() for line in text.splitlines())
    primary = contract["metrics"][0]
    value = (champion_score or {}).get("metrics", {}).get(primary["name"])
    for offset in range(len(KINDS)):
        kind = KINDS[(slot + attempt + offset) % len(KINDS)]
        if kind == "half_lines" and lines > 1:
            return {"kind": kind, "max_lines": lines // 2,
                    "statement": f"Use at most {lines // 2} nonblank scoped text lines; the champion has {lines}."}
        if kind == "no_new_dependency" and imports is not None:
            return {"kind": kind, "imports": imports,
                    "statement": "Introduce no imported module identifiers beyond the seed: " + ", ".join(imports)}
        if kind == "remove_layer" and (layers or len(seed) > 1):
            anchor = layers[0] if layers else {"path": sorted(seed)[0]}
            label = anchor["path"] + (":" + anchor["name"] if "name" in anchor else " (entire module path)")
            return {"kind": kind, **anchor, "statement": "Remove the named seed definition/layer " + label + "."}
        if kind == "invert_dataflow" and flows:
            anchor = flows[0]
            return {"kind": kind, **anchor, "statement": f"In {anchor['path']}, remove {anchor['caller']} -> {anchor['callee']} and add {anchor['callee']} -> {anchor['caller']}."}
        if kind == "double_primary" and type(value) in (int, float) and math.isfinite(value) and value > 0:
            target = value / 2 if primary["direction"] == "min" else value * 2
            if math.isfinite(target):
                return {"kind": kind, "metric": primary["name"], "direction": primary["direction"], "target": target,
                        "statement": f"Reach {primary['name']} {'<=' if primary['direction'] == 'min' else '>='} {target} (twice the primary performance)."}
    raise ValueError("no concrete slot constraint is available for the scoped seed")


def violation(contract, candidate_commit, constraint, score: dict | None = None) -> str | None:
    kind = constraint["kind"]
    if kind == "double_primary":
        if score is None:
            return None
        value = score.get("metrics", {}).get(constraint["metric"])
        if type(value) not in (int, float) or not math.isfinite(value):
            return "primary metric is missing or nonfinite"
        passed = value <= constraint["target"] if constraint["direction"] == "min" else value >= constraint["target"]
        return None if passed else constraint["statement"]
    try:
        sources = _sources(contract, candidate_commit)
    except ValueError as error:
        return str(error)
    if kind == "half_lines":
        count = sum(bool(line.strip()) for text in sources.values() for line in text.splitlines())
        return None if count <= constraint["max_lines"] else f"scoped nonblank lines {count} exceed {constraint['max_lines']}"
    if kind == "no_new_dependency":
        modules = _imports(sources)
        if modules is None:
            return "import identifiers cannot be verified for the candidate source"
        added = set(modules) - set(constraint["imports"])
        return "new imported module identifiers: " + ", ".join(sorted(added)) if added else None
    if kind == "remove_layer":
        if constraint["path"] not in sources:
            return None
        if "name" not in constraint:
            return "named module path remains: " + constraint["path"]
        tree = _python(sources[constraint["path"]])
        if tree is None:
            return "named definition cannot be verified in candidate source"
        return "named definition remains: " + constraint["name"] if any(getattr(n, "name", None) == constraint["name"] for n in tree.body) else None
    if kind == "invert_dataflow":
        _, flows = _anchors(sources)
        reversed_edge = {"path": constraint["path"], "caller": constraint["callee"], "callee": constraint["caller"]}
        return None if reversed_edge in flows else "named call edge has not been reversed exclusively"
    raise ValueError("unknown slot constraint kind")
