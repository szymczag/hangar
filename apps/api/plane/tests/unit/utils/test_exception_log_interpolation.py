# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A caught database error's text reaches no log line, raised message or column.

``RedactDatabaseErrorFilter`` rewrites exception objects (the message, the
%-arguments, ``exc_info``), but text the code has already produced from an
exception is an ordinary string: ``f"failed: {e}"`` carries a database error's
message and DETAIL, which quote row values.

In a handler that can catch a database error (bare, ``Exception``,
``BaseException`` or a database error class), the caught exception and its
aliases (``err = e``, chains included) may be used in these places only as the
object itself (log calls only), as ``type(e)``, or through
``loggable_error(e)``:

- ``log``: a log call (a logger method, ``print``, a management command's
  ``stdout``/``stderr``, ``log_exception`` and the project's other log helpers);
- ``raise``: the arguments of a raised exception (``raise X(...)``; ``from e``
  is a cause, not text);
- ``store``: a value assigned to an attribute (a model field) or passed as a
  keyword to ``.create``/``.update``/``.update_or_create``/``.get_or_create``;
- ``traceback``: ``traceback.format_exc``/``format_exception``/``print_exc``/
  ``print_exception``, which render the message.

Text derived from the exception in any other way (f-string, ``str``, ``repr``,
``.format``, ``%``, ``+``, ``.args``, a container) counts as the exception,
also when it was first assigned to a variable (plain, annotated, tuple or
augmented assignment).
"""

import ast
from pathlib import Path

import pytest

PLANE = Path(__file__).resolve().parents[3]

LOG_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "fatal", "log"}
# Project functions that write their argument to the log.
LOG_HELPERS = {"print", "log_exception", "log_reset_enqueue_failure", "_log_failure"}
TRACEBACK_RENDERERS = {"format_exc", "format_exception", "format_exception_only", "print_exc", "print_exception"}
STORE_METHODS = {"create", "update", "update_or_create", "get_or_create"}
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

# (path relative to plane/, enclosing function, kind) -> (count, reason)
ALLOWED = {
    ("api/views/base.py", "handle_exception", "log"): (
        3,
        "each line is in a branch narrowed by isinstance to ValidationError, ObjectDoesNotExist or KeyError, "
        "none of which is a database error",
    ),
    ("bgtasks/work_item_link_task.py", "fetch_and_encode_favicon", "log"): (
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
        return func.id in LOG_HELPERS
    if not isinstance(func, ast.Attribute):
        return False
    if func.attr in LOG_METHODS:
        return not (isinstance(func.value, ast.Name) and func.value.id == "messages")
    if func.attr in LOG_HELPERS:
        return True
    return func.attr == "write" and isinstance(func.value, ast.Attribute) and func.value.attr in {"stdout", "stderr"}


def _is_traceback_render(call):
    func = call.func
    if isinstance(func, ast.Attribute):
        return func.attr in TRACEBACK_RENDERERS and isinstance(func.value, ast.Name) and func.value.id == "traceback"
    return isinstance(func, ast.Name) and func.id in TRACEBACK_RENDERERS


def _uses(node, names):
    """Whether ``node`` derives a value from one of ``names`` other than through a safe wrapper."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in SAFE_WRAPPERS:
        return False
    if isinstance(node, ast.Attribute) and node.attr == "__class__":
        return False
    if isinstance(node, ast.Name):
        return node.id in names
    return any(_uses(child, names) for child in ast.iter_child_nodes(node))


def _target_names(target):
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        return set().union(*(_target_names(element) for element in target.elts))
    if isinstance(target, ast.Starred):
        return _target_names(target.value)
    return set()


def _assignments(body):
    for node in ast.walk(body):
        if isinstance(node, ast.Assign):
            yield node.targets, node.value
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and node.value is not None:
            yield [node.target], node.value


def _taint(handler):
    """Names bound to the caught exception (aliases) and to text derived from it."""
    aliases, derived = {handler.name}, set()
    body = ast.Module(body=handler.body, type_ignores=[])
    changed = True
    while changed:
        changed = False
        for targets, value in _assignments(body):
            for target in targets:
                names = _target_names(target)
                if isinstance(value, ast.Name) and value.id in aliases and isinstance(target, ast.Name):
                    new = names - aliases
                    aliases |= new
                elif _uses(value, aliases | derived):
                    new = names - derived - aliases
                    derived |= new
                else:
                    new = set()
                changed = changed or bool(new)
    return aliases, derived


def _handler_findings(handler):
    aliases, derived = _taint(handler)
    tainted = aliases | derived
    body = ast.Module(body=handler.body, type_ignores=[])
    findings = []
    for node in ast.walk(body):
        if isinstance(node, ast.Call) and _is_log_call(node):
            values = list(node.args) + [keyword.value for keyword in node.keywords if keyword.arg != "exc_info"]
            for value in values:
                # The exception object itself is rewritten by the log filter.
                if isinstance(value, ast.Name) and value.id in aliases:
                    continue
                if _uses(value, tainted):
                    findings.append(("log", node.lineno))
                    break
        elif isinstance(node, ast.Call) and _is_traceback_render(node):
            findings.append(("traceback", node.lineno))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in STORE_METHODS:
            if any(_uses(keyword.value, tainted) for keyword in node.keywords):
                findings.append(("store", node.lineno))
        elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            if any(_uses(value, tainted) for value in [*node.exc.args, *(k.value for k in node.exc.keywords)]):
                findings.append(("raise", node.lineno))
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(target, ast.Attribute) for target in targets) and _uses(node.value, tainted):
                findings.append(("store", node.lineno))
    return findings


def scan(source):
    """(enclosing function, kind, line) of every use of a caught database-capable error's text."""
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
                found.extend((function, kind, line) for kind, line in _handler_findings(child))
            visit(child, function)

    visit(tree, "<module>")
    return found


def _sources():
    for path in sorted(PLANE.rglob("*.py")):
        relative = path.relative_to(PLANE).as_posix()
        if relative.startswith("tests/") or "/migrations/" in relative:
            continue
        yield relative, path.read_text()


def _wrap(handler, *lines):
    body = "\n".join(f"        {line}" for line in lines)
    return f"def task():\n    try:\n        pass\n    {handler}\n{body}\n"


@pytest.mark.unit
def test_no_caught_database_error_text_is_logged_raised_or_stored():
    counts = {}
    for relative, source in _sources():
        for function, kind, line in scan(source):
            counts.setdefault((relative, function, kind), []).append(line)

    unexpected = {key: lines for key, lines in counts.items() if key not in ALLOWED}
    assert not unexpected, f"render the exception with loggable_error(e): {unexpected}"
    for key, (expected, _reason) in ALLOWED.items():
        assert len(counts.get(key, [])) == expected, f"stale or changed allow-list entry {key}: {counts.get(key)}"


@pytest.mark.unit
@pytest.mark.parametrize(
    "lines, kind",
    [
        (['logger.error(f"failed: {e}")'], "log"),
        (['logger.warning("failed: " + str(e))'], "log"),
        (['logger.info("failed: {}".format(e))'], "log"),
        (['logger.error("failed: %s" % e)'], "log"),
        (['logger.error("failed", extra={"error": repr(e)})'], "log"),
        (['print(f"failed {e.args}")'], "log"),
        (['self.stdout.write(self.style.ERROR(f"failed {e}"))'], "log"),
        (['log_exception(f"failed: {e}")'], "log"),
        (['message = f"failed: {e}"', "logger.error(message)"], "log"),
        (["err = e", "other = err", 'logger.error(f"failed: {other}")'], "log"),
        (["message: str = str(e)", "logger.error(message)"], "log"),
        (["code, message = 1, str(e)", "logger.error(message)"], "log"),
        (['message = "failed: "', "message += str(e)", "logger.error(message)"], "log"),
        (["logger.error(traceback.format_exc())"], "traceback"),
        (["traceback.print_exc()"], "traceback"),
        (["raise CommandError(str(e))"], "raise"),
        (["raise CommandError(e)"], "raise"),
        (["err = e", 'raise ValueError(f"failed: {err}")'], "raise"),
        (["job.reason = str(e)"], "store"),
        (['job.errors = (job.errors or []) + [{"error": str(e)[:500]}]'], "store"),
        (["Log.objects.filter(pk=1).update(last_error=str(e))"], "store"),
        (['Log.objects.create(detail=f"{e}")'], "store"),
    ],
)
def test_each_rule_finds_the_old_form(lines, kind):
    found = scan(_wrap("except Exception as e:", *lines))
    assert [finding[1] for finding in found] == [kind], (lines, found)


@pytest.mark.unit
@pytest.mark.parametrize(
    "handler, lines",
    [
        ("except Exception as e:", ['logger.error(f"failed: {loggable_error(e)}")']),
        ("except Exception as e:", ['logger.error("failed: %s", e)']),
        ("except Exception as e:", ["err = e", 'logger.error("failed: %s", err)']),
        ("except Exception as e:", ["logger.exception(e)", "log_exception(e)"]),
        ("except Exception as e:", ['logger.error("failed", extra={"type": type(e).__name__})']),
        ("except Exception as e:", ["raise CommandError(loggable_error(e)) from e"]),
        ("except Exception as e:", ["job.reason = loggable_error(e)"]),
        ("except Exception as e:", ['job.status = "failed"']),
        ("except requests.RequestException as e:", ['logger.error(f"failed: {e}")', "raise X(str(e))"]),
        ("except (KeyError, ValueError) as e:", ['logger.error(f"failed: {e}")', "job.reason = str(e)"]),
    ],
)
def test_the_rules_accept_safe_forms(handler, lines):
    assert not scan(_wrap(handler, *lines)), (handler, lines)
