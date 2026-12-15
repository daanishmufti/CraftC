"""Phase 4 - Intermediate Code Generation.
Lowers the validated AST into Three-Address Code quadruples (op, arg1, arg2, result).
block/entity instances are flattened into prefixed variables (iron.bonus -> iron__bonus);
entity methods become functions Type__method that receive a hidden 'self' address."""

BINOPS = ('+', '-', '*', '/', '<', '>', '<=', '>=', '==', '!=')


class TACGen:
    def __init__(self, types):
        self.types, self.code, self.nt, self.nl = types, [], 0, 0

    def emit(self, op, a1='', a2='', res=''):
        self.code.append((op, str(a1), str(a2), str(res)))

    def tmp(self):
        self.nt += 1
        return f't{self.nt}'

    def label(self):
        self.nl += 1
        return f'L{self.nl}'

    def program(self, ast):
        for d in ast.kids:                                      # globals first
            if d.kind == 'VarDecl': self.emit('global', d.val, '', getattr(d, 'const', 0))
            elif d.kind == 'ArrayDecl': self.emit('garray', d.val[0], d.val[1])
            elif d.kind == 'InstDecl':
                for f in self.types[d.val[0]]['fields']: self.emit('global', f'{d.val[1]}__{f}', '', 0)
        for d in ast.kids:
            if d.kind == 'Func': self.function(d, None)
            elif d.kind == 'Entity':
                for m in d.kids:
                    if m.kind == 'Func': self.function(m, d.val)
        return self.code

    def function(self, fn, owner):
        params = (['self'] if owner else []) + [p.val for p in fn.kids[0].kids]
        self.emit('func', f'{owner}__{fn.val}' if owner else fn.val, len(params))
        for i, p in enumerate(params): self.emit('formal', p, i)
        for s in fn.kids[1].kids: self.stmt(s)
        if self.code[-1][0] != 'ret': self.emit('ret', 0)       # implicit "drop 0;"

    # ---------- statements ----------
    def stmt(self, s):
        k = s.kind
        if k == 'VarDecl':
            self.emit('var', s.val)
            self.emit('=', self.expr(s.kids[0]) if s.kids else 0, '', s.val)
        elif k == 'ArrayDecl': self.emit('arr', s.val[0], s.val[1])
        elif k == 'InstDecl':
            for f in self.types[s.val[0]]['fields']: self.emit('var', f'{s.val[1]}__{f}')
        elif k == 'Assign':
            tgt = s.kids[0]
            if tgt.kind == 'Index':
                i = self.expr(tgt.kids[0])
                self.emit('[]=', i, self.expr(s.kids[1]), tgt.val)
            elif hasattr(tgt, 'field'):                          # field of self inside a method
                self.emit('[]=', tgt.field, self.expr(s.kids[1]), 'self')
            else:
                name = '__'.join(tgt.val) if tgt.kind == 'Member' else tgt.val
                self.emit('=', self.expr(s.kids[1]), '', name)
        elif k == 'If':
            cond = self.expr(s.kids[0])
            l_else = self.label() if len(s.kids) == 3 else None
            l_end = self.label()
            self.emit('ifFalse', cond, '', l_else or l_end)
            for x in s.kids[1].kids: self.stmt(x)
            if len(s.kids) == 3:
                self.emit('goto', '', '', l_end)
                self.emit('label', '', '', l_else)
                for x in s.kids[2].kids: self.stmt(x)
            self.emit('label', '', '', l_end)
        elif k == 'While':
            l_top, l_end = self.label(), self.label()
            self.emit('label', '', '', l_top)
            self.emit('ifFalse', self.expr(s.kids[0]), '', l_end)
            for x in s.kids[1].kids: self.stmt(x)
            self.emit('goto', '', '', l_top)
            self.emit('label', '', '', l_end)
        elif k == 'Drop': self.emit('ret', self.expr(s.kids[0]))
        elif k == 'Say': self.emit('print', self.expr(s.kids[0]))
        elif k == 'Action': self.emit('action', s.val, self.expr(s.kids[0]) if s.kids else 1)
        elif k == 'CallStmt': self.call(s.kids[0], want_result=False)

    # ---------- expressions: return the place (name, temp or constant) holding the value ----------
    def expr(self, e):
        k = e.kind
        if k == 'Num': return str(e.val)
        if k == 'Member': return '__'.join(e.val)
        if k == 'Var' and not hasattr(e, 'field'): return e.val
        if k in ('Call', 'MethodCall'): return self.call(e)
        if k == 'Neg' and e.kids[0].kind == 'Num': return str(-e.kids[0].val)
        if k == 'Var': op, a, b = '=[]', 'self', e.field
        elif k == 'Index': op, a, b = '=[]', e.val, self.expr(e.kids[0])
        elif k == 'Neg': op, a, b = '-', '0', self.expr(e.kids[0])
        else: op, a, b = e.val, self.expr(e.kids[0]), self.expr(e.kids[1])
        t = self.tmp()
        self.emit(op, a, b, t)
        return t

    def call(self, e, want_result=True):
        args = [self.expr(a) for a in e.kids]
        if e.kind == 'MethodCall':                              # p.m(x) -> Steve__m(&p, x)
            obj, meth = e.val
            fields, this = self.types[e.etype]['fields'], '0'
            if fields:
                this = self.tmp()
                self.emit('&', f'{obj}__{fields[0]}', '', this)
            name, args = f'{e.etype}__{meth}', [this] + args
        elif hasattr(e, 'etype'):                               # sibling method: pass self along
            name, args = f'{e.etype}__{e.val}', ['self'] + args
        else:
            name = e.val
        for a in args: self.emit('param', a)
        t = self.tmp() if want_result else ''
        self.emit('call', name, len(args), t)
        return t


def fmt(q):
    """Human-readable form of one quadruple."""
    op, a, b, r = q
    return {'=': f'{r} = {a}', '=[]': f'{r} = {a}[{b}]', '[]=': f'{r}[{a}] = {b}', '&': f'{r} = &{a}',
            'ifFalse': f'ifFalse {a} goto {r}', 'goto': f'goto {r}', 'label': f'{r}:',
            'param': f'param {a}', 'call': (f'{r} = ' if r else '') + f'call {a}, {b}',
            'ret': f'return {a}', 'print': f'print {a}', 'action': f'action {a} {b}',
            'func': f'\nfunction {a} ({b} params)', 'formal': f'formal {a} #{b}', 'var': f'local {a}',
            'arr': f'local {a}[{b}]', 'global': f'global {a} = {r}', 'garray': f'global {a}[{b}]',
            }.get(op, f'{r} = {a} {op} {b}')


def dump(code):
    rows = [f'{"#":>4}  {"QUADRUPLE (op, arg1, arg2, result)":<44}THREE-ADDRESS CODE', '-' * 76]
    for i, q in enumerate(code):
        quad = '(' + ', '.join(x if x != '' else '-' for x in q) + ')'
        text = fmt(q)
        if text.startswith('\n'): rows.append(''); text = text[1:]
        indent = '' if q[0] in ('func', 'label', 'global', 'garray') else '    '
        rows.append(f'{i:>4}  {quad:<44}{indent}{text}')
    return '\n'.join(rows)


def generate(ast, types):
    return TACGen(types).program(ast)
