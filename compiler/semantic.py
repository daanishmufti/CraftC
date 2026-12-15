"""Phase 3 - Semantic Analysis.
Scoped symbol tables (global -> block/entity members -> function locals) and checks for
undeclared names, duplicates, bad member access, argument counts, indexing and type mismatches.
Annotates the AST (field references, method owners) for the TAC generator."""
from lexer import CraftError

KIND = {'int': 'int', 'array': 'int array', 'inst': 'instance'}


class Semantic:
    def __init__(self):
        self.types, self.funcs, self.globals, self.errors = {}, {}, {}, []
        self.locals, self.entity, self.tables = None, None, []

    def err(self, line, msg): self.errors.append(f'Line {line}: {msg}')

    # ---------- declarations ----------
    def declare(self, table, node, line):
        name, info = self.decl_info(node)
        if name in table or (table is self.globals and (name in self.types or name in self.funcs)):
            return self.err(line, f"duplicate declaration of '{name}'")
        if info:
            table[name] = info

    def decl_info(self, d):
        if d.kind == 'VarDecl':
            return d.val, ('int',)
        if d.kind == 'Param':
            return d.val, ('int',)
        if d.kind == 'ArrayDecl':
            if d.val[1] <= 0: self.err(d.line, f"array '{d.val[0]}' must have a positive size")
            return d.val[0], ('array', d.val[1])
        if d.val[0] not in self.types:
            self.err(d.line, f"unknown type '{d.val[0]}'")
            return d.val[1], None
        return d.val[1], ('inst', d.val[0])

    def analyze(self, ast):
        funcs = []
        for item in ast.kids:                                   # pass 1: types + function signatures
            if item.kind in ('Block', 'Entity'):
                if item.val in self.types or item.val in self.funcs:
                    self.err(item.line, f"duplicate declaration of '{item.val}'"); continue
                fields, methods = [], {}
                for m in item.kids:
                    if m.val in fields or m.val in methods:
                        self.err(m.line, f"duplicate member '{m.val}' in {item.kind.lower()} '{item.val}'")
                    elif m.kind == 'Field': fields.append(m.val)
                    else: methods[m.val] = len(m.kids[0].kids); funcs.append((m, item.val))
                self.types[item.val] = {'kind': item.kind.lower(), 'fields': fields, 'methods': methods}
            elif item.kind == 'Func':
                if item.val in self.funcs or item.val in self.types:
                    self.err(item.line, f"duplicate function '{item.val}'")
                self.funcs[item.val] = len(item.kids[0].kids); funcs.append((item, None))
        for item in ast.kids:                                   # pass 2: global variables
            if item.kind in ('VarDecl', 'ArrayDecl', 'InstDecl'):
                self.declare(self.globals, item, item.line)
                if item.kind == 'VarDecl' and item.kids:
                    e = item.kids[0]
                    if e.kind == 'Neg' and e.kids[0].kind == 'Num': item.const = -e.kids[0].val
                    elif e.kind == 'Num': item.const = e.val
                    else: self.err(item.line, 'global initializer must be an integer constant')
        if self.funcs.get('main') != 0:
            self.err(0, "missing entry point 'craft main()' with no parameters")
        for fn, owner in funcs:                                 # pass 3: function bodies
            self.entity, self.locals = owner, {}
            for prm in fn.kids[0].kids: self.declare(self.locals, prm, prm.line)
            for s in fn.kids[1].kids: self.stmt(s)
            self.tables.append((f'{owner}.{fn.val}' if owner else fn.val, dict(self.locals)))
        if self.errors:
            raise CraftError('Semantic', self.errors)
        return self.report()

    # ---------- statements ----------
    def stmt(self, s):
        k = s.kind
        if k in ('VarDecl', 'ArrayDecl', 'InstDecl'):
            self.declare(self.locals, s, s.line)
            for e in s.kids: self.scalar(e, 'initializer')
        elif k == 'Assign':
            self.lvalue(s.kids[0]); self.scalar(s.kids[1], 'assignment')
        elif k in ('If', 'While'):
            self.scalar(s.kids[0], 'condition')
            for body in s.kids[1:]:
                for x in body.kids: self.stmt(x)
        elif k in ('Drop', 'Say', 'Action'):
            for e in s.kids: self.scalar(e, k.lower())
        elif k == 'CallStmt':
            self.expr(s.kids[0])

    def lookup(self, name):
        if name in self.locals: return self.locals[name]
        if self.entity and name in self.types[self.entity]['fields']:
            return ('field', self.types[self.entity]['fields'].index(name))
        return self.globals.get(name)

    def lvalue(self, e):
        t = self.expr(e)
        if t not in ('int', None):
            self.err(e.line, f"type mismatch: cannot assign to {t} '{e.val}'")

    def scalar(self, e, ctx):
        t = self.expr(e)
        if t not in ('int', None):
            self.err(e.line, f"type mismatch: {ctx} expects int but got {t}")

    # ---------- expressions: return 'int', another type name, or None if already in error ----------
    def expr(self, e):
        k = e.kind
        if k == 'Num': return 'int'
        if k in ('BinOp', 'Neg'):
            for x in e.kids: self.scalar(x, f"operator '{e.val or '-'}'")
            return 'int'
        if k == 'Var':
            sym = self.lookup(e.val)
            if sym is None: return self.err(e.line, f"undeclared variable '{e.val}'")
            if sym[0] == 'field': e.field = sym[1]; return 'int'
            return KIND[sym[0]] if sym[0] != 'inst' else f'{sym[1]} instance'
        if k == 'Index':
            sym = self.lookup(e.val)
            self.scalar(e.kids[0], 'array index')
            if sym is None: return self.err(e.line, f"undeclared variable '{e.val}'")
            if sym[0] != 'array': return self.err(e.line, f"'{e.val}' is not an array and cannot be indexed")
            i = e.kids[0]
            if i.kind == 'Num' and i.val >= sym[1]:
                self.err(e.line, f"index {i.val} out of bounds for '{e.val}[{sym[1]}]'")
            return 'int'
        if k in ('Member', 'MethodCall'):
            obj, mem = e.val
            sym = self.lookup(obj)
            if sym is None: return self.err(e.line, f"undeclared variable '{obj}'")
            if sym[0] != 'inst': return self.err(e.line, f"'{obj}' is not a block/entity instance")
            T = self.types[sym[1]]
            e.etype = sym[1]
            if k == 'Member':
                if mem not in T['fields']: return self.err(e.line, f"'{sym[1]}' has no field '{mem}'")
                return 'int'
            if mem not in T['methods']: return self.err(e.line, f"'{sym[1]}' has no method '{mem}'")
            return self.args(e, T['methods'][mem], f'{obj}.{mem}')
        if k == 'Call':
            if self.entity and e.val in self.types[self.entity]['methods']:
                e.etype = self.entity                      # implicit call of a sibling method
                return self.args(e, self.types[self.entity]['methods'][e.val], e.val)
            if e.val in self.funcs: return self.args(e, self.funcs[e.val], e.val)
            if self.lookup(e.val): return self.err(e.line, f"'{e.val}' is a variable, not a function")
            return self.err(e.line, f"undeclared function '{e.val}'")

    def args(self, e, expected, name):
        if len(e.kids) != expected:
            self.err(e.line, f"'{name}' expects {expected} argument(s) but got {len(e.kids)}")
        for a in e.kids: self.scalar(a, f"argument of '{name}'")
        return 'int'

    # ---------- printable symbol tables ----------
    def report(self):
        fmt = lambda i: {'int': 'int', 'array': f'int[{i[-1]}]', 'inst': i[-1]}[i[0]]
        out = ['== GLOBAL SCOPE ==']
        for n, t in self.types.items():
            ms = ', '.join(f'{m}/{c}' for m, c in t['methods'].items())
            out.append(f"  {n:<14}{t['kind']:<8}fields: {', '.join(t['fields']) or '-'}" + (f'   methods: {ms}' if ms else ''))
        out += [f'  {n:<14}craft   params: {c}' for n, c in self.funcs.items()]
        out += [f'  {n:<14}{fmt(i)}' for n, i in self.globals.items()]
        for name, tab in self.tables:
            out.append(f'\n== SCOPE {name}() ==')
            out += [f'  {n:<14}{fmt(i)}' for n, i in tab.items()] or ['  (no locals)']
        out.append('\nSemantic analysis passed: 0 errors.')
        return '\n'.join(out)


def analyze(ast):
    """Returns (printable symbol tables, type table for the TAC generator)."""
    s = Semantic()
    return s.analyze(ast), s.types
