# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A caught database error's text reaches no log line, raised message, store or response.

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
- ``store``: a value assigned to an attribute (a model field) or a key
  (``obj.data["error"] = ...``), passed to ``setattr``, ``.append``,
  ``.extend`` or ``.insert``, passed as a keyword to
  ``.create``/``.update``/``.update_or_create``/``.get_or_create`` or to a
  constructor (a capitalised callee: ``Model(reason=...)``), or passed to
  ``.bulk_create``/``.bulk_update``;
- ``return``: a returned value;
- ``response``: the arguments of a ``Response``, ``JsonResponse`` or other
  callee whose name contains ``Response``, returned or not;
- ``traceback``: ``traceback.format_exc``/``format_exception``/``print_exc``/
  ``print_exception``, which render the message.

Text derived from the exception in any other way (f-string, ``str``, ``repr``,
``.format``, ``%``, ``+``, ``.args``, a container, a call that receives it)
counts as the exception, also when it was first assigned to a variable (plain,
annotated, tuple or augmented assignment) or bound by a ``for`` loop over it
(``for arg in e.args``).

Helpers are followed one level. When the handler passes the exception, an
alias or derived text to a function defined in ``apps/api/plane``, that
function's parameter is treated as the exception (an alias argument) or as
derived text (any other argument), and the function's whole body is held to the
same rules, except ``return``: a call's result already counts as derived in the
caller. A finding is reported against the helper. The callee is resolved by
name only: a function defined in an enclosing function, a module-level
function of the same module, a ``from plane... import``/relative import of a
module-level function (re-exports followed), or ``self.name``/``cls.name`` for
a method of the enclosing class itself. Not followed: a helper's own calls
(one level only), methods of other objects or base classes, ``module.name``
calls, celery ``.delay``/``.apply_async``, and the log helpers and safe
wrappers above, which are trusted. A ``*args``/``**kwargs`` argument marks the
parameters it can reach as derived.
"""

import ast
from pathlib import Path, PurePosixPath

import pytest

PLANE = Path(__file__).resolve().parents[3]

LOG_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "fatal", "log"}
# Project functions that write their argument to the log.
LOG_HELPERS = {"print", "log_exception", "log_reset_enqueue_failure", "_log_failure"}
TRACEBACK_RENDERERS = {"format_exc", "format_exception", "format_exception_only", "print_exc", "print_exception"}
STORE_METHODS = {"create", "update", "update_or_create", "get_or_create"}
# Methods whose positional arguments are stored.
STORE_ARGUMENT_METHODS = {"append", "extend", "insert", "bulk_create", "bulk_update"}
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
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)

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
# ``response = self.handle_exception(exc); return response``. The guard follows
# handle_exception (the exception is its ``exc``): every response it builds is a
# constant. The DRF handler it calls first, with the configured
# auth_exception_handler, answers only APIException, Http404 and PermissionDenied,
# none of which is a database error, and re-raises anything else into those
# constant responses.
DISPATCH_RETURN = "the response comes from handle_exception; see DISPATCH_RETURN"
ALLOWED.update(
    {
        ("api/views/base.py", "dispatch", "return"): (2, DISPATCH_RETURN),
        ("app/views/base.py", "dispatch", "return"): (2, DISPATCH_RETURN),
        ("license/api/views/base.py", "dispatch", "return"): (1, DISPATCH_RETURN),
        ("space/views/base.py", "dispatch", "return"): (2, DISPATCH_RETURN),
    }
)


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


def _callee_name(call):
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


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


def _is_response(node):
    return isinstance(node, ast.Call) and "Response" in (_callee_name(node) or "")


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
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            # The loop variable holds an element of what is iterated, never the exception itself.
            yield [node.target], ast.Tuple(elts=[node.iter], ctx=ast.Load())


def _taint(statements, aliases, derived):
    """Names bound to the caught exception (aliases) and to text derived from it."""
    aliases, derived = set(aliases), set(derived)
    body = ast.Module(body=statements, type_ignores=[])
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


def _call_kind(call, aliases, tainted, raised):
    if _is_log_call(call):
        values = list(call.args) + [keyword.value for keyword in call.keywords if keyword.arg != "exc_info"]
        # The exception object itself is rewritten by the log filter.
        if any(not (isinstance(v, ast.Name) and v.id in aliases) and _uses(v, tainted) for v in values):
            return "log"
        return None
    if _is_traceback_render(call):
        return "traceback"
    name = _callee_name(call) or ""
    arguments = [*call.args, *(keyword.value for keyword in call.keywords)]
    keywords = [keyword.value for keyword in call.keywords]
    if _is_response(call):
        return "response" if any(_uses(value, tainted) for value in arguments) else None
    if isinstance(call.func, ast.Attribute) and name in STORE_METHODS:
        candidates = keywords
    elif isinstance(call.func, ast.Attribute) and name in STORE_ARGUMENT_METHODS:
        candidates = arguments
    elif isinstance(call.func, ast.Name) and name == "setattr":
        candidates = call.args[2:]
    elif name[:1].isupper() and id(call) not in raised:
        candidates = keywords
    else:
        return None
    return "store" if any(_uses(value, tainted) for value in candidates) else None


def _findings(statements, aliases, derived, helper=False):
    tainted = aliases | derived
    body = ast.Module(body=statements, type_ignores=[])
    raised = {id(node.exc) for node in ast.walk(body) if isinstance(node, ast.Raise) and node.exc is not None}
    findings = []
    for node in ast.walk(body):
        if isinstance(node, ast.Call):
            kind = _call_kind(node, aliases, tainted, raised)
            if kind:
                findings.append((kind, node.lineno))
        elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            if any(_uses(value, tainted) for value in [*node.exc.args, *(k.value for k in node.exc.keywords)]):
                findings.append(("raise", node.lineno))
        elif isinstance(node, ast.Return) and not helper and node.value is not None:
            if not _is_response(node.value) and _uses(node.value, tainted):
                findings.append(("return", node.lineno))
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            stored = any(isinstance(target, (ast.Attribute, ast.Subscript)) for target in targets)
            if stored and _uses(node.value, tainted):
                findings.append(("store", node.lineno))
    return findings


def _module_path(module, level, relative):
    """The plane/-relative path, without suffix, of an imported module, or None outside plane."""
    if level:
        base = PurePosixPath(relative).parent
        for _ in range(level - 1):
            base = base.parent
        parts = [part for part in base.parts if part != "."] + (module.split(".") if module else [])
    elif module == "plane" or (module or "").startswith("plane."):
        parts = module.split(".")[1:]
    else:
        return None
    return "/".join(parts)


class Project:
    """Parsed modules of ``apps/api/plane`` by relative path; ``sources`` overrides the disk."""

    def __init__(self, sources=None):
        self.sources = dict(sources or {})
        self.trees = {}

    def tree(self, relative):
        if relative not in self.trees:
            source = self.sources.get(relative)
            if source is None and (PLANE / relative).is_file():
                source = (PLANE / relative).read_text()
            self.trees[relative] = ast.parse(source) if source is not None else None
        return self.trees[relative]

    def resolve(self, relative, name, depth=0):
        """(path, function) of the module-level function ``name`` refers to in ``relative``, or None."""
        tree = self.tree(relative)
        if tree is None or depth > 5:
            return None
        for node in tree.body:
            if isinstance(node, FUNCTIONS) and node.name == name:
                return relative, node
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            for alias in node.names:
                if (alias.asname or alias.name) != name:
                    continue
                module = _module_path(node.module, node.level, relative)
                if module is None:
                    return None
                for candidate in (f"{module}.py", f"{module}/__init__.py"):
                    if self.tree(candidate) is not None:
                        return self.resolve(candidate, alias.name, depth + 1)
                return None
        return None


def _callee(call, relative, scope, project):
    """(path, function, bound) of the plane function ``call`` invokes, or None."""
    func = call.func
    if isinstance(func, ast.Name):
        for owner in reversed(scope):
            if isinstance(owner, FUNCTIONS):
                for node in ast.walk(owner):
                    if isinstance(node, FUNCTIONS) and node is not owner and node.name == func.id:
                        return relative, node, False
        found = project.resolve(relative, func.id)
        return (*found, False) if found else None
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in {"self", "cls"}:
        for owner in reversed(scope):
            if isinstance(owner, ast.ClassDef):
                for node in owner.body:
                    if isinstance(node, FUNCTIONS) and node.name == func.attr:
                        return relative, node, True
                return None
    return None


def _parameter_taint(call, function, bound, aliases, tainted):
    """The parameters of ``function`` bound to the exception (aliases) and to derived text."""
    arguments = function.args
    positional = [parameter.arg for parameter in arguments.posonlyargs + arguments.args][1 if bound else 0 :]
    named = positional + [parameter.arg for parameter in arguments.kwonlyargs]
    spread = [parameter.arg for parameter in (arguments.vararg, arguments.kwarg) if parameter is not None]
    exception, derived = set(), set()

    def bind(parameter, value):
        if isinstance(value, ast.Name) and value.id in aliases:
            exception.add(parameter)
        elif _uses(value, tainted):
            derived.add(parameter)

    for index, value in enumerate(call.args):
        if isinstance(value, ast.Starred):
            if _uses(value.value, tainted):
                derived.update(positional[index:], spread)
        elif index < len(positional):
            bind(positional[index], value)
        elif arguments.vararg is not None and _uses(value, tainted):
            derived.add(arguments.vararg.arg)
    for keyword in call.keywords:
        if keyword.arg in named:
            bind(keyword.arg, keyword.value)
        elif _uses(keyword.value, tainted):
            derived.update(named if keyword.arg is None else [], spread)
    return exception, derived


def _helper_findings(handler, aliases, derived, relative, scope, project):
    """(path, function, kind, line) found in the plane functions the handler passes the exception to."""
    tainted = aliases | derived
    for call in ast.walk(ast.Module(body=handler.body, type_ignores=[])):
        if not isinstance(call, ast.Call) or _is_log_call(call) or _callee_name(call) in SAFE_WRAPPERS:
            continue
        if not any(_uses(value, tainted) for value in [*call.args, *(k.value for k in call.keywords)]):
            continue
        target = _callee(call, relative, scope, project)
        if target is None:
            continue
        path, function, bound = target
        exception, text = _parameter_taint(call, function, bound, aliases, tainted)
        if not exception and not text:
            continue
        exception, text = _taint(function.body, exception, text)
        for kind, line in _findings(function.body, exception, text, helper=True):
            yield path, function.name, kind, line


def scan(source, relative="module.py", project=None):
    """(path, function, kind, line) of every use of a caught database-capable error's text."""
    project = project or Project({relative: source})
    tree = ast.parse(source)
    found = {}

    def visit(node, function, scope):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, FUNCTIONS):
                visit(child, child.name, [*scope, child])
                continue
            if isinstance(child, ast.ClassDef):
                visit(child, function, [*scope, child])
                continue
            if (
                isinstance(child, ast.ExceptHandler)
                and child.name
                and _caught_names(child) & (DATABASE_CAPABLE | {"<bare>"})
            ):
                aliases, derived = _taint(child.body, {child.name}, set())
                for kind, line in _findings(child.body, aliases, derived):
                    found[(relative, function, kind, line)] = None
                for finding in _helper_findings(child, aliases, derived, relative, scope, project):
                    found[finding] = None
            visit(child, function, scope)

    visit(tree, "<module>", [])
    return list(found)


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
    project = Project()
    found = set()
    for relative, source in _sources():
        found.update(scan(source, relative, project))
    counts = {}
    for path, function, kind, line in sorted(found):
        counts.setdefault((path, function, kind), []).append(line)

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
        (['job.data["error"] = str(e)'], "store"),
        (['errors["detail"] += f"{e}"'], "store"),
        (["errors.append(str(e))"], "store"),
        (["errors.extend(e.args)"], "store"),
        (["errors.insert(0, repr(e))"], "store"),
        (['setattr(job, "reason", str(e))'], "store"),
        (["Log(reason=str(e))"], "store"),
        (["rows = [str(e)]", "Log.objects.bulk_create(rows)"], "store"),
        (["Log.objects.bulk_update(rows=[e.args])"], "store"),
        (["raise CommandError(message=str(e))"], "raise"),
        (["return str(e)"], "return"),
        (['return {"error": f"Unexpected error: {e}"}'], "return"),
        (["message = str(e)", "return message"], "return"),
        (['return Response({"error": str(e)}, status=400)'], "response"),
        (['response = JsonResponse({"error": f"{e}"})'], "response"),
        (["return HttpResponseBadRequest(e.args[0])"], "response"),
        (["for arg in e.args:", "    logger.error(arg)"], "log"),
        (["for index, arg in enumerate(e.args):", "    logger.error(arg)"], "log"),
    ],
)
def test_each_rule_finds_the_old_form(lines, kind):
    found = scan(_wrap("except Exception as e:", *lines))
    assert [finding[2] for finding in found] == [kind], (lines, found)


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
        ("except Exception as e:", ['job.data["error"] = loggable_error(e)', 'job.data["type"] = type(e).__name__']),
        ("except Exception as e:", ["errors.append(loggable_error(e))", "errors.extend([type(e).__name__])"]),
        ("except Exception as e:", ['setattr(job, "reason", loggable_error(e))']),
        ("except Exception as e:", ["Log.objects.bulk_create([Log(reason=loggable_error(e))])"]),
        ("except Exception as e:", ["return None"]),
        ("except Exception as e:", ["return loggable_error(e)"]),
        ("except Exception as e:", ['return Response({"error": "failed"}, status=400)']),
        ("except Exception as e:", ['return JsonResponse({"error": loggable_error(e)})']),
        ("except Exception as e:", ["for item in items:", "    logger.error(item)"]),
        ("except ValueError as e:", ['return Response({"error": str(e)}, status=400)', "errors.append(str(e))"]),
    ],
)
def test_the_rules_accept_safe_forms(handler, lines):
    assert not scan(_wrap(handler, *lines)), (handler, lines)


def _helper_module(*lines):
    return "\n".join(lines) + "\n"


LEAKY_RECORD = _helper_module(
    "def record(ids, error):",
    "    Log.objects.filter(pk__in=ids).update(last_error=str(error))",
)
TASK = "task/run.py"


@pytest.mark.unit
@pytest.mark.parametrize(
    "sources, expected",
    [
        # A module-level function of the same module.
        (
            {TASK: LEAKY_RECORD + _wrap("except Exception as e:", "record([1], e)")},
            [(TASK, "record", "store", 2)],
        ),
        # Passed by keyword, through an alias.
        (
            {TASK: LEAKY_RECORD + _wrap("except Exception as e:", "err = e", "record(ids=[1], error=err)")},
            [(TASK, "record", "store", 2)],
        ),
        # Derived text: even the log rule no longer accepts the parameter as is.
        (
            {
                TASK: _helper_module("def note(text):", "    logger.error(text)")
                + _wrap("except Exception as e:", "note(f'failed: {e}')")
            },
            [(TASK, "note", "log", 2)],
        ),
        # An absolute import of a plane module.
        (
            {
                "utils/notes.py": LEAKY_RECORD,
                TASK: "from plane.utils.notes import record\n" + _wrap("except Exception as e:", "record([1], e)"),
            },
            [("utils/notes.py", "record", "store", 2)],
        ),
        # A relative import, re-exported by a package.
        (
            {
                "utils/notes.py": LEAKY_RECORD,
                "utils/__init__.py": "from .notes import record\n",
                TASK: "from ..utils import record\n" + _wrap("except Exception as e:", "record([1], e)"),
            },
            [("utils/notes.py", "record", "store", 2)],
        ),
        # A method of the enclosing class; the first parameter is self.
        (
            {
                TASK: _helper_module(
                    "class Job:",
                    "    def fail(self, error):",
                    "        self.reason = str(error)",
                    "    def run(self):",
                    "        try:",
                    "            pass",
                    "        except Exception as e:",
                    "            self.fail(e)",
                )
            },
            [(TASK, "fail", "store", 3)],
        ),
        # A function defined in the enclosing function.
        (
            {
                TASK: _helper_module(
                    "def run():",
                    "    def fail(error):",
                    '        return Response({"error": str(error)})',
                    "    try:",
                    "        pass",
                    "    except Exception as e:",
                    "        return fail(e)",
                )
            },
            [(TASK, "run", "return", 7), (TASK, "fail", "response", 3)],
        ),
        # Spread into *args.
        (
            {
                TASK: _helper_module("def note(*parts):", "    logger.error(' '.join(parts))")
                + _wrap("except Exception as e:", "note('failed', *e.args)")
            },
            [(TASK, "note", "log", 2)],
        ),
    ],
)
def test_helpers_receiving_the_exception_are_followed(sources, expected):
    assert scan(sources[TASK], TASK, Project(sources)) == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    "helper, call",
    [
        # The object itself reaches a log call, and a store only through loggable_error.
        (
            [
                "def record(ids, error):",
                "    logger.error('failed: %s', error)",
                "    Log.objects.filter(pk__in=ids).update(last_error=loggable_error(error))",
            ],
            "record([1], e)",
        ),
        # A helper may return text; the caller's use of the result is checked instead.
        (["def describe(error):", "    return str(error)"], "describe(e)"),
        # Only the parameters that receive the exception are followed.
        (["def record(ids, error):", "    Log.objects.create(ids=str(ids))"], "record([1], None)"),
        # Arguments rendered safely are not followed.
        (LEAKY_RECORD.splitlines(), "record([1], loggable_error(e))"),
        (LEAKY_RECORD.splitlines(), "record([1], type(e).__name__)"),
    ],
)
def test_helpers_accept_safe_forms(helper, call):
    source = _helper_module(*helper) + _wrap("except Exception as e:", call)
    assert not scan(source, TASK), (helper, call)


@pytest.mark.unit
def test_helpers_are_not_followed_from_handlers_that_cannot_catch_a_database_error():
    source = LEAKY_RECORD + _wrap("except (Issue.DoesNotExist, KeyError) as e:", "record([1], e)")
    assert not scan(source, TASK)


@pytest.mark.unit
def test_imports_from_outside_plane_are_not_followed():
    source = "from celery.utils import record\n" + _wrap("except Exception as e:", "record([1], e)")
    assert not scan(source, TASK, Project({TASK: source, "celery/utils.py": LEAKY_RECORD}))
