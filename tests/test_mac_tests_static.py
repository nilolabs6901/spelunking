"""What can be checked about the Mac-only tests on any machine.

The tests under tests/mac run only on a Mac. The suite that runs everywhere
cannot tell when a change has left one of them behind, so the first run on a
Mac is where that shows. Two things can be read off their source without
running them: that what they patch still exists, and that the checks they run
never reach the real Claude Code or the real environment.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
MAC_TESTS = sorted((ROOT / "tests" / "mac").glob("test_*.py"))


def module_file(dotted):
    """The source file of one of the app's own modules, or None."""
    path = SRC.joinpath(*dotted.split("."))
    for candidate in (path.with_suffix(".py"), path / "__init__.py"):
        if candidate.exists():
            return candidate
    return None


def top_level_names(path):
    """Every name a module defines or imports at its top level."""
    names = set()
    todo = list(ast.parse(path.read_text()).body)
    while todo:
        node = todo.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((alias.asname or alias.name).split(".")[0] for alias in node.names)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                names.update(n.id for n in ast.walk(target) if isinstance(n, ast.Name))
        elif isinstance(node, (ast.If, ast.Try)):
            todo.extend(ast.iter_child_nodes(node))
        elif isinstance(node, ast.ExceptHandler):
            todo.extend(node.body)
    return names


def patches(tree):
    """(module, attribute, line) for each `monkeypatch.setattr(module, "attribute", ...)`
    that patches one of the app's own modules."""
    modules = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "spelunking":
            for alias in node.names:
                dotted = f"{node.module}.{alias.name}"
                if module_file(dotted):
                    modules[alias.asname or alias.name] = dotted
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "setattr" and len(node.args) >= 2):
            continue
        target, attribute = node.args[0], node.args[1]
        if (isinstance(target, ast.Name) and target.id in modules
                and isinstance(attribute, ast.Constant) and isinstance(attribute.value, str)):
            yield modules[target.id], attribute.value, node.lineno


def test_everything_the_mac_tests_patch_still_exists():
    assert MAC_TESTS, "the Mac-only tests have moved"
    found, missing = 0, []
    for path in MAC_TESTS:
        for dotted, attribute, line in patches(ast.parse(path.read_text())):
            found += 1
            if attribute not in top_level_names(module_file(dotted)):
                missing.append(f"{path.name}:{line} patches {dotted}.{attribute}, which is not there")
    assert found, "no patch was recognized, so this test checks nothing"
    assert not missing, missing


def test_the_mac_tests_never_check_the_real_sign_in():
    # Without a policy of its own, a check starts the real Claude Code to ask
    # how it is signed in. Without an environment of its own, it reads the real one.
    calls = 0
    for path in MAC_TESTS:
        for node in ast.walk(ast.parse(path.read_text())):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "run_checks"):
                calls += 1
                given = {keyword.arg for keyword in node.keywords}
                assert {"policy", "environ"} <= given, f"{path.name}:{node.lineno}"
    assert calls, "no check was recognized, so this test checks nothing"
