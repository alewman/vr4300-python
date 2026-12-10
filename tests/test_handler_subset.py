# SPDX-License-Identifier: MIT
"""The handler subset (docs/handler-subset.md), checked on the syntax tree from rung 0.

Modelled on sh2-python's ``tests/test_handler_subset.py`` (MIT, ours), rewritten for the
VR4300's state and bus. Every instruction handler (each decode-table form's handler, and
the reserved-cell handlers) and every helper it reaches is parsed with :mod:`ast`, never
run, and rejected if it steps outside the subset: a construct not on the list, a name that
is not a parameter, a local, an integer constant of its module or a pure helper, an
attribute of ``self`` that is not named state or a named method, a call that is not a bus
method, an exception primitive or a listed helper. Then each handler's effects are
checked against its class (only branches write ``delay_target`` and ``nullify``, only
LL/SC/ERET the LLbit), and its data accesses against the one data access (DC stage) a
VR4300 instruction makes.

The lint proves it can fail: ``test_the_lint_catches_*`` feed it one seeded fault each.

``python tests/test_handler_subset.py`` prints every handler's footprint.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "src"))

from vr4300_python._decode import all_forms  # noqa: E402

SRC = Path(sys.modules["vr4300_python._decode"].__file__).resolve().parent

#: The pure helper modules: their functions may be imported by name into a handler module
#: (``_bits.py`` from rung 0, the soft-float ``_softfloat.py`` from rung 3).
PURE_MODULES = ("_bits.py", "_softfloat.py")
#: The modules whose classes hold handlers. A rung that adds a family module adds it here.
MODULES = tuple(
    sorted(
        p.name
        for p in SRC.glob("_*.py")
        if p.name not in ("__init__.py", "_decode.py", *PURE_MODULES)
    )
)

#: Architectural state a handler may read (UM 3.1, 7.2).
READABLE = frozenset(
    {"gpr", "hi", "lo", "pc", "next_pc", "ll_bit", "fpr", "fcr0", "fcr31", "cop2_latch"}
)
#: ... and write. ``gpr`` and ``fpr`` only by subscript; ``delay_target`` and ``nullify``
#: write only.
WRITABLE = frozenset(
    {"gpr", "hi", "lo", "ll_bit", "fpr", "fcr31", "delay_target", "nullify", "return_target"}
    | {"cop2_latch"}
)
INDEXED = frozenset({"gpr", "fpr"})
#: The bus methods (``cpu.py``), with the data accesses each makes. ``_write_part`` is the
#: partial store of SWL/SWR/SDL/SDR (rung 1); ``_cache_op`` CACHE's access (rung 4).
BUS = {"_read8": 1, "_read16": 1, "_read32": 1, "_read64": 1,
       "_write8": 1, "_write16": 1, "_write32": 1, "_write64": 1,
       "_write_part": 1, "_cache_op": 1}  # fmt: skip
#: The control primitives, none a data access: the exception primitive (records the
#: ExcCode; step() takes it after the handler), and from rung 1 CP0 as a register file
#: (``_cp0_read``, ``_cp0_write``) and LL's LLAddr (``_set_lladdr``); from rung 2 the TLB
#: operations' primitives (``_tlb_read``, ``_tlb_write``, ``_tlb_probe``); from rung 3
#: Status.FR read by the FPU family (``_fr``).
CONTROL = {"_exception": 0, "_cp0_read": 0, "_cp0_write": 0, "_set_lladdr": 0,
           "_tlb_read": 0, "_tlb_write": 0, "_tlb_probe": 0, "_fr": 0,
           "_cop_reserved": 0}  # fmt: skip
#: Methods the handlers share, linted with the same rules as the handlers (rung 3: the FPU
#: family's register views and its end of operation, _fpu.py).
HELPERS = frozenset({"_fs", "_fgr_read32", "_fgr_write32", "_fgr64", "_fpu_store"})
#: Builtins a handler or helper may name: each pure and deterministic, with no hidden
#: state, integer-only, and given an exact Rust equivalent in docs/handler-subset.md
#: ("Builtins"; Aubrey 2026-12-10), each with its argument count. ``min`` takes exactly
#: two integers (``a.min(b)``; the soft-float's common exponent).
BUILTINS = frozenset({"int", "bool", "min"})
BUILTIN_ARITY = {"int": 1, "bool": 1, "min": 2}
#: Integer methods, called on an integer with no arguments: ``x.bit_length()`` is Rust's
#: ``64 - x.leading_zeros()`` (``128 -`` on a u128). Same rule as BUILTINS.
INT_METHODS = frozenset({"bit_length"})


def _not_an_integer(node: ast.expr, functions: dict) -> bool:
    """Whether the lint can see that ``node`` is not an integer (a bool, a tuple, a string,
    a function); a name or an arithmetic expression it takes as one."""
    if isinstance(node, ast.Constant):
        return type(node.value) is not int
    if isinstance(node, ast.Tuple | ast.Compare | ast.BoolOp):
        return True
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id == "bool"
    if isinstance(node, ast.Name):
        return node.id in functions or node.id in BUILTINS or node.id == "self"
    return False


#: A VR4300 instruction reaches memory in one DC stage at most (UM 4.1, Table 4-1).
DATA_ACCESSES = 1


def _owners() -> dict[str, set[str]]:
    branches = {
        f.handler for f in all_forms() if f.family == "branch" or f.mnemonic.startswith("BC")
    }
    return {
        "delay_target": branches,
        "nullify": branches,
        "ll_bit": {"_op_ll", "_op_lld", "_op_sc", "_op_scd", "_op_eret"},
        "return_target": {"_op_eret"},
        "cop2_latch": {"_op_mtc2", "_op_dmtc2", "_op_ctc2"},
    }


#: Who may write the control state (the rest of the subset may not).
EFFECT_OWNERS = _owners()
#: Who may call the CP0 primitives: the system family (CP0 moves, ERET) and LL/LLD.
_SYSTEM = {f.handler for f in all_forms() if f.family == "system"}
CALL_OWNERS = {
    "_cp0_read": _SYSTEM,
    "_cp0_write": _SYSTEM,
    "_tlb_read": {"_op_tlbr"},
    "_tlb_write": {"_op_tlbwi", "_op_tlbwr"},
    "_tlb_probe": {"_op_tlbp"},
    "_set_lladdr": {"_op_ll", "_op_lld"},
    "_fr": {f.handler for f in all_forms() if f.family == "fpu"},
    "_cop_reserved": {"_reserved", "_op_cop2"},
    "_cache_op": {"_op_cache"},
}

ALLOWED_NODES = (
    ast.FunctionDef, ast.arguments, ast.arg, ast.Expr, ast.Assign, ast.AugAssign, ast.If,
    ast.Return, ast.Name, ast.Attribute, ast.Subscript, ast.Constant, ast.Tuple, ast.Call,
    ast.keyword, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.Load,
    ast.Store, ast.Pass,
    # operators: integer arithmetic, masks and shifts; comparisons; logic
    ast.Add, ast.Sub, ast.Mult, ast.BitAnd, ast.BitOr, ast.BitXor, ast.LShift, ast.RShift,
    ast.USub, ast.Invert, ast.Not, ast.And, ast.Or,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In,
)  # fmt: skip


def _is_int_expression(node: ast.expr) -> bool:
    return all(
        isinstance(n, ast.BinOp | ast.UnaryOp | ast.Tuple | ast.Load | ast.operator | ast.unaryop)
        or (isinstance(n, ast.Constant) and type(n.value) is int)
        for n in ast.walk(node)
    )


class Module:
    """One source file: its integer constants, pure helpers (own or imported) and methods."""

    def __init__(
        self, path: Path, tree: ast.Module, pure: dict[str, dict[str, ast.FunctionDef]]
    ) -> None:
        self.path = path
        self.constants: set[str] = set()
        self.functions: dict[str, ast.FunctionDef] = {}
        self.methods: dict[str, ast.FunctionDef] = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and _is_int_expression(node.value):
                for target in node.targets:
                    self.constants.update(t.id for t in ast.walk(target) if isinstance(t, ast.Name))
            elif isinstance(node, ast.ImportFrom) and node.module in pure:
                for alias in node.names:
                    if alias.name in pure[node.module]:
                        self.functions[alias.asname or alias.name] = pure[node.module][alias.name]
                    else:  # an integer constant of a pure module (M32, FCR31_C)
                        self.constants.add(alias.asname or alias.name)
            elif isinstance(node, ast.FunctionDef):
                self.functions[node.name] = node
            elif isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, ast.FunctionDef):
                        self.methods[item.name] = item


def _load_modules() -> tuple[dict[str, Module], dict[str, Module]]:
    pure: dict[str, Module] = {}
    functions: dict[str, dict[str, ast.FunctionDef]] = {}
    for name in PURE_MODULES:  # in order: _softfloat.py imports from _bits.py
        tree = ast.parse((SRC / name).read_text(), filename=name)
        pure[name] = Module(SRC / name, tree, functions)
        functions[name[:-3]] = {
            n: f for n, f in pure[name].functions.items() if n in _defined(tree)
        }
    modules = {
        name: Module(SRC / name, ast.parse((SRC / name).read_text(), filename=name), functions)
        for name in MODULES
    }
    return modules, pure


def _defined(tree: ast.Module) -> set[str]:
    return {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}


MODULE_FILES, PURE_FILES = _load_modules()
#: Each pure function's home module (its names are looked up there).
HOME = {
    id(fn): module
    for module in [*PURE_FILES.values(), *MODULE_FILES.values()]
    for name, fn in module.functions.items()
    if name in _defined(ast.parse(module.path.read_text()))
}


def _find(name: str) -> tuple[Module, ast.FunctionDef]:
    for module in MODULE_FILES.values():
        if name in module.methods:
            return module, module.methods[name]
    raise KeyError(name)


class Footprint:
    def __init__(self) -> None:
        self.reads: set[str] = set()
        self.writes: set[str] = set()
        self.calls: set[str] = set()


def check_function(
    fn: ast.FunctionDef, module: Module, *, method: bool, handler: bool
) -> tuple[list[str], Footprint]:
    """The subset's violations in one function, and what it touches.

    ``method``: a handler or a shared helper (``self`` is its first parameter); otherwise
    a pure helper, which may not touch ``self`` at all. ``handler``: exactly
    ``(self, op)``, no return value.
    """
    where = f"{module.path.name}:{fn.name}"
    errors: list[str] = []
    fp = Footprint()

    def bad(node: ast.AST, why: str) -> None:
        errors.append(f"{where} line {getattr(node, 'lineno', fn.lineno)}: {why}")

    args = fn.args
    params = [a.arg for a in args.args]
    if args.vararg or args.kwarg or args.kwonlyargs or args.posonlyargs or args.defaults:
        bad(fn, "only plain positional parameters, no defaults")
    if fn.decorator_list:
        bad(fn, "no decorators")
    if method and (not params or params[0] != "self"):
        bad(fn, "a method's first parameter is self")
    if handler and params != ["self", "op"]:
        bad(fn, f"a handler takes (self, op), not {params}")

    local = set(params)
    for node in ast.walk(fn):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            local.add(node.id)
    aliases = {  # names bound to self.gpr or self.fpr (``gpr = self.gpr``)
        t.id: node.value.attr
        for node in ast.walk(fn)
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Attribute)
        and isinstance(node.value.value, ast.Name)
        and node.value.value.id == "self"
        and node.value.attr in INDEXED
        for t in node.targets
        if isinstance(t, ast.Name)
    }

    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(fn):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    body = fn.body
    docstring = (
        body[0].value
        if (body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant))
        else None
    )
    annotations = {
        id(n)
        for a in [fn.returns, *(arg.annotation for arg in args.args)]
        if a is not None
        for n in ast.walk(a)
    }

    for node in ast.walk(fn):
        if id(node) in annotations:
            continue
        if node is not fn and isinstance(node, ast.FunctionDef):
            bad(node, "no nested functions")
            continue
        if not isinstance(node, ALLOWED_NODES):
            bad(node, f"{type(node).__name__} is outside the subset")
            continue
        if isinstance(node, ast.Constant):
            if node is docstring:
                continue
            if type(node.value) not in (int, bool):
                bad(node, f"constant {node.value!r}: only integers")
        elif isinstance(node, ast.Compare):
            for op, right in zip(node.ops, node.comparators, strict=True):
                if isinstance(op, ast.In) and not (
                    isinstance(right, ast.Tuple)
                    and all(isinstance(e, ast.Constant) for e in right.elts)
                ):
                    bad(node, "'in' only against a tuple of constants")
        elif isinstance(node, ast.Return):
            if handler and node.value is not None:
                bad(node, "a handler returns nothing")
        elif isinstance(node, ast.Name):
            name = node.id
            if name == "self":
                parent = parents.get(node)
                if not method:
                    bad(node, "a pure helper does not see self")
                elif not (isinstance(parent, ast.Attribute) and parent.value is node):
                    bad(node, "self only as self.<name>")
            elif isinstance(node.ctx, ast.Load) and not (
                name in local
                or name in module.constants
                or name in module.functions
                or name in BUILTINS
            ):
                bad(node, f"name {name!r} is not a parameter, local, constant or helper")
        elif isinstance(node, ast.Attribute):
            base = node.value
            attr = node.attr
            parent = parents.get(node)
            if attr in INT_METHODS and not (isinstance(base, ast.Name) and base.id == "self"):
                if not (isinstance(parent, ast.Call) and parent.func is node):
                    bad(node, f"{attr} only called")
                elif parent.args or parent.keywords:
                    bad(node, f".{attr}() takes no arguments")
                if _not_an_integer(base, module.functions):
                    bad(node, f".{attr}() on a value that is not an integer")
                continue
            if not (isinstance(base, ast.Name) and base.id == "self"):
                bad(node, f"attribute .{node.attr} of something other than self")
                continue
            called = isinstance(parent, ast.Call) and parent.func is node
            if called:
                if attr in BUS or attr in CONTROL or attr in HELPERS:
                    fp.calls.add(attr)
                else:
                    bad(
                        node,
                        f"self.{attr}() is not a bus method, an exception primitive or a helper",
                    )
            elif isinstance(node.ctx, ast.Store):
                if attr not in WRITABLE or attr in INDEXED:
                    bad(node, f"self.{attr} may not be assigned")
                fp.writes.add(attr)
            else:
                if attr in READABLE:
                    fp.reads.add(attr)
                elif attr in WRITABLE:
                    if not isinstance(parent, ast.AugAssign):
                        bad(node, f"self.{attr} is write-only")
                    fp.writes.add(attr)
                else:
                    bad(node, f"self.{attr} is not named state")
                if isinstance(parent, ast.Subscript) and parent.value is node:
                    if attr not in INDEXED:
                        bad(node, f"only gpr and fpr are indexed, not self.{attr}")
                    elif isinstance(parent.ctx, ast.Store):
                        fp.writes.add(attr)
                if isinstance(parent, ast.AugAssign) and parent.target is node:
                    fp.writes.add(attr)
        elif isinstance(node, ast.Subscript):
            base = node.value
            name = None
            if isinstance(base, ast.Name) and base.id in aliases:
                name = aliases[base.id]
            elif (
                isinstance(base, ast.Attribute)
                and isinstance(base.value, ast.Name)
                and base.value.id == "self"
                and base.attr in INDEXED
            ):
                name = base.attr
            if name is None:
                bad(node, "only gpr and fpr are indexed")
            elif isinstance(base, ast.Name):
                fp.reads.add(name)
                if isinstance(node.ctx, ast.Store):
                    fp.writes.add(name)
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                if func.id not in module.functions and func.id not in BUILTINS:
                    bad(node, f"call of {func.id!r}: not a pure helper")
                elif func.id in module.functions:
                    fp.calls.add(func.id)
                elif len(node.args) != BUILTIN_ARITY[func.id] or node.keywords:
                    bad(node, f"{func.id} takes exactly {BUILTIN_ARITY[func.id]} argument(s)")
            elif not isinstance(func, ast.Attribute):
                bad(node, "calls only by name")
        elif isinstance(node, ast.Assign | ast.AugAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name) and target.id in module.constants:
                    bad(node, f"assigns the module constant {target.id}")
    return errors, fp


def _accesses(fn: ast.FunctionDef, module: Module) -> int:
    """The most data accesses any path through ``fn`` makes, helpers included."""

    def calls_in(node: ast.AST) -> int:
        total = 0
        for n in ast.walk(node):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                name = n.func.attr
                if name in BUS:
                    total += BUS[name]
                elif name in HELPERS:
                    total += _accesses(*reversed(_find(name)))
        return total

    def block(statements: list[ast.stmt]) -> int:
        total = 0
        for statement in statements:
            if isinstance(statement, ast.If):
                total += calls_in(statement.test)
                total += max(block(statement.body), block(statement.orelse))
            else:
                total += calls_in(statement)
        return total

    return block(fn.body)


def _closure(name: str) -> tuple[list[str], Footprint]:
    """Lint a handler and every helper it reaches; its footprint, helpers folded in."""
    module, fn = _find(name)
    errors, fp = check_function(fn, module, method=True, handler=True)
    seen: set[int] = set()
    pending = [(callee, module) for callee in fp.calls]
    while pending:
        callee, where = pending.pop()
        if callee in BUS or callee in CONTROL:
            continue
        if callee in HELPERS:
            home, helper = _find(callee)
            if id(helper) in seen:
                continue
            seen.add(id(helper))
            more, sub = check_function(helper, home, method=True, handler=False)
        else:
            # A pure helper is linted in its own module, where it may call helpers its
            # caller's module did not import (udivmod64 -> _udiv_byte, add -> classify).
            helper = where.functions[callee]
            if id(helper) in seen:
                continue
            seen.add(id(helper))
            home = HOME.get(id(helper), where)
            more, sub = check_function(helper, home, method=False, handler=False)
        errors += more
        fp.reads |= sub.reads
        fp.writes |= sub.writes
        pending += [(c, home) for c in sub.calls]
        fp.calls |= sub.calls
    return errors, fp


def _built_handlers() -> list[str]:
    """Every handler the decode table names that a module defines (rung 0: the reserved
    cells and SYNC; each rung adds its own)."""
    names = {form.handler for form in all_forms() if form.handler}
    defined = {n for module in MODULE_FILES.values() for n in module.methods}
    return sorted(names & defined)


HANDLERS = _built_handlers()


@pytest.mark.parametrize("name", HANDLERS)
def test_handler_keeps_to_the_subset(name):
    errors, _ = _closure(name)
    assert not errors, "\n".join(errors)


def effect_violations(name: str, fp: Footprint) -> list[str]:
    return [
        f"{name} writes {effect}"
        for effect, owners in EFFECT_OWNERS.items()
        if effect in fp.writes and name not in owners
    ] + [
        f"{name} calls {call}"
        for call, owners in CALL_OWNERS.items()
        if call in fp.calls and name not in owners
    ]


@pytest.mark.parametrize("name", HANDLERS)
def test_handler_effects_belong_to_its_class(name):
    _, fp = _closure(name)
    assert not effect_violations(name, fp)


@pytest.mark.parametrize("name", HANDLERS)
def test_handler_makes_at_most_one_data_access(name):
    module, fn = _find(name)
    assert _accesses(fn, module) <= DATA_ACCESSES, name


def test_every_method_named_like_a_handler_is_in_the_table():
    names = {n for module in MODULE_FILES.values() for n in module.methods}
    assert {n for n in names if n.startswith("_op_")} <= set(HANDLERS)
    assert {"_reserved", "_phi", "_fpu_unimplemented", "_op_sync"} <= set(HANDLERS)


@pytest.mark.parametrize("module", PURE_MODULES)
def test_the_pure_helpers_keep_to_the_subset(module):
    pure = PURE_FILES[module]
    for name, fn in pure.functions.items():
        errors, fp = check_function(fn, HOME.get(id(fn), pure), method=False, handler=False)
        assert not errors, "\n".join(errors)
        assert not fp.reads and not fp.writes, name


# -- the lint proves it can fail ------------------------------------------------------------

_PRELUDE = "M64 = 0xFFFFFFFFFFFFFFFF\nEXC_RI = 10\n\ndef sext32(v):\n    return v\n\n"


def _lint_source(body: str) -> list[str]:
    source = _PRELUDE + "class X:\n    def _op_x(self, op):\n" + body
    tree = ast.parse(source)
    module = Module(Path("seeded.py"), tree, {})
    errors, _ = check_function(module.methods["_op_x"], module, method=True, handler=True)
    return errors


def test_the_lint_passes_a_clean_handler():
    assert not _lint_source(
        "        gpr = self.gpr\n"
        "        rt = (op >> 16) & 31\n"
        "        rs = (op >> 21) & 31\n"
        "        gpr[rt] = sext32(self._read32((gpr[rs] + sext32(op & 0xFFFF)) & M64))\n"
        "        if gpr[rt] == 0:\n"
        "            self._exception(EXC_RI)\n"
        "        self.delay_target = (self.pc + 4) & M64\n"
        "        self.lo = min(gpr[rt].bit_length(), int(rt > rs))\n"
    )


@pytest.mark.parametrize(
    "fault",
    [
        "        for i in range(4):\n            self.gpr[i] = 0\n",  # a loop
        "        print(op)\n",  # I/O
        "        getattr(self, '_op_sync')(op)\n",  # dynamic dispatch
        "        self._handlers[op](op)\n",  # dispatch through a table
        "        self.gpr[1] = self.gpr[2] // 3\n",  # division
        "        self.time += 1\n",  # timing written by a handler
        "        self.cp0[12] = 0\n",  # CP0 reached without its primitive
        "        self.bus.read(0, 4, 0)\n",  # below the bus methods
        "        self._translate(0)\n",  # the address translation
        "        self._take_exception()\n",  # exception entry from a handler
        "        self.gpr = [0] * 32\n",  # rebinding the register file
        "        x = self.delay_target\n",  # reading write-only state
        "        self.pc = 0\n",  # writing the PC (only step() does)
        "        self.gpr[1] = UNKNOWN\n",  # a name from nowhere
        "        self.gpr[1] = len('ab')\n",  # a builtin outside the list
        "        self.hi = 1.5\n",  # a float
        "        self.gpr[1] = [op][0]\n",  # a list
        "        self.gpr[1] = (lambda: op)()\n",  # a lambda
        "        return 1\n",  # a handler's return value
        "        global EXC_RI\n        EXC_RI = 2\n",  # hidden state
        "        try:\n            pass\n        except Exception:\n            pass\n",  # try
        "        self.gpr[1] = self.gpr[2] if self.gpr[3] is None else 0\n",  # None, 'is'
        "        self.gpr[1] = self.gpr[2] % 3\n",  # modulo
        # The builtin rule (Aubrey 2026-12-10): pure integer builtins with a Rust equivalent.
        "        self.gpr[1] = max(op, 1)\n",  # a candidate builtin, not yet allowed
        "        self.gpr[1] = abs(op)\n",  # a candidate builtin, not yet allowed
        "        self.gpr[1] = min(op)\n",  # min of one iterable
        "        self.gpr[1] = op.to_bytes(8)\n",  # an integer method off the list
        "        self.gpr[1] = op.bit_length(2)\n",  # bit_length with an argument
        "        self.gpr[1] = (op > 1).bit_length()\n",  # bit_length on a comparison
        "        self.gpr[1] = True.bit_length()\n",  # bit_length on a bool
        "        self.gpr[1] = sext32.bit_length()\n",  # bit_length on a helper
        "        self.gpr[1] = op.bit_length\n",  # bit_length not called
    ],
)
def test_the_lint_catches_a_seeded_fault(fault):
    assert _lint_source(fault), fault


def test_the_lint_catches_two_data_accesses():
    tree = ast.parse(
        "class X:\n    def _op_x(self, op):\n        self._write32(0, self._read32(4))\n"
    )
    module = Module(Path("seeded.py"), tree, {})
    assert _accesses(module.methods["_op_x"], module) == 2 > DATA_ACCESSES


@pytest.mark.parametrize(
    "body",
    [
        "        self.delay_target = 0\n",  # a branch's effect outside the branches
        "        self.nullify = 1\n",  # a likely branch's
        "        self.ll_bit = 0\n",  # LL/SC/ERET's
        "        self.return_target = 0\n",  # ERET's
        "        self._cp0_write(12, 0)\n",  # CP0 written outside the system family
        "        self._set_lladdr(0)\n",  # LLAddr outside LL/LLD
    ],
)
def test_the_lint_catches_an_effect_outside_its_class(body):
    # ADD: neither a branch, nor LL/SC/ERET, nor of the system family.
    tree = ast.parse(_PRELUDE + "class X:\n    def _op_add(self, op):\n" + body)
    module = Module(Path("seeded.py"), tree, {})
    errors, fp = check_function(module.methods["_op_add"], module, method=True, handler=True)
    assert not errors and effect_violations("_op_add", fp)


def _footprints() -> list[str]:
    lines = []
    for name in HANDLERS:
        _, fp = _closure(name)
        module, fn = _find(name)
        bus = sorted(fp.calls & (BUS.keys() | CONTROL.keys()))
        lines.append(
            f"{name:24} reads {','.join(sorted(fp.reads)) or '-':24} "
            f"writes {','.join(sorted(fp.writes)) or '-':20} "
            f"calls {','.join(bus) or '-'} ({_accesses(fn, module)} data access)"
        )
    return lines


if __name__ == "__main__":
    print("\n".join(_footprints()))
    sys.exit(0)
