from pathlib import Path
import ast

path = Path(__file__).resolve().parent / "app" / "main_window.py"
tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

main_cls = None
for node in tree.body:
    if isinstance(node, ast.ClassDef) and node.name == "MainWindow":
        main_cls = node
        break

if main_cls is None:
    raise SystemExit("MainWindow class not found")

defined = {
    node.name
    for node in main_cls.body
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
}

missing = set()

class Visitor(ast.NodeVisitor):
    def visit_Call(self, node):
        # Catch: something.connect(self._method)
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "connect"
            and node.args
        ):
            arg = node.args[0]
            if (
                isinstance(arg, ast.Attribute)
                and isinstance(arg.value, ast.Name)
                and arg.value.id == "self"
                and arg.attr.startswith("_")
                and arg.attr not in defined
            ):
                missing.add(arg.attr)
        self.generic_visit(node)

Visitor().visit(main_cls)

if missing:
    raise SystemExit(
        "Missing MainWindow signal targets: "
        + ", ".join(sorted(missing))
    )

print("MainWindow signal target check: PASS")
