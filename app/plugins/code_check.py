"""Check generated Python before it runs. No ADK imports, so it runs offline.

This is a second layer. The sandbox is the boundary: Python can be written in
too many ways for any check of its text to be complete.
"""

from __future__ import annotations

import ast

# What charts and arithmetic need.
ALLOWED_MODULES = frozenset(
    {
        "calendar",
        "collections",
        "datetime",
        "decimal",
        "fractions",
        "functools",
        "itertools",
        "json",
        "math",
        "matplotlib",
        "numpy",
        "pandas",
        "random",
        "re",
        "statistics",
        "string",
        "textwrap",
        "typing",
    }
)
BLOCKED_NAMES = frozenset(
    {
        "breakpoint",
        "compile",
        "delattr",
        "eval",
        "exec",
        "getattr",
        "globals",
        "help",
        "input",
        "locals",
        "open",
        "setattr",
        "vars",
    }
)
# Ways to reach files, the network or other modules through an allowed one.
BLOCKED_ATTRIBUTES = frozenset(
    {
        "ctypeslib",
        "eval",
        "fromfile",
        "genfromtxt",
        "io",
        "load",
        "loadtxt",
        "memmap",
        "open",
        "os",
        "query",
        "save",
        "savetxt",
        "savez",
        "savez_compressed",
        "subprocess",
        "sys",
        "tofile",
    }
)
# `import matplotlib.pyplot` is fine, `import matplotlib.testing` is not.
ALLOWED_SUBMODULES = frozenset(
    {
        "collections.abc",
        "matplotlib.dates",
        "matplotlib.pyplot",
        "matplotlib.ticker",
    }
)


def why_blocked(code: str) -> str | None:
    """Return why the code must not run, or None when nothing was found."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return "it is not valid Python"
    for node in ast.walk(tree):
        if reason := _check(node):
            return reason
    return None


def _check(node: ast.AST) -> str | None:
    if isinstance(node, ast.Import):
        for alias in node.names:
            if not _module_allowed(alias.name):
                return f"it imports {alias.name}"
    elif isinstance(node, ast.ImportFrom):
        module = node.module or ""
        if node.level or not _module_allowed(module):
            return f"it imports {module or 'a relative module'}"
        for alias in node.names:
            if _attribute_blocked(alias.name) or alias.name == "*":
                return f"it imports {module}.{alias.name}"
    elif isinstance(node, ast.Attribute) and _attribute_blocked(node.attr):
        return f"it uses .{node.attr}"
    elif isinstance(node, ast.Name) and (
        node.id in BLOCKED_NAMES or node.id.startswith("__")
    ):
        return f"it uses {node.id}"
    return None


def _module_allowed(name: str) -> bool:
    return name in ALLOWED_MODULES or name in ALLOWED_SUBMODULES


def _attribute_blocked(name: str) -> bool:
    if name.startswith("__"):
        return True
    # pandas reads and writes files and URLs with read_* and to_*.
    if name.startswith("read_"):
        return True
    return name in BLOCKED_ATTRIBUTES or name in {
        "to_clipboard",
        "to_csv",
        "to_excel",
        "to_feather",
        "to_gbq",
        "to_hdf",
        "to_orc",
        "to_parquet",
        "to_pickle",
        "to_sql",
        "to_stata",
    }
