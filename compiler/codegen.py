"""Phase 6 - Machine Code Generation.
Translates optimized TAC 1-to-1 into x86-64 NASM assembly. Every variable lives in a stack
slot [rbp - offset] (or a global label); rax/rbx are the scratch registers.
Targets: win64 (Windows x64 ABI: rcx/rdx args, 32-byte shadow space) and linux (System V ABI)."""
from tac_gen import fmt
from optimizer import is_num

ARITH = {'+': ['add rax, rbx'], '-': ['sub rax, rbx'], '*': ['imul rax, rbx'], '/': ['cqo', 'idiv rbx']}
SETCC = {'<': 'setl', '>': 'setg', '<=': 'setle', '>=': 'setge', '==': 'sete', '!=': 'setne'}
VARS = {**{op: (1, 2, 3) for op in list(ARITH) + list(SETCC)}, '=': (1, 3), '=[]': (1, 2, 3),
        '[]=': (1, 2, 3), '&': (1, 3), 'ifFalse': (1,), 'param': (1,), 'call': (3,), 'ret': (1,),
        'print': (1,), 'action': (2,)}
FORMATS = {'say': '%lld', 'MOVE': 'MOVE %lld', 'HIT': 'HIT %lld', 'ZOMBIE_HIT': 'ZOMBIE_HIT %lld',
           'STAMINA': 'STAMINA %lld', 'EAT': 'EAT %lld'}


class CodeGen:
    def __init__(self, code, target):
        self.code, self.target, self.out, self.pending = code, target, [], []
        self.globals = {q[1]: q for q in code if q[0] in ('global', 'garray')}

    def e(self, *lines): self.out += ['    ' + l for l in lines]

    def fname(self, n): return n if n == 'main' else f'F_{n}'

    # ---------- frame layout: declarations in order (ascending addresses), then temporaries ----------
    def layout(self, fn):
        self.formals = {q[1]: 16 + 8 * int(q[2]) for q in fn if q[0] == 'formal'}
        order = [(q[1], int(q[2]) if q[0] == 'arr' else 1) for q in fn if q[0] in ('var', 'arr')]
        self.arrays = {q[1] for q in fn if q[0] == 'arr'}
        known = {n for n, _ in order} | set(self.formals) | set(self.globals)
        for q in fn:
            for i in VARS.get(q[0], ()):
                if q[i] and not is_num(q[i]) and q[i] not in known:
                    order.append((q[i], 1)); known.add(q[i])
        words = sum(s for _, s in order)
        self.slots, k = {}, 0
        for name, size in order:
            self.slots[name] = -(8 + 8 * words) + 8 * k
            k += size
        return 8 * words + (8 if words % 2 == 0 else 0)  # keeps rsp 16-byte aligned after push rbx

    def loc(self, x):
        if x in self.slots: return f'rbp{self.slots[x]:+d}'
        if x in self.formals: return f'rbp+{self.formals[x]}'
        return f'rel G_{x}'

    def load(self, reg, x):
        self.e(f'mov {reg}, {x}' if is_num(x) else f'mov {reg}, [{self.loc(x)}]')

    def store(self, x, reg='rax'):
        self.e(f'mov [{self.loc(x)}], {reg}')

    def base(self, x):     # address of an array's element 0 -> rbx (self holds a pointer already)
        is_arr = x in self.arrays or (x not in self.slots and self.globals.get(x, ('',))[0] == 'garray')
        self.e(f'lea rbx, [{self.loc(x)}]' if is_arr else f'mov rbx, [{self.loc(x)}]')

    def printf(self, tag, x):
        self.load('rax', x)
        if self.target == 'win64':
            self.e(f'lea rcx, [rel fmt_{tag}]', 'mov rdx, rax', 'sub rsp, 32', 'call printf', 'add rsp, 32')
        else:
            self.e(f'lea rdi, [rel fmt_{tag}]', 'mov rsi, rax', 'xor eax, eax', 'call printf wrt ..plt')

    # ---------- one TAC instruction -> assembly ----------
    def instr(self, q):
        op, a, b, r = q
        if op in DECLS: return
        if op != 'label': self.out.append(f'    ; {fmt(q).strip()}')
        if op == 'func':
            self.out += [f'{self.fname(a)}:']
            self.e('push rbp', 'mov rbp, rsp', 'push rbx', f'sub rsp, {self.frame}')
        elif op == '=': self.load('rax', a); self.store(r)
        elif op in ARITH: self.load('rax', a); self.load('rbx', b); self.e(*ARITH[op]); self.store(r)
        elif op in SETCC:
            self.load('rax', a); self.load('rbx', b)
            self.e('cmp rax, rbx', f'{SETCC[op]} al', 'movzx rax, al'); self.store(r)
        elif op == 'ifFalse': self.load('rax', a); self.e('cmp rax, 0', f'je .{r}')
        elif op == 'goto': self.e(f'jmp .{r}')
        elif op == 'label': self.out.append(f'.{r}:')
        elif op == '=[]': self.base(a); self.load('rax', b); self.e('mov rax, [rbx + rax*8]'); self.store(r)
        elif op == '[]=':
            self.base(r); self.load('rax', a); self.e('lea rbx, [rbx + rax*8]')
            self.load('rax', b); self.e('mov [rbx], rax')
        elif op == '&': self.e(f'lea rax, [{self.loc(a)}]'); self.store(r)
        elif op == 'param': self.pending.append(a)
        elif op == 'call':
            n, pad = len(self.pending), 8 * (len(self.pending) % 2)
            if pad: self.e('sub rsp, 8')
            for x in reversed(self.pending): self.load('rax', x); self.e('push rax')
            self.e(f'call {self.fname(a)}', f'add rsp, {8 * n + pad}')
            if r: self.store(r)
            self.pending = []
        elif op == 'ret': self.load('rax', a); self.e('lea rsp, [rbp-8]', 'pop rbx', 'pop rbp', 'ret')
        elif op == 'print': self.printf('say', a)
        elif op == 'action': self.printf(a, b)

    def generate(self):
        o = self.out
        o += [f'; CraftC generated x86-64 NASM assembly (target: {self.target})', 'default rel',
              'extern printf', 'global main', '', 'section .data']
        o += [f'fmt_{k}: db "{v}", 10, 0' for k, v in FORMATS.items()]
        for name, q in self.globals.items():
            o.append(f'G_{name}: ' + (f'times {q[2]} dq 0' if q[0] == 'garray' else f'dq {q[3]}'))
        o += ['', 'section .text']
        fn = []
        for q in self.code + [('func',)]:
            if q[0] == 'func' and fn:
                self.frame = self.layout(fn)
                o.append('')
                for x in fn: self.instr(x)
                fn = []
            if q[0] not in ('global', 'garray'): fn.append(q)
        if self.target == 'linux':
            o.append('\nsection .note.GNU-stack noalloc noexec nowrite progbits')
        return '\n'.join(o)


DECLS = ('formal', 'var', 'arr', 'global', 'garray')


def generate_asm(code, target='win64'):
    return CodeGen(code, target).generate()
