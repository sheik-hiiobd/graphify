"""Decorator-registry indirect dispatch — #1566 slice 4.

``@register def handler`` wires the decorated callable into the registrar's dispatch
table, so the registrar holds a reference to it. Emitted as registrar -> decorated
(context ``"decorator"``, INFERRED) — the same holder->callback direction as the other
shapes (#1565/#1566), so ``affected(handler)`` surfaces the registrar.

This is the fuzziest shape, so the guards ARE the feature: only a BARE-NAME decorator
(``@register`` / ``@command(...)``) resolving to a SAME-FILE callable def emits. An
attribute decorator (``@app.route``), an imported registrar, a non-callable name, and a
builtin (``@staticmethod``) each emit nothing — that is the whole noise-control story,
so the negatives below carry as much weight as the positives.
"""
import networkx as nx

from graphify.affected import affected_nodes
from graphify.extract import extract_python


def _extract(tmp_path, src):
    (tmp_path / "m.py").write_text(src)
    r = extract_python(tmp_path / "m.py")
    nid = {n["label"].rstrip("()"): n["id"] for n in r["nodes"]}
    return r, nid


def _dec(r):
    return {(e["source"], e["target"]) for e in r["edges"]
            if e["relation"] == "indirect_call" and e.get("context") == "decorator"}


BARE = '''\
registry = {}
def register(fn):
    registry[fn.__name__] = fn
    return fn

@register
def handler(): ...
'''


def test_bare_decorator_emits_registrar_to_decorated(tmp_path):
    r, nid = _extract(tmp_path, BARE)
    assert (nid["register"], nid["handler"]) in _dec(r)
    for e in r["edges"]:
        if e["relation"] == "indirect_call" and e.get("context") == "decorator":
            assert e["confidence"] == "INFERRED"


def test_decorator_direction_feeds_affected(tmp_path):
    # affected(handler) must surface the registrar: changing handler affects register.
    # This pins the edge DIRECTION (registrar -> decorated); reversing it would drop
    # register from the blast radius.
    r, nid = _extract(tmp_path, BARE)
    g = nx.DiGraph()
    for n in r["nodes"]:
        g.add_node(n["id"], **n)
    for e in r["edges"]:
        g.add_edge(e["source"], e["target"], **e)
    affected = {h.node_id for h in affected_nodes(g, nid["handler"])}
    assert nid["register"] in affected


FACTORY = '''\
COMMANDS = {}
def command(name):
    def deco(fn):
        COMMANDS[name] = fn
        return fn
    return deco

@command("run")
def run_cmd(): ...
'''


def test_parameterized_decorator_factory_emits(tmp_path):
    # `@command("run")` -- the registrar is the factory `command`, read from the call's
    # function; the "run" argument is irrelevant.
    r, nid = _extract(tmp_path, FACTORY)
    assert (nid["command"], nid["run_cmd"]) in _dec(r)


STACKED = '''\
def register(fn): return fn
def trace(fn): return fn

@register
@trace
def handler(): ...
'''


def test_stacked_decorators_each_emit(tmp_path):
    r, nid = _extract(tmp_path, STACKED)
    d = _dec(r)
    assert (nid["register"], nid["handler"]) in d
    assert (nid["trace"], nid["handler"]) in d


DECORATED_CLASS = '''\
def register(cls): return cls

@register
class Plugin: ...
'''


def test_decorated_class_emits(tmp_path):
    # A class is callable (its constructor), so a registered class is captured too.
    r, nid = _extract(tmp_path, DECORATED_CLASS)
    assert (nid["register"], nid["Plugin"]) in _dec(r)


# ── negatives: the noise-control guards (should emit NOTHING) ──

ATTRIBUTE_DECO = '''\
import app
def handler(): ...

@app.route("/")
def view(): ...
'''


def test_attribute_decorator_emits_nothing(tmp_path):
    # @app.route is an attribute, not a bare in-repo name -- out of scope. This is the
    # main noise source a naive capture would spam; the bare-name guard suppresses it.
    r, _nid = _extract(tmp_path, ATTRIBUTE_DECO)
    assert _dec(r) == set()


IMPORTED = '''\
from .plugins import register

@register
def handler(): ...
'''


def test_imported_registrar_emits_nothing(tmp_path):
    # Same-file callable registrar only: an imported decorator does not resolve to a
    # local callable def, so no edge (deliberate scope boundary, noted in the PR).
    r, _nid = _extract(tmp_path, IMPORTED)
    assert _dec(r) == set()


NON_CALLABLE = '''\
register = {}          # a dict, not a callable
def handler(): ...

@register
def view(): ...
'''


def test_non_callable_registrar_emits_nothing(tmp_path):
    # `register` names a dict here, not a callable def -> the callable-target guard drops it.
    r, _nid = _extract(tmp_path, NON_CALLABLE)
    assert _dec(r) == set()


BUILTIN = '''\
@staticmethod
def f(): ...
'''


def test_builtin_decorator_name_emits_nothing(tmp_path):
    # `staticmethod` resolves to no in-repo def -> no edge.
    r, _nid = _extract(tmp_path, BUILTIN)
    assert _dec(r) == set()
