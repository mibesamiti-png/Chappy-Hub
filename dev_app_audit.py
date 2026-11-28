"""Read-only AST duplicate-definition inventory (no application imports)."""
import ast
from collections import defaultdict
from pathlib import Path

def scan(body, scope, path):
    names = defaultdict(list)
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names[node.name].append(node.lineno)
        if isinstance(node, ast.ClassDef):
            scan(node.body, scope + "." + node.name, path)
    for name, lines in names.items():
        if len(lines) > 1:
            print(f"{path}: {scope}.{name}: duplicate definitions at {lines}")

for path in sorted(Path("app").rglob("*.py")):
    scan(ast.parse(path.read_text(encoding="utf-8")).body, "<module>", path)
