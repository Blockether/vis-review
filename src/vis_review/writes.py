"""Find explicit write targets in straight-line Python and shell commands."""

import ast
import os
import shlex
from pathlib import Path


def targets(code, root):
    root = Path(root).resolve()
    names = {}
    found = set()

    def path(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return Path(node.value).expanduser()
        if isinstance(node, ast.Name):
            return names.get(node.id)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            left, right = path(node.left), path(node.right)
            if left is not None and right is not None:
                return left / right
        if (
            isinstance(node, ast.Call)
            and getattr(node.func, "id", None) == "Path"
            and node.args
        ):
            return path(node.args[0])
        return None

    def add(target):
        if target is not None:
            absolute = Path(os.path.abspath(root / target))
            if absolute.is_relative_to(root):
                found.add(absolute.relative_to(root).as_posix())

    def call_targets(node):
        if isinstance(node, ast.Await):
            node = node.value
        if not isinstance(node, ast.Call):
            return
        func, args = node.func, node.args
        method = getattr(func, "attr", None)
        name = getattr(func, "id", None)
        if method in {"write_text", "write_bytes", "unlink", "touch", "rename"}:
            add(path(func.value))
            if args and method == "rename":
                add(path(args[0]))
        elif name == "edit" and args:
            add(path(args[0]))
        elif name == "open" or method == "open":
            modes = args[1:2] if name == "open" else args[:1]
            modes += [kw.value for kw in node.keywords if kw.arg == "mode"]
            if any(
                isinstance(m, ast.Constant)
                and isinstance(m.value, str)
                and set(m.value) & set("wax+")
                for m in modes
            ):
                target = (
                    args[0] if name == "open" and args else getattr(func, "value", None)
                )
                add(path(target))
        elif name == "bash" and args and isinstance(args[0], ast.Constant):
            for target in shell_targets(args[0].value, root):
                add(target)
        # Python evaluates ordinary call arguments and the receiver before the call.
        if isinstance(func, ast.Attribute):
            call_targets(func.value)
        for arg in args:
            call_targets(arg)

    try:
        tree = ast.parse(code)
    except SyntaxError:
        return found
    for statement in tree.body:
        if isinstance(statement, (ast.Expr, ast.Assign, ast.AnnAssign)):
            call_targets(statement.value)
        if isinstance(statement, ast.With):
            for item in statement.items:
                call_targets(item.context_expr)
        if isinstance(statement, ast.Assign):
            for name in statement.targets:
                if isinstance(name, ast.Name):
                    names[name.id] = path(statement.value)
        elif not isinstance(
            statement, (ast.Expr, ast.Import, ast.ImportFrom, ast.Pass)
        ):
            # An opaque branch can rebind variables.
            names.clear()
    return found


def shell_targets(script, root):
    """Recognize a single literal command, optionally following a successful cd."""
    if not isinstance(script, str) or any(
        c in script.strip() for c in "\n$`*?[]{}()!\\"
    ):
        return
    try:
        lexer = shlex.shlex(script, posix=False, punctuation_chars=";&|<>")
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:
        return
    if len(words) >= 4 and words[0] == "cd" and words[2] == "&&":
        root = root / Path(words[1].strip("'\"")).expanduser()
        words = words[3:]
    if not words or any(w in (";", "&&", "||", "|", "&", "<<") for w in words):
        return
    # Options can name input paths (touch --reference, cp --target-directory).
    # Leave these commands unclassified until their operand roles are known.
    if any(w.startswith("-") for w in words[1:]):
        return
    operands = []
    it = iter(words[1:])
    for word in it:
        if word in (">", ">>"):
            dest = next(it, None)
            if dest:
                yield root / Path(dest.strip("'\"")).expanduser()
        elif not word.startswith("-"):
            operands.append(root / Path(word.strip("'\"")).expanduser())
    if words[0] in ("touch", "rm", "unlink", "tee", "mv"):
        yield from operands
    elif words[0] == "cp" and operands:
        yield operands[-1]
