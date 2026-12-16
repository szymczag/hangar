# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""No log line formats a caught database error into its text.

``RedactDatabaseErrorFilter`` rewrites exception objects (the message, the
%-arguments, ``exc_info``), but text the code has already formatted reaches
the handler as an ordinary string: ``f"failed: {e}"`` carries a database
error's message and DETAIL, which quote row values. In a handler that can
catch a database error (bare, ``Exception``, ``BaseException`` or a database
error class), a log call (a logger method, ``print``, a management command's
``stdout``/``stderr``) may pass the exception itself, ``type(e)`` or
``loggable_error(e)``, and nothing else derived from it: not in an f-string,
``str()``, ``repr()``, ``.format()``, ``%`` or an ``extra`` value, directly or
through a variable assigned in the handler.
"""

import ast
from pathlib import Path

import pytest

PLANE = Path(__file__).resolve().parents[3]

LOG_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "fatal", "log"}
# Handlers naming any of these can catch a database error.
DATABASE_CAPABLE = {
    "Exception",
    "BaseException",
    "Error",
    "DatabaseError",
    "IntegrityError",
    "DataError",
    "OperationalError",
    "ProgrammingError",
    "InternalError",
    "InterfaceError",
    "NotSupportedError",
}
SAFE_WRAPPERS = {"loggable_error", "type"}

# (path relative to plane/, enclosing function) -> (count, reason)
ALLOWED = {
    ("api/views/base.py", "handle_exception"): (
        3,
        "each line is in a branch narrowed by isinstance to ValidationError, ObjectDoesNotExist or KeyError, "
        "none of which is a database error",
    ),
    ("bgtasks/work_item_link_task.py", "fetch_and_encode_favicon"): (
        1,
        "the try only finds, fetches and reads the favicon over pinned HTTP; it runs no query",
    ),
}


def _caught_names(handler):
    if handler.type is None:
        return {"<bare>"}
    nodes = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    names = set()
    for node in nodes:
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    return names


def _is_log_call(call):
    func = call.func
    if isinstance(func, ast.Name):
        return func.id == "print"
    if not isinstance(func, ast.Attribute):
        return False
    if func.attr in LOG_METHODS:
        return not (isinstance(func.value, ast.Name) and func.value.id == "messages")
    return func.attr == "write" and isinstance(func.value, ast.Attribute) and func.value.attr in {"stdout", "stderr"}


def _uses(node, names):
    """Whether ``node`` derives a value from one of ``names`` other than through a safe wrapper."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in SAFE_WRAPPERS:
        return False
    if isinstance(node, ast.Attribute) and node.attr == "__class__":
        return False
    if isinstance(node, ast.Name):
        return node.id in names
    return any(_uses(child, names) for child in ast.iter_child_nodes(node))


def _handler_violations(handler):
    name = handler.name
    body = ast.Module(body=handler.body, type_ignores=[])
    derived = set()
    for node in ast.walk(body):
        if isinstance(node, ast.Assign) and not isinstance(node.value, ast.Name) and _uses(node.value, {name}):
            derived.update(target.id for target in node.targets if isinstance(target, ast.Name))
    violations = []
    for node in ast.walk(body):
        if not (isinstance(node, ast.Call) and _is_log_call(node)):
            continue
        values = list(node.args) + [keyword.value for keyword in node.keywords if keyword.arg != "exc_info"]
        for value in values:
            # The exception object itself is rewritten by the log filter.
            if isinstance(value, ast.Name) and value.id == name:
                continue
            if _uses(value, {name}) or _uses(value, derived):
                violations.append(node.lineno)
                break
    return violations


def scan(source):
    """(enclosing function, line) of every log call that formats a caught database-capable error."""
    tree = ast.parse(source)
    found = []

    def visit(node, function):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(child, child.name)
                continue
            if (
                isinstance(child, ast.ExceptHandler)
                and child.name
                and _caught_names(child) & (DATABASE_CAPABLE | {"<bare>"})
            ):
                found.extend((function, line) for line in _handler_violations(child))
            visit(child, function)

    visit(tree, "<module>")
    return found


def _sources():
    for path in sorted(PLANE.rglob("*.py")):
        relative = path.relative_to(PLANE).as_posix()
        if relative.startswith("tests/") or "/migrations/" in relative:
            continue
        yield relative, path.read_text()


@pytest.mark.unit
def test_no_log_call_formats_a_caught_database_error():
    counts = {}
    for relative, source in _sources():
        for function, line in scan(source):
            counts.setdefault((relative, function), []).append(line)

    unexpected = {key: lines for key, lines in counts.items() if key not in ALLOWED}
    assert not unexpected, f"format the exception with loggable_error(e): {unexpected}"
    for key, (expected, _reason) in ALLOWED.items():
        assert len(counts.get(key, [])) == expected, f"stale or changed allow-list entry {key}: {counts.get(key)}"


@pytest.mark.unit
@pytest.mark.parametrize(
    "line",
    [
        'logger.error(f"failed: {e}")',
        'logger.warning("failed: " + str(e))',
        'logger.info("failed: {}".format(e))',
        'logger.error("failed: %s" % e)',
        'logger.error("failed", extra={"error": repr(e)})',
        'print(f"failed {e.args}")',
        'self.stdout.write(self.style.ERROR(f"failed {e}"))',
        'message = f"failed: {e}"\n        logger.error(message)',
    ],
)
def test_the_scan_finds_each_form(line):
    source = f"def task():\n    try:\n        pass\n    except Exception as e:\n        {line}\n"
    assert scan(source), line


@pytest.mark.unit
@pytest.mark.parametrize(
    "handler, line",
    [
        ("except Exception as e:", 'logger.error(f"failed: {loggable_error(e)}")'),
        ("except Exception as e:", 'logger.error("failed: %s", e)'),
        ("except Exception as e:", "logger.exception(e)"),
        ("except Exception as e:", 'logger.error("failed", extra={"type": type(e).__name__})'),
        ("except requests.RequestException as e:", 'logger.error(f"failed: {e}")'),
        ("except (KeyError, ValueError) as e:", 'logger.error(f"failed: {e}")'),
    ],
)
def test_the_scan_accepts_safe_forms(handler, line):
    source = f"def task():\n    try:\n        pass\n    {handler}\n        {line}\n"
    assert not scan(source), (handler, line)
