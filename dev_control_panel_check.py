from pathlib import Path
import ast
import collections

path = (
    Path(__file__).resolve().parent
    / "app"
    / "control_panel.py"
)
tree = ast.parse(
    path.read_text(encoding="utf-8"),
    filename=str(path),
)

panel = None
for node in tree.body:
    if (
        isinstance(node, ast.ClassDef)
        and node.name == "ControlPanel"
    ):
        panel = node
        break

if panel is None:
    raise SystemExit(
        "ControlPanel class not found"
    )

defined_methods = {
    node.name
    for node in panel.body
    if isinstance(
        node,
        (
            ast.FunctionDef,
            ast.AsyncFunctionDef,
        ),
    )
}

missing_signal_targets = set()


class SignalVisitor(ast.NodeVisitor):
    def visit_Call(self, node):
        if (
            isinstance(
                node.func,
                ast.Attribute,
            )
            and node.func.attr == "connect"
            and node.args
        ):
            arg = node.args[0]
            if (
                isinstance(
                    arg,
                    ast.Attribute,
                )
                and isinstance(
                    arg.value,
                    ast.Name,
                )
                and arg.value.id == "self"
                and arg.attr.startswith("_")
                and arg.attr not in defined_methods
            ):
                missing_signal_targets.add(
                    arg.attr
                )

        self.generic_visit(
            node
        )


SignalVisitor().visit(
    panel
)

if missing_signal_targets:
    raise SystemExit(
        "Missing ControlPanel signal targets: "
        + ", ".join(
            sorted(
                missing_signal_targets
            )
        )
    )

source = path.read_text(
    encoding="utf-8"
)

required = [
    "QTreeWidget",
    "project_from_selected_chat",
    "capture_current_project_requested",
    "auto_input_stack",
    "auto_details_widget",
    "_project_item_changed",
    "_chat_item_changed",
]

for token in required:
    if token not in source:
        raise SystemExit(
            f"Missing v0.07.0 UI token: {token}"
        )

for obsolete in [
    "sequence_enabled",
    "project_load_prompt_btn",
    "project_load_sequence_btn",
]:
    if obsolete in source:
        raise SystemExit(
            f"Obsolete UI token remains: {obsolete}"
        )

print(
    "ControlPanel static check: PASS"
)
